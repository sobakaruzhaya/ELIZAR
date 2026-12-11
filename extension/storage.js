const database = new Promise((resolve, reject) => {
  const request = indexedDB.open("elizar-recording", 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore("chunks", { keyPath: ["recording", "index"] });
  };
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});

async function transaction(mode, action) {
  const db = await database;
  return new Promise((resolve, reject) => {
    const tx = db.transaction("chunks", mode);
    const request = action(tx.objectStore("chunks"));
    tx.oncomplete = () => resolve(request.result);
    tx.onabort = () => reject(tx.error);
  });
}

function recordingRange(recording) {
  return IDBKeyRange.bound([recording, 0], [recording, Number.MAX_SAFE_INTEGER]);
}

export function storeChunk(recording, index, audio) {
  return transaction("readwrite", (store) => store.put({ recording, index, audio }));
}

export async function readRecording(recording) {
  const chunks = await transaction("readonly", (store) => store.getAll(recordingRange(recording)));
  return new Blob(chunks.map(({ audio }) => audio), { type: "audio/webm" });
}

export function deleteRecording(recording) {
  return transaction("readwrite", (store) => store.delete(recordingRange(recording)));
}
