import { readRecording, storeChunk } from "./storage.js";

const element = (id) => document.getElementById(id);
const statuses = {
  processing: "В обработке", ready: "Протокол готов",
  local_ready: "Расшифровка готова", transcript_ready: "Расшифровка готова. Повторите генерацию протокола",
  failed: "Обработка прервалась", pending: "Ожидает обработки",
};
let state;
let busy = false;

async function send(type, details = {}) {
  const result = await chrome.runtime.sendMessage({ target: "background", type, ...details });
  if (result?.error) throw new Error(result.error);
  return result;
}

function render(next) {
  state = next;
  const { current, task } = state;
  element("options").hidden = !!current;
  element("fileLabel").hidden = !!current;
  element("stop").hidden = !current?.recording;
  element("pending").hidden = !current || current.recording;
  element("download").textContent = current?.filename ? "Скачать запись" : "Скачать WebM";
  element("state").textContent = current?.recording ? "Идёт запись звука вкладки."
    : current ? (current.error || "Запись сохранена в браузере.") : "";
  element("task").textContent = task ? "Совещание " + task.id + ". " + statuses[task.status] + ". Результаты в Telegram." : "";
  element("status").hidden = !task;
  element("retry").hidden = !["failed", "transcript_ready"].includes(task?.status);
}

function wire(id, event, action) {
  element(id).addEventListener(event, async () => {
    if (busy) return;
    busy = true;
    element("message").textContent = "";
    const controls = [...document.querySelectorAll("button:enabled, input:enabled")];
    for (const control of controls) control.disabled = true;
    try {
      await action();
    } catch (error) {
      element("message").textContent = error.message;
    } finally {
      for (const control of controls) control.disabled = false;
      busy = false;
    }
  });
}

if (new URL(location.href).searchParams.has("microphone")) {
  element("controls").hidden = true;
  element("permission").hidden = false;
  wire("allowMic", "click", async () => {
    const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
    for (const track of microphone.getTracks()) track.stop();
    element("message").textContent = "Микрофон разрешён. Вернитесь во вкладку встречи и откройте ELIZAR.";
  });
} else {
  chrome.storage.local.get("token").then(({ token }) => { element("token").value = token ?? ""; });
  send("state").then(render).catch((error) => { element("message").textContent = error.message; });
  chrome.storage.onChanged.addListener(({ current, task }, area) => {
    if (area === "local" && (current || task)) send("state").then(render).catch(() => {});
  });
  wire("save", "click", async () => {
    await chrome.storage.local.set({ token: element("token").value.trim() });
    element("message").textContent = "Токен сохранён.";
  });
  wire("start", "click", async () => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) throw new Error("Откройте вкладку встречи.");
    const microphone = element("mic").checked;
    if (microphone && (await navigator.permissions.query({ name: "microphone" })).state !== "granted") {
      await chrome.tabs.create({ url: chrome.runtime.getURL("popup.html?microphone") });
      return;
    }
    render(await send("start", { tabId: tab.id, microphone, localOnly: element("localOnly").checked }));
  });
  for (const type of ["stop", "upload", "status", "retry"]) {
    wire(type, "click", async () => render(await send(type)));
  }
  wire("discard", "click", async () => {
    if (confirm("Удалить локальную копию записи?")) render(await send("discard"));
  });
  wire("download", "click", async () => {
    const audio = await readRecording(state.current.id);
    if (!audio.size) throw new Error("В записи нет аудио.");
    const link = document.createElement("a");
    link.download = state.current.filename || "elizar-" + state.current.id + ".webm";
    link.href = URL.createObjectURL(audio);
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30_000);
  });
  wire("file", "change", async () => {
    const [file] = element("file").files;
    if (!file) return;
    if (file.size > 512 * 1024 * 1024) throw new Error("Файл превышает 512 МиБ.");
    const current = {
      id: crypto.randomUUID(), recording: false, localOnly: element("localOnly").checked,
      filename: file.name,
    };
    await storeChunk(current.id, 0, file);
    await chrome.storage.local.set({ current });
    render(await send("state"));
  });
}
