// Extension button: opens/closes the panel inside WhatsApp Web.
const WA_URL = "https://web.whatsapp.com/";

async function logToStorage(level, event, data) {
  const entry = { ts: new Date().toISOString(), level, event, run: null, session: "fondo", data };
  const { log = [] } = await chrome.storage.local.get({ log: [] });
  log.push(entry);
  await chrome.storage.local.set({ log: log.slice(-5000) });
}

async function togglePanelIn(tabId) {
  try {
    await chrome.tabs.sendMessage(tabId, { waas: "togglePanel" });
  } catch (e) {
    // The tab was opened before the extension was installed/reloaded: it has no scripts yet.
    await logToStorage("warn", "fondo:pestana-sin-scripts", { error: String(e && e.message || e) });
    await chrome.tabs.reload(tabId);
    pendingOpen.add(tabId);
  }
}

const pendingOpen = new Set();

chrome.action.onClicked.addListener(async (tab) => {
  try {
    if (tab && tab.url && tab.url.startsWith(WA_URL)) return await togglePanelIn(tab.id);
    const [waTab] = await chrome.tabs.query({ url: WA_URL + "*" });
    if (waTab) {
      await chrome.tabs.update(waTab.id, { active: true });
      await chrome.windows.update(waTab.windowId, { focused: true });
      return await togglePanelIn(waTab.id);
    }
    const created = await chrome.tabs.create({ url: WA_URL });
    pendingOpen.add(created.id);
  } catch (e) {
    await logToStorage("error", "fondo:error-boton", { error: String(e && e.stack || e) });
  }
});

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || typeof msg !== "object") return;
  if (msg.waas === "pageReady" && sender.tab && pendingOpen.has(sender.tab.id)) {
    pendingOpen.delete(sender.tab.id);
    chrome.tabs.sendMessage(sender.tab.id, { waas: "togglePanel" }).catch(() => {});
  }
});

const HELPER = "http://127.0.0.1:47615";
const CHUNK_BYTES = 4 * 1024 * 1024;

function toBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

async function helperJson(path, init = {}) {
  const res = await fetch(HELPER + path, { ...init, headers: { "X-WAAS": "1", ...(init.headers || {}) } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) return { ok: false, code: data.code || "helper", message: data.error || "HTTP " + res.status };
  return { ok: true, ...data };
}

async function youtubeRequest(msg) {
  try {
    if (msg.waas === "yt:create") {
      return await helperJson("/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: String(msg.url || "") }) });
    }
    const id = encodeURIComponent(String(msg.id || ""));
    if (msg.waas === "yt:status") return await helperJson("/jobs/" + id);
    if (msg.waas === "yt:cancel") return await helperJson("/jobs/" + id, { method: "DELETE" });
    if (msg.waas === "yt:chunk") {
      const start = Math.max(0, Math.floor(+msg.start || 0));
      const end = start + Math.min(CHUNK_BYTES, Math.max(1, Math.floor(+msg.length || CHUNK_BYTES))) - 1;
      const res = await fetch(HELPER + "/jobs/" + id + "/file", { headers: { "X-WAAS": "1", Range: `bytes=${start}-${end}` } });
      if (res.status !== 206 && res.status !== 200) return { ok: false, code: "helper", message: "HTTP " + res.status };
      return { ok: true, data: toBase64(await res.arrayBuffer()) };
    }
    return { ok: false, code: "bad-request", message: "Unknown request" };
  } catch (e) {
    return { ok: false, code: "no-helper", message: String((e && e.message) || e) };
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.waas !== "string" || !msg.waas.startsWith("yt:")) return;
  youtubeRequest(msg).then(sendResponse);
  return true;
});
