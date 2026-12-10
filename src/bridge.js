// الجسر (العالم المعزول للإضافة):
// - يحفظ السجل في chrome.storage.local (يبقى بعد إعادة التحميل ويظهر في صفحة السجل)؛
// - يمرر للصفحة أمر فتح اللوحة (زر الإضافة) ويخبر الخلفية.
// إذا أُعيد تحميل الإضافة والصفحة مفتوحة، يفقد هذا السكربت الاتصال بالإضافة
// ("Extension context invalidated")، فيتوقف بهدوء بدل أن يرمي أخطاء.
(() => {
  const MAX_ENTRIES = 5000;
  let queue = [];
  let timer = null;
  let writing = Promise.resolve();
  let dead = false;

  const alive = () => {
    if (dead) return false;
    try { if (chrome.runtime && chrome.runtime.id) return true; } catch (e) { /* السياق انتهى */ }
    dead = true;
    queue = [];
    if (timer) { clearTimeout(timer); timer = null; }
    return false;
  };

  // يستدعي واجهات chrome بأمان: لا يرمي أبداً، ويستدعي done عند الانتهاء أو الفشل.
  function safe(fn, done) {
    if (!alive()) { if (done) done(); return; }
    try { fn(); } catch (e) { dead = true; if (done) done(); }
  }

  function flush() {
    if (timer) { clearTimeout(timer); timer = null; }
    const batch = queue;
    queue = [];
    if (!batch.length || !alive()) return writing;
    writing = writing.then(() => new Promise((resolve) => {
      safe(() => chrome.storage.local.get({ log: [] }, (res) => {
        if (chrome.runtime.lastError || !res) return resolve();
        let log = (res.log || []).concat(batch);
        if (log.length > MAX_ENTRIES) log = log.slice(log.length - MAX_ENTRIES);
        safe(() => chrome.storage.local.set({ log }, () => resolve()), resolve);
      }), resolve);
    }));
    return writing;
  }

  const send = (msg) => safe(() => { const p = chrome.runtime.sendMessage(msg); if (p && p.catch) p.catch(() => {}); });

  window.addEventListener("message", (ev) => {
    if (ev.source !== window) return;
    const d = ev.data;
    if (!d || typeof d !== "object" || !d.__waas) return;
    if (d.__waas === "log" && d.entry) {
      if (!alive()) return;
      queue.push(d.entry);
      if (!timer) timer = setTimeout(flush, 400);
    } else if (d.__waas === "getLog") {
      const reply = (log) => window.postMessage({ __waas: "logResponse", reqId: d.reqId, log }, location.origin);
      flush().then(() => {
        let replied = false;
        const once = (log) => { if (!replied) { replied = true; reply(log); } };
        safe(() => chrome.storage.local.get({ log: [] }, (res) => once((res && res.log) || [])), () => once([]));
      });
    } else if (d.__waas === "uiReady") {
      send({ waas: "pageReady" });
    } else if (d.__waas === "ytFetch" && typeof d.reqId === "string") {
      ytFetch(d.reqId, String(d.url || ""));
    } else if (d.__waas === "ytCancel" && typeof d.reqId === "string") {
      ytCancel(d.reqId);
    }
  });

  const YT_CHUNK = 4 * 1024 * 1024;
  const ytJobs = new Map();

  const ask = (msg) => new Promise((resolve) => {
    if (!alive()) return resolve({ ok: false, code: "extension" });
    try {
      chrome.runtime.sendMessage(msg, (res) => {
        const err = chrome.runtime.lastError;
        resolve(err || !res ? { ok: false, code: "extension", message: err ? err.message : "" } : res);
      });
    } catch (e) {
      dead = true;
      resolve({ ok: false, code: "extension" });
    }
  });

  async function ytFetch(reqId, url) {
    const job = { id: null, cancelled: false };
    ytJobs.set(reqId, job);
    const post = (data, transfer) => window.postMessage({ __waas: "ytEvent", reqId, ...data }, location.origin, transfer || []);
    const fail = (r) => { if (!job.cancelled) post({ type: "error", code: r.code || "error", message: r.message || "" }); };
    try {
      const created = await ask({ waas: "yt:create", url });
      if (!created.ok) return fail(created);
      job.id = created.id;
      if (job.cancelled) return ask({ waas: "yt:cancel", id: job.id });
      let info = null;
      for (;;) {
        info = await ask({ waas: "yt:status", id: job.id });
        if (job.cancelled) return;
        if (!info.ok) return fail(info);
        if (info.state === "error") return fail({ code: info.code || "download", message: info.error });
        if (info.state === "done") break;
        post({ type: "progress", stage: info.state, fraction: info.progress || 0 });
        await new Promise((r) => setTimeout(r, 500));
      }
      const total = info.bytes;
      const out = new Uint8Array(total);
      let at = 0;
      while (at < total) {
        const part = await ask({ waas: "yt:chunk", id: job.id, start: at, length: Math.min(YT_CHUNK, total - at) });
        if (job.cancelled) return;
        if (!part.ok) return fail(part);
        const bin = atob(part.data);
        if (!bin.length || at + bin.length > total) return fail({ code: "helper", message: "Unexpected chunk size" });
        for (let i = 0; i < bin.length; i++) out[at + i] = bin.charCodeAt(i);
        at += bin.length;
        post({ type: "progress", stage: "transfer", fraction: at / total });
      }
      post({ type: "done", buffer: out.buffer, name: info.name, mime: info.mime }, [out.buffer]);
    } finally {
      ytJobs.delete(reqId);
    }
  }

  function ytCancel(reqId) {
    const job = ytJobs.get(reqId);
    if (!job) return;
    job.cancelled = true;
    if (job.id) ask({ waas: "yt:cancel", id: job.id });
  }

  safe(() => chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.waas === "togglePanel") window.postMessage({ __waas: "togglePanel" }, location.origin);
  }));

  window.addEventListener("pagehide", () => { flush(); });
})();
