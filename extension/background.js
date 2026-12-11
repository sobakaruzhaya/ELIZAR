import { deleteRecording, readRecording } from "./storage.js";

const api = "http://127.0.0.1:8765";
let operation = null;

async function offscreenExists() {
  return (await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] })).length > 0;
}

async function getState() {
  const { current, task } = await chrome.storage.local.get(["current", "task"]);
  if (current?.recording && !await offscreenExists()) {
    current.recording = false;
    await chrome.storage.local.set({ current });
    await chrome.action.setBadgeText({ text: "" });
  }
  return { current, task };
}

async function start({ tabId, microphone, localOnly }) {
  if ((await getState()).current) throw new Error("Сначала отправьте или удалите текущую запись.");
  if (!await offscreenExists()) {
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA"],
      justification: "Запись звука выбранной вкладки после явного запуска",
    });
  }
  const current = { id: crypto.randomUUID(), recording: true, localOnly, microphone };
  try {
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
    await chrome.storage.local.set({ current });
    const response = await chrome.runtime.sendMessage({
      target: "offscreen", type: "start", streamId, current,
    });
    if (response?.error) throw new Error(response.error);
    if ((await getState()).current?.recording) {
      await chrome.action.setBadgeBackgroundColor({ color: "#B42318" });
      await chrome.action.setBadgeText({ text: "REC" });
    }
  } catch (error) {
    await chrome.storage.local.remove("current");
    if (await offscreenExists()) await chrome.offscreen.closeDocument();
    throw error;
  }
  return getState();
}

async function stop() {
  const { current } = await getState();
  if (current?.recording) {
    const response = await chrome.runtime.sendMessage({ target: "offscreen", type: "stop" });
    if (response?.error) throw new Error(response.error);
  }
  return getState();
}

async function discard() {
  const { current } = await getState();
  if (current?.recording) throw new Error("Сначала остановите запись.");
  if (current) {
    await deleteRecording(current.id);
    await chrome.storage.local.remove("current");
  }
  return getState();
}

async function request(path, options = {}) {
  const { token } = await chrome.storage.local.get("token");
  if (!token) throw new Error("Укажите локальный токен ELIZAR.");
  let response;
  try {
    response = await fetch(api + path, {
      ...options, redirect: "error",
      headers: { Authorization: "Bearer " + token },
    });
  } catch {
    throw new Error("ELIZAR недоступен. Запустите его и повторите отправку.");
  }
  if (!response.ok) {
    const errors = {
      401: "Проверьте локальный токен.",
      409: "Проверьте регистрацию в Telegram или текущий статус задачи.",
      413: "Размер записи превышает 512 МиБ.",
      503: "Настройте локальный импорт в ELIZAR.",
    };
    throw new Error(errors[response.status] ?? "ELIZAR вернул ошибку " + response.status + ".");
  }
  return response.json();
}

async function upload() {
  const { current } = await getState();
  if (!current || current.recording) throw new Error("Сначала остановите запись.");
  const audio = await readRecording(current.id);
  if (!audio.size) throw new Error("В записи нет аудио.");
  const query = new URLSearchParams({ recording_id: current.id, local_only: current.localOnly });
  const task = await request("/imports?" + query, { method: "POST", body: audio });
  await chrome.storage.local.set({ task });
  return discard();
}

async function updateTask(retry) {
  const { task } = await getState();
  if (task) {
    const path = "/imports/" + task.id + (retry ? "/retry" : "");
    const result = await request(path, { method: retry ? "POST" : "GET" });
    await chrome.storage.local.set({ task: result });
  }
  return getState();
}

async function ended({ id, error }) {
  const { current } = await chrome.storage.local.get("current");
  if (current?.id === id) {
    await chrome.storage.local.set({ current: { ...current, recording: false, error } });
    await chrome.action.setBadgeText({ text: "" });
  }
}

const actions = { start, stop, discard, upload, status: () => updateTask(false),
  retry: () => updateTask(true) };

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.target !== "background" || sender.id !== chrome.runtime.id) return false;
  let result;
  if (message.type === "ended") {
    result = ended(message);
  } else if (message.type === "state") {
    result = getState();
  } else {
    const action = actions[message.type];
    if (!Object.hasOwn(actions, message.type)) return false;
    if (operation) {
      respond({ error: "Дождитесь завершения текущего действия." });
      return false;
    }
    operation = action(message).finally(() => { operation = null; });
    result = operation;
  }
  result.then((value) => respond(value), (error) => respond({ error: error.message }));
  return true;
});
