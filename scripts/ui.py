#!/usr/bin/env python3
"""Local browser form for one job: replaces the terminal interview, picks models, runs the harness.

Usage: python scripts/ui.py jobs/op_01 [--notes "free text"] [--no-browser]
Binds to 127.0.0.1 only; every request needs the session token that is in the printed URL.
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402
import utils  # noqa: E402

PAGE = Path(__file__).with_name("ui.html")
IMG = re.compile(r"^(v\d+|final|best)\.png$")
# Config keys the form owns; anything else in job_config.json (e.g. extra_critic_rules) is kept as is.
EDITABLE = {"pipeline", "aspect_ratio", "custom_notes", "strip_items", "style_anchor", "environment", "weapon_mode",
            "include_front_sling", "holster_side", "sidearm_suppressor", "weapon_studio", "models"}
STYLES = ["Ghost Recon Breakpoint", "COD Modern Warfare", "Tom Clancy's Splinter Cell", "Rise of the Tomb Raider",
          "The Division"]
# shortcut: hand-kept list from the 2026-12 research; "tested" marks models this repo has run. Free text is allowed too.
CATALOG = {
    "planner": [("gemini", "gemini-4-neon", True), ("gemini", "gemini-3.5-flash", False),
                ("gemini", "gemini-3.5-flash-lite", False),
                ("openrouter", "nvidia/nemotron-3.5-super-vl:free", False),
                ("openrouter", "google/gemma-4-26b-a4b-it:free", False),
                ("openrouter", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", False),
                ("openrouter", "openrouter/free", False)],
    "image": [("gemini", "gemini-3-pro-image", True), ("gemini", "gemini-nano-banana-3", False),
              ("gemini", "gemini-3.1-flash-image", False), ("gemini", "gemini-3.1-flash-lite-image", False)],
}
CATALOG["critic"] = [("gemini", "gemini-3.5-flash-lite", True)] + [m for m in CATALOG["planner"]
                                                                  if m[1] != "gemini-3.5-flash-lite"]


class Session:
    def __init__(self, job: Path, token: str, notes: str = "", cmd: list[str] | None = None):
        self.job, self.token, self.notes = Path(job), token, notes
        self.cmd = cmd or [sys.executable, str(Path(__file__).with_name("harness.py")), str(self.job)]
        self.lines: list[str] = []
        self.code: int | None = None
        self.running = self.saved = self.ran = False
        self.lock = threading.Lock()

    def refs(self) -> list[str]:
        d = self.job / "refs"
        return sorted(p.name for p in d.iterdir() if p.suffix.lower() in utils.MIME) if d.is_dir() else []

    def config(self) -> dict:
        p = self.job / "job_config.json"
        return utils.load_json(p) if p.is_file() else {}

    def state(self) -> dict:
        cfg = self.config()
        if self.notes and not cfg.get("custom_notes"):
            cfg["custom_notes"] = self.notes
        presets = utils.load_yaml(harness.PROMPTS / "environments.yaml")["presets"]
        return {"job": str(self.job), "refs": self.refs(), "config": cfg, "styles": STYLES,
                "environments": [{"value": k, "label": v["label"]} for k, v in presets.items()],
                "ratios": sorted(harness.RATIOS), "weapon_modes": sorted(harness.WEAPON_MODES),
                "perspectives": sorted(harness.PERSPECTIVES), "groundings": sorted(harness.GROUNDINGS),
                "catalog": {r: [{"provider": p, "model": m, "tested": t} for p, m, t in items]
                            for r, items in CATALOG.items()},
                "defaults": {r: utils.model(f"{r.upper()}_MODEL") for r in ("planner", "image", "critic")},
                "prices": utils.PRICES, "extra_rules": len(cfg.get("extra_critic_rules") or []),
                "has_openrouter_key": bool(os.getenv("OPENROUTER_API_KEY"))}

    def save(self, incoming: dict) -> list[str]:
        cfg = {k: v for k, v in self.config().items() if k not in EDITABLE} | incoming
        errs = harness.validate_config(cfg)
        if not errs:
            self.job.mkdir(parents=True, exist_ok=True)
            (self.job / "job_config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
            self.saved = True
        return errs

    def start(self, flags: list[str]) -> bool:
        with self.lock:
            if self.running:
                return False
            self.lines, self.code, self.running, self.ran = [], None, True, True
        threading.Thread(target=self._pump, args=(self.cmd + flags,), daemon=True).start()
        return True

    def _pump(self, cmd: list[str]) -> None:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in proc.stdout:
                self.lines.append(line.rstrip("\n"))
            self.code = proc.wait()
        except OSError as e:
            self.lines.append(f"could not start harness: {e}")
            self.code = 2
        finally:
            self.running = False

    def log(self, offset: int) -> dict:
        images = sorted(p.name for p in self.job.glob("*.png") if IMG.match(p.name))
        return {"lines": self.lines[offset:], "next": len(self.lines), "running": self.running, "code": self.code,
                "images": images}


def make_server(job: Path, token: str, notes: str = "", cmd: list[str] | None = None, port: int = 0):
    session = Session(job, token, notes, cmd)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the terminal quiet
            pass

        def _send(self, status: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj).encode())

        def _authorized(self, url) -> bool:
            host_ok = self.headers.get("Host", "") in (f"127.0.0.1:{self.server.server_port}",
                                                       f"localhost:{self.server.server_port}")
            return host_ok and parse_qs(url.query).get("t", [""])[0] == session.token

        def do_GET(self):
            url = urlparse(self.path)
            if not self._authorized(url):
                return self._json(403, {"error": "forbidden"})
            if url.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/state":
                return self._json(200, session.state())
            if url.path == "/api/log":
                return self._json(200, session.log(int(parse_qs(url.query).get("from", ["0"])[0])))
            for prefix, allowed, folder in (("/ref/", set(session.refs()), session.job / "refs"),
                                            ("/img/", {p.name for p in session.job.glob("*.png") if IMG.match(p.name)},
                                             session.job)):
                if url.path.startswith(prefix):
                    name = url.path[len(prefix):]
                    if name in allowed:  # exact match against a directory listing: no path traversal
                        ctype = utils.MIME.get(Path(name).suffix.lower(), "image/png")
                        return self._send(200, (folder / name).read_bytes(), ctype)
            self._json(404, {"error": "not found"})

        def do_POST(self):
            url = urlparse(self.path)
            if not self._authorized(url):
                return self._json(403, {"error": "forbidden"})
            size = int(self.headers.get("Content-Length") or 0)
            if size > 1_000_000:
                return self._json(413, {"error": "too large"})
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except json.JSONDecodeError:
                return self._json(400, {"error": "invalid JSON"})
            if url.path == "/api/save":
                errs = session.save(body.get("config") or {})
                return self._json(400 if errs else 200, {"errors": errs})
            if url.path == "/api/run":
                errs = session.save(body.get("config") or {})
                if errs:
                    return self._json(400, {"errors": errs})
                flags = (["--dry-run"] if body.get("dry_run") else []) + (["--replan"] if body.get("replan") else []) \
                    + ["--max-retries", str(int(body.get("max_retries", 3)))]
                return self._json(200 if session.start(flags) else 409, {"started": True})
            if url.path == "/api/done":
                self._json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            self._json(404, {"error": "not found"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler), session


def main() -> None:
    ap = argparse.ArgumentParser(description="Browser form for a Turnaround Studio job.")
    ap.add_argument("job_folder", type=Path)
    ap.add_argument("--notes", default="", help="free text from the user, prefilled into custom notes")
    ap.add_argument("--no-browser", action="store_true", help="print the URL only")
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args()
    token = secrets.token_urlsafe(16)
    server, session = make_server(a.job_folder, token, a.notes, port=a.port)
    url = f"http://127.0.0.1:{server.server_port}/?t={token}"
    print(f"UI: {url}\n(close it with the Done button, or Ctrl+C)", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print("UI_RESULT " + json.dumps({"job": str(a.job_folder), "saved": session.saved, "ran": session.ran,
                                         "exit_code": session.code}), flush=True)


if __name__ == "__main__":
    main()
