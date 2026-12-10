#!/usr/bin/env python3
import glob
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

try:
    from yt_dlp import YoutubeDL
except ImportError:
    sys.exit("yt-dlp is not installed. Run helper/install.sh or: pip install 'yt-dlp[default]'")

VERSION = 1
PORT = int(os.environ.get("WAAS_HELPER_PORT", "47615"))
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "waas-youtube"
MAX_AGE = 24 * 3600
HEIGHTS = ((5 * 60, 720), (20 * 60, 480))
FALLBACK_HEIGHT = 360
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
EXTENSION_ORIGINS = ("chrome-extension://", "moz-extension://")
MIME = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska", ".mov": "video/quicktime"}
COPY_BLOCK = 256 * 1024
PARTIAL = re.compile(r"\.(part|ytdl)$|\.part-Frag|\.f[\w-]+\.\w+$|\.temp\.\w+$")


def find_node():
    found = shutil.which("node")
    if found:
        return found
    candidates = sorted(glob.glob(str(Path.home() / ".nvm/versions/node/*/bin/node")))
    return candidates[-1] if candidates else None


def js_runtimes():
    runtimes = {"deno": {}}
    node = find_node()
    if node:
        runtimes["node"] = {"path": node}
    return runtimes


def format_for(height):
    return (
        f"bv*[height<={height}][fps<=?30][vcodec^=avc1]+ba[ext=m4a]/"
        f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/b[height<={height}][vcodec^=avc1]/"
        f"bv*[height<={height}]+ba/b[height<={height}]/b"
    )


def height_for(duration):
    return next((height for limit, height in HEIGHTS if duration <= limit), FALLBACK_HEIGHT)


def clean_error(exc):
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
    return re.sub(r"^ERROR:\s*", "", text).strip()


def safe_name(title):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "").strip()
    return re.sub(r"\s+", " ", name)[:80] or "video"


def prune_cache():
    limit = time.time() - MAX_AGE
    for path in CACHE_DIR.glob("*"):
        try:
            if path.is_file() and path.stat().st_mtime < limit:
                path.unlink()
        except OSError:
            pass
    with lock:
        for job_id in [k for k, job in jobs.items() if job.created < limit]:
            del jobs[job_id]


def resolve(ydl, url):
    info = ydl.extract_info(url, download=False, process=False)
    for _ in range(5):
        kind = info.get("_type", "video")
        if kind == "playlist":
            info = next((entry for entry in info.get("entries") or [] if entry), None)
            if info is None:
                raise ValueError("The link has no videos")
        elif kind in ("url", "url_transparent"):
            info = ydl.extract_info(info["url"], ie_key=info.get("ie_key"), download=False, process=False)
        else:
            return info
    raise ValueError("Couldn't find the video behind the link")


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, url):
        self.id = uuid.uuid4().hex
        self.url = url
        self.state = "queued"
        self.progress = 0.0
        self.title = None
        self.path = None
        self.error = None
        self.code = None
        self.cancelled = False
        self.created = time.time()
        self.parts = 1
        self.files = []
        self.video_id = None

    def snapshot(self):
        data = {"state": self.state, "progress": round(self.progress, 4), "title": self.title}
        if self.state == "done":
            path = Path(self.path)
            data.update(
                bytes=path.stat().st_size,
                name=safe_name(self.title) + path.suffix,
                mime=MIME.get(path.suffix.lower(), "video/mp4"),
            )
        if self.state == "error":
            data.update(error=self.error, code=self.code)
        return data

    def hook(self, data):
        if self.cancelled:
            raise Cancelled()
        info = data.get("info_dict") or {}
        if info.get("vcodec") == "none" or info.get("acodec") == "none":
            self.parts = 2
        name = data.get("filename") or ""
        if name not in self.files:
            self.files.append(name)
        index = min(self.files.index(name), self.parts - 1)
        if data["status"] == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            part = data.get("downloaded_bytes", 0) / total if total else 0.0
            self.state = "downloading"
            self.progress = min(1.0, (index + part) / self.parts)
        elif data["status"] == "finished":
            self.progress = min(1.0, (index + 1) / self.parts)

    def pp_hook(self, data):
        if self.cancelled:
            raise Cancelled()
        if data.get("status") == "started" and data.get("postprocessor") in ("Merger", "FFmpegMerger"):
            self.state = "merging"

    def remove_partial(self):
        if not self.video_id:
            return
        for path in CACHE_DIR.glob(f"{glob.escape(self.video_id)}_*"):
            if PARTIAL.search(path.name):
                try:
                    path.unlink()
                except OSError:
                    pass

    def run(self):
        prune_cache()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        options = {
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "js_runtimes": js_runtimes(),
            "merge_output_format": "mp4",
            "progress_hooks": [self.hook],
            "postprocessor_hooks": [self.pp_hook],
        }
        try:
            self.state = "resolving"
            with YoutubeDL(options) as ydl:
                info = resolve(ydl, self.url)
                if self.cancelled:
                    raise Cancelled()
                if info.get("is_live") or info.get("live_status") == "is_upcoming":
                    self.code = "live"
                    raise ValueError("Live streams can't be downloaded")
                self.title = info.get("title") or info.get("id")
                self.video_id = info.get("id")
                height = height_for(info.get("duration") or 0)
                ydl.params["outtmpl"] = {"default": str(CACHE_DIR / f"%(id)s_{height}.%(ext)s")}
                ydl.format_selector = ydl.build_format_selector(format_for(height))
                result = ydl.process_ie_result(info, download=True)
                downloads = result.get("requested_downloads") or []
                path = downloads[0]["filepath"] if downloads else ydl.prepare_filename(result)
            if not Path(path).is_file():
                raise ValueError("The download finished but the file is missing")
            os.utime(path)
            self.path = path
            self.progress = 1.0
            self.state = "done"
        except Exception as exc:
            self.state = "error"
            if self.cancelled or isinstance(exc, Cancelled):
                self.code = "cancelled"
                self.error = "Cancelled"
                self.remove_partial()
                return
            self.code = self.code or "download"
            self.error = clean_error(exc)
            print(f"[{self.id[:8]}] {self.error}", file=sys.stderr, flush=True)


