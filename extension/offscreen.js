import { storeChunk } from "./storage.js";

let session;

async function dispose(recording) {
  for (const stream of recording.streams) {
    for (const track of stream.getTracks()) track.stop();
  }
  if (recording.context) await recording.context.close();
  session = undefined;
}

async function capture({ streamId, current }) {
  if (session) throw new Error("Запись уже идёт.");
  const recording = { streams: [], writes: Promise.resolve(), index: 0 };
  session = recording;
  try {
    const tab = await navigator.mediaDevices.getUserMedia({
      audio: { mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId } },
    });
    recording.streams.push(tab);
    if (current.microphone) {
      recording.streams.push(await navigator.mediaDevices.getUserMedia({ audio: true }));
    }
    const context = new AudioContext();
    recording.context = context;
    const mix = context.createMediaStreamDestination();
    for (const stream of recording.streams) {
      const source = context.createMediaStreamSource(stream);
      source.connect(mix);
      if (stream === tab) source.connect(context.destination);
    }
    await context.resume();

    const recorder = new MediaRecorder(mix.stream, {
      mimeType: "audio/webm;codecs=opus", audioBitsPerSecond: 64000,
    });
    recording.recorder = recorder;
    recording.stopped = new Promise((resolve) => {
      recorder.onstop = async () => {
        try {
          await recording.writes;
          await dispose(recording);
          await chrome.runtime.sendMessage({
            target: "background", type: "ended", id: current.id, error: recording.error,
          });
        } finally {
          resolve();
        }
      };
    });
    recorder.ondataavailable = ({ data }) => {
      if (!data.size || recording.error) return;
      recording.writes = recording.writes
        .then(() => storeChunk(current.id, recording.index++, data))
        .catch(() => {
          recording.error = "Не удалось сохранить часть записи. Проверьте свободное место.";
          if (recorder.state !== "inactive") recorder.stop();
        });
    };
    recorder.onerror = () => { recording.error = "Запись прервалась."; };
    tab.getAudioTracks()[0].onended = () => {
      if (recorder.state !== "inactive") recorder.stop();
    };
    recorder.start(1000);
  } catch (error) {
    await dispose(recording);
    throw error;
  }
}

async function stop() {
  const recording = session;
  if (!recording) return;
  if (recording.recorder.state !== "inactive") recording.recorder.stop();
  await recording.stopped;
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.target !== "offscreen" || sender.id !== chrome.runtime.id) return false;
  const operation = message.type === "start" ? capture(message) : stop();
  operation.then(() => respond({ ok: true }), (error) => respond({ error: error.message }));
  return true;
});
