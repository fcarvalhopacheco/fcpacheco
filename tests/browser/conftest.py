"""Serve only the rendered website. No credentials or private source tree."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from http_pair import dispatch
from playwright.sync_api import sync_playwright

from lessons import CDN, EXTRAS

PUBLIC = os.getenv("PORTFOLIO_PUBLIC") == "1"
DEMO = os.getenv("PORTFOLIO_DEMO") == "1"
SITE = Path(".review/demo" if DEMO else "_site").resolve()
SHOTS = Path(".review/demo-screens" if DEMO else ".review/screens")


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if args[1] == "404":
            print(f"HTTP 404 {self.path}")

    def do_GET(self):
        if self.path.startswith("/fcpacheco/"):
            self.path = self.path.removeprefix("/fcpacheco")
        elif (
            self.headers.get("Referer", "").startswith(
                f"http://{self.headers['Host']}/fcpacheco/"
            )
            and self.path != "/favicon.ico"
        ):
            self.send_error(404, "Resource escaped project subpath")
            return
        super().do_GET()


PORT_FREE = os.getenv("PORTFOLIO_HTTP") == "pair"


@pytest.fixture(scope="session")
def server():
    if PUBLIC:
        assert not DEMO and not PORT_FREE
        yield None
        return
    assert (SITE / "index.html").is_file()
    with ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(Handler, directory=SITE),
        bind_and_activate=not PORT_FREE,
    ) as server:
        if PORT_FREE:
            server.server_name = "127.0.0.1"
            server.server_port = 8765
            yield server
            return
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope="session")
def origin(server):
    if PUBLIC:
        return "https://fcarvalhopacheco.github.io"
    return f"http://127.0.0.1:{server.server_port}"


@pytest.fixture(scope="function" if PORT_FREE else "session")
def browser():
    SHOTS.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as driver:
        args = ["--single-process", "--no-zygote", "--disable-gpu"] if PORT_FREE else []
        chrome = driver.chromium.launch(
            executable_path=os.getenv("PORTFOLIO_CHROMIUM"), args=args
        )
        print(f"Playwright Chromium {chrome.version}")
        yield chrome
        chrome.close()


@pytest.fixture
def page(browser, origin, server, request):
    page = browser.new_page(
        viewport={"width": 1440, "height": 980},
        java_script_enabled=getattr(request, "param", None) != "no-script",
        has_touch=getattr(request, "param", None) == "touch",
        reduced_motion="reduce",
        service_workers="block" if PORT_FREE else "allow",
    )
    if PORT_FREE:
        page.context.route(origin + "/**", lambda route: dispatch(route, server))
    problems = []

    def check_request(request):
        url = request.url
        if url.startswith((origin + "/", "data:", "blob:")):
            return
        if DEMO or PUBLIC or not (url.startswith(CDN) or url in EXTRAS):
            problems.append("Unexpected request " + url[:160])

    page.context.on("request", check_request)
    if DEMO:

        def offline(route):
            if route.request.url.startswith(origin + "/"):
                return route.fallback()
            route.abort()

        page.context.route("**/*", offline)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on(
        "response",
        lambda r: problems.append((r.status, r.url)) if r.status >= 400 else None,
    )
    page.set_default_timeout(15000)
    page.on("pageerror", lambda e: print("Browser error", str(e)[:300]))
    page.on("requestfailed", lambda r: print("Network error", r.url[:130], r.failure))
    yield page
    page.context.close()
    assert not problems, problems