jobs = {}
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = f"waas-youtube/{VERSION}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        origin = self.headers.get("Origin")
        ok = (
            self.headers.get("Host") in ALLOWED_HOSTS
            and self.headers.get("X-WAAS") == "1"
            and (not origin or origin.startswith(EXTENSION_ORIGINS))
        )
        if not ok:
            self.send_json(403, {"code": "forbidden", "error": "Forbidden"})
        return ok

    def route(self):
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        job = None
        if len(parts) >= 2 and parts[0] == "jobs":
            with lock:
                job = jobs.get(parts[1])
            if job is None:
                self.send_json(404, {"code": "not-found", "error": "Unknown job"})
                return parts, None, False
        return parts, job, True

    def do_GET(self):
        if not self.allowed():
            return
        parts, job, ok = self.route()
        if not ok:
            return
        if parts == ["health"]:
            self.send_json(200, {"ok": True, "version": VERSION})
        elif len(parts) == 2 and job:
            self.send_json(200, job.snapshot())
        elif len(parts) == 3 and job and parts[2] == "file":
            self.send_file(job)
        else:
            self.send_json(404, {"code": "not-found", "error": "Not found"})

    def do_POST(self):
        if not self.allowed():
            return
        if urlparse(self.path).path != "/jobs":
            self.send_json(404, {"code": "not-found", "error": "Not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 8192:
            self.send_json(400, {"code": "bad-request", "error": "Bad request"})
            return
        try:
            url = str(json.loads(self.rfile.read(length)).get("url") or "").strip()
        except (ValueError, AttributeError):
            self.send_json(400, {"code": "bad-request", "error": "Bad request"})
            return
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            self.send_json(400, {"code": "bad-url", "error": "Not a link"})
            return
        job = Job(url)
        with lock:
            jobs[job.id] = job
        threading.Thread(target=job.run, daemon=True).start()
        self.send_json(201, {"id": job.id})

    def do_DELETE(self):
        if not self.allowed():
            return
        parts, job, ok = self.route()
        if not ok:
            return
        if len(parts) == 2 and job:
            job.cancelled = True
            self.send_json(200, {"ok": True})
        else:
            self.send_json(404, {"code": "not-found", "error": "Not found"})

    def send_file(self, job):
        if job.state != "done":
            self.send_json(409, {"code": "not-ready", "error": "Not ready"})
            return
        path = Path(job.path)
        size = path.stat().st_size
        start, end = 0, size - 1
        status = 200
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        if match:
            start = int(match.group(1))
            if match.group(2):
                end = min(int(match.group(2)), size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", MIME.get(path.suffix.lower(), "video/mp4"))
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as source:
            source.seek(start)
            left = length
            while left > 0:
                block = source.read(min(COPY_BLOCK, left))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    print(f"YouTube helper listening on http://127.0.0.1:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
