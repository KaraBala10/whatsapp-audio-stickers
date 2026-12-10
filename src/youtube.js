(() => {
  const WAAS = (window.WAAS = window.WAAS || {});
  let seq = 0;

  function fetchLink(url, { onProgress, signal } = {}) {
    return new Promise((resolve, reject) => {
      const reqId = "yt-" + Date.now().toString(36) + "-" + ++seq;
      const finish = (fn, value) => {
        window.removeEventListener("message", onMessage);
        if (signal) signal.removeEventListener("abort", onAbort);
        fn(value);
      };
      const onAbort = () => {
        window.postMessage({ __waas: "ytCancel", reqId }, location.origin);
        const err = new Error("Cancelled");
        err.name = "AbortError";
        finish(reject, err);
      };
      const onMessage = (ev) => {
        const d = ev.data;
        if (ev.source !== window || !d || d.__waas !== "ytEvent" || d.reqId !== reqId) return;
        if (d.type === "progress") {
          if (onProgress) onProgress(d.stage, d.fraction || 0);
        } else if (d.type === "done") {
          finish(resolve, new File([d.buffer], d.name || "video.mp4", { type: d.mime || "video/mp4", lastModified: Date.now() }));
        } else if (d.type === "error") {
          const err = new Error(d.message || d.code || "error");
          err.code = d.code;
          finish(reject, err);
        }
      };
      window.addEventListener("message", onMessage);
      if (signal) {
        if (signal.aborted) return onAbort();
        signal.addEventListener("abort", onAbort, { once: true });
      }
      window.postMessage({ __waas: "ytFetch", reqId, url }, location.origin);
    });
  }

  WAAS.youtube = { fetch: fetchLink };
})();
