"""Curatator - porneste serverul local si deschide interfata in browser.
Rulare:  python app.py      (doar biblioteca standard Python 3.9+)
"""
import json
import os
import secrets
import sys
import threading
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import actions
import analyzer
import llm
import system_clean as sysc
from core import APP_DIR, Scanner, connect, default_roots, init_db

PORT = int(os.environ.get("CURATATOR_PORT", "8765"))
TOKEN = secrets.token_hex(16)  # protejeaza API-ul de alte site-uri deschise in browser
scanner = Scanner()


def status():
    con = connect()
    n = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    meta = {r["k"]: r["v"] for r in con.execute("SELECT * FROM meta")}
    con.close()
    return {"scan": scanner.state, "indexed": n, "last_scan": meta.get("last_scan"),
            "roots": meta.get("roots", "").split("|") if meta.get("roots") else default_roots(),
            "default_roots": default_roots(), "models": llm.models()}


ROUTES = {
    "/api/status": lambda b: status(),
    "/api/scan": lambda b: {"started": scanner.start(b.get("roots") or default_roots())},
    "/api/stats": lambda b: analyzer.stats(),
    "/api/suggestions": lambda b: analyzer.suggestions(**{k: b[k] for k in ("min_dup_mb", "big_mb", "old_days")
                                                          if k in b}),
    "/api/delete": lambda b: actions.delete(b["paths"]),
    "/api/move": lambda b: actions.move(b["paths"], b["dest"]),
    "/api/organize/plan": lambda b: actions.organize_plan(b["folder"], b.get("mode", "category")),
    "/api/organize/apply": lambda b: actions.apply_moves(b["moves"]),
    "/api/history": lambda b: actions.history(),
    "/api/undo": lambda b: actions.undo(b["batch"]),
    "/api/open": lambda b: actions.open_path(b["path"], b.get("reveal", False)),
    "/api/search": lambda b: dict(zip(("files", "total"), llm.search(b))),
    "/api/sys/targets": lambda b: sysc.targets(),
    "/api/sys/clean": lambda b: sysc.clean(b["ids"]),
    "/api/sys/recycle": lambda b: sysc.empty_recycle_bin(),
    "/api/sys/diskcleanup": lambda b: sysc.disk_cleanup(),
    "/api/sys/programs": lambda b: sysc.programs(),
    "/api/sys/uninstall": lambda b: sysc.uninstall(b["name"]),
    "/api/sys/heavy": lambda b: sysc.heavy_folders(),
    "/api/chat": lambda b: llm.chat(b["message"], b["model"], b.get("history")),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(APP_DIR, "index.html"), encoding="utf-8") as f:
                html = f.read().replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.headers.get("X-Token") != TOKEN:
            return self._send(403, {"error": "token invalid"})
        fn = ROUTES.get(self.path)
        if not fn:
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            self._send(200, fn(body))
        except Exception as ex:  # noqa
            self._send(500, {"error": f"{type(ex).__name__}: {ex}"})


def main():
    init_db()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"Curatator ruleaza la {url}  (Ctrl+C pentru oprire)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
