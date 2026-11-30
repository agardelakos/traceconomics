"""A static server for the built site, in a thread of the test process.

It serves `site/dist` the way a static host does: `/en/about/` is `en/about/index.html`, a folder
without its slash is redirected to it, anything missing is a 404. It sends none of the host's own
headers (`site/public/_headers`): the tests that check those run against a real host (`--base-url`).

One address is its own, never the site's: `BLANK`, an empty page on the site's origin, where a reset
starts Chrome's profiler when each test's coverage is recorded (page_coverage.py). It runs nothing,
and its empty icon keeps Chrome from asking for `/favicon.ico`, which the site doesn't have (its
pages name their icon): that request's 404 would land in the next test's console.
"""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

BLANK = "/__blank__"
BLANK_PAGE = b'<!DOCTYPE html><html lang="en"><head><title>blank</title><link rel="icon" href="data:,"></head></html>'


class _Handler(SimpleHTTPRequestHandler):
    extensions_map: ClassVar[dict[str, str]] = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".svg": "image/svg+xml",
        ".csv": "text/csv",
        ".parquet": "application/vnd.apache.parquet",
        ".txt": "text/plain; charset=utf-8",
        ".xml": "application/xml",
    }

    def do_GET(self):
        if self.path == BLANK:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(BLANK_PAGE)))
            self.end_headers()
            self.wfile.write(BLANK_PAGE)
            return
        super().do_GET()

    def end_headers(self):
        # Every test sees the current build, never a cached copy from an earlier one.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format, *args):  # noqa: A002  the signature of the method it overrides
        pass  # quiet: the browser's own log is what the tests read


class StaticServer:
    def __init__(self, root: Path):
        if not (root / "index.html").is_file():
            raise FileNotFoundError(f"{root} holds no built site: run `npm run build` in site/ first")
        handler = partial(_Handler, directory=str(root))
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._httpd.shutdown()
        self._httpd.server_close()
