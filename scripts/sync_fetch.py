"""Read bounded public sources. No credentials, remote execution or raw document cache."""

import hashlib
import json
import logging
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

HOT = "https://hahana.soest.hawaii.edu/hot/"
WHOTS = "https://www.soest.hawaii.edu/WHOTS/"
AGENT = "PachecoPortfolio/1.0 (+https://fcarvalhopacheco.github.io/fcpacheco/)"
MAX_PDF = 16_000_000
MAX_RESPONSE = 4_000_000
INTERVAL = 1.25


class Unavailable(Exception):
    """A public source failed. Keep the last reviewed records unchanged."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def permitted(url):
    """Restrict even links discovered on a trusted site to published collections."""
    if (
        not isinstance(url, str)
        or not url.isascii()
        or len(url) > 600
        or re.search(r"[\s\\#@]", url)
    ):
        return False
    u = urlsplit(url)
    if u.scheme != "https" or ".." in u.path or u.fragment:
        return False
    if u.netloc in ("pub.orcid.org", "api.crossref.org", "api.datacite.org"):
        return bool(
            re.fullmatch(
                {
                    "pub.orcid.org": r"/v3\.0/[\dX-]{19}/works",
                    "api.crossref.org": r"/works(?:/10\.\d{4,9}/[a-zA-Z0-9._/:;-]+)?",
                    "api.datacite.org": r"/dois(?:/10\.\d{4,9}/[a-zA-Z0-9._/:;-]+)?",
                }[u.netloc],
                u.path,
            )
        )
    # WHOTS-17 uses spaces in a public cruise report filename. Treat only
    # escaped spaces as separators, never accept escaped paths or controls.
    path = u.path.replace("%20", "_") if u.netloc == "www.soest.hawaii.edu" else u.path
    if u.query or not re.fullmatch(r"/[a-zA-Z0-9._/-]+", path):
        return False
    if re.search(r"plan|draft|schedul|internal|private|prelim", u.path, re.I):
        return False
    if u.netloc == "whots-annual-report.readthedocs.io":
        return bool(
            re.fullmatch(r"/_/downloads/whots\d{2,3}-data-report/en/latest/pdf/", u.path)
        )
    if u.netloc == "hahana.soest.hawaii.edu":
        return bool(
            re.fullmatch(
                r"/hot/(?:participants[35]?\.html|cruises1\.html|csreports/cs[0-9]{3,4}\.pdf|(?:proc_reports|reports)/[\w./-]+\.(?:html?|pdf))",
                u.path,
                re.I,
            )
        )
    if u.netloc == "www.soest.hawaii.edu":
        return bool(
            re.fullmatch(
                r"/whots/(?:(?:cruise_reports|documents)\.html|(?:proc_reports|reports|documents|cruise_reports)/[\w./-]+\.pdf|[\w-]+\.pdf)",
                path,
                re.I,
            )
        )
    return False


def delay(header, now=None):
    if not header:
        return 0
    try:
        return max(0, int(header))
    except ValueError:
        try:
            return max(
                0, (parsedate_to_datetime(header) - (now or datetime.now(UTC))).total_seconds()
            )
        except (TypeError, ValueError, OverflowError):
            return 0


def digest(body):
    return hashlib.sha256(body).hexdigest()


class Client:
    def __init__(self, opener=None, sleep=time.sleep):
        self.opener = opener or build_opener(ProxyHandler({}), NoRedirect())
        self.sleep = sleep
        self.next = {}
        self.robots = {}
        self.failures = {}
        self.n = 0
        self.received = set()
        self.http = {}
        self.typed = set()
        self.attempted = set()

    def _read(self, url, headers, limit, *, prefix=False):
        host = urlsplit(url).netloc
        req = Request(
            url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity", **headers}
        )
        for attempt in range(3):
            pause = self.next.get(host, 0) - time.monotonic()
            if self.failures.get(host, 0) >= 3 or pause > 30 or self.n >= 360:
                raise Unavailable("deferred after source limit")
            if pause > 0:
                self.sleep(pause)
            self.n += 1
            self.attempted.add(url)
            self.next[host] = time.monotonic() + INTERVAL
            wait = 2**attempt
            try:
                with self.opener.open(req, timeout=12) as response:
                    self.http[url] = response.status
                    if (
                        response.status not in ((200, 206) if prefix else (200,))
                        or response.url != url
                    ):
                        raise Unavailable("unexpected response")
                    # Do not pull a known oversize document just to reject it.
                    # Keep counting bytes even if the server omits or misstates the size.
                    size = response.headers.get("Content-Length")
                    if size is not None and not prefix:
                        if not re.fullmatch(r"[0-9]{1,20}", size.strip()):
                            raise Unavailable("invalid response length")
                        if int(size) > limit:
                            raise Unavailable("oversized response")
                    body = response.read(limit if prefix else limit + 1)
                    if not body:
                        raise Unavailable("empty response")
                    if len(body) > limit:
                        raise Unavailable("oversized response")
                    if size is not None and not prefix and len(body) != int(size):
                        raise Unavailable("inconsistent response length")
                    self.failures[host] = 0
                    return body, response.headers
            except HTTPError as exc:
                self.http[url] = exc.code
                exc.close()
                if exc.code == 304 and (
                    "If-None-Match" in headers or "If-Modified-Since" in headers
                ):
                    return None, {}
                if exc.code not in (408, 429, 500, 502, 503, 504):
                    raise Unavailable(f"HTTP {exc.code}") from None
                wait = max(wait, delay(exc.headers.get("Retry-After")))
                cause = f"HTTP {exc.code}"
            except (OSError, HTTPException):
                cause = "network unavailable"
            self.next[host] = time.monotonic() + max(wait, INTERVAL)
            if wait > 30:
                self.next[host] = float("inf")
                break
        self.failures[host] = self.failures.get(host, 0) + 1
        raise Unavailable(cause)

    def _policy(self, url):
        host = urlsplit(url).netloc
        if not host.endswith(".hawaii.edu") and host != "whots-annual-report.readthedocs.io":
            return
        if host not in self.robots:
            robot = RobotFileParser()
            self.robots[host] = None
            try:
                data, _ = self._read("https://" + host + "/robots.txt", {}, 512_000)
                robot.parse(data.decode("utf-8", "replace").splitlines())
            except Unavailable as error:
                if str(error) != "HTTP 404":
                    self.robots[host] = error
                    raise
                robot.allow_all = True
            self.robots[host] = robot
        rules = self.robots[host]
        if isinstance(rules, Unavailable):
            raise Unavailable("source policy unavailable")
        if rules is None or not rules.can_fetch(AGENT, url):
            raise Unavailable("source access policy")
        interval = max(INTERVAL, rules.crawl_delay(AGENT) or 0)
        if rate := rules.request_rate(AGENT):
            interval = max(interval, rate.seconds / max(rate.requests, 1))
        self.next[host] = self.next.get(host, 0) + interval - INTERVAL

    def fetch(self, url, kind, previous=None):
        if kind == "pdf" and not (url.lower().endswith(".pdf") or url.endswith("/pdf/")):
            raise Unavailable("not a report URL")
        if not permitted(url):
            raise Unavailable("outside approved collection")
        self._policy(url)
        headers = {
            "Accept": {
                "json": "application/vnd.orcid+json"
                if url.startswith("https://pub.orcid.org/")
                else "application/json",
                "html": "text/html",
                "pdf": "application/pdf",
            }[kind]
        }
        for name, key in (("ETag", "If-None-Match"), ("Last-Modified", "If-Modified-Since")):
            value = (previous or {}).get(name)
            if value and re.fullmatch(r"[\x20-\x7e]{1,160}", value):
                headers[key] = value
        body, meta = self._read(url, headers, MAX_PDF if kind == "pdf" else MAX_RESPONSE)
        if body is None:
            return None, previous
        mime = meta.get("Content-Type", "").partition(";")[0].strip().lower()
        expected = {
            "pdf": {"application/pdf", "application/octet-stream"},
            "html": {"text/html", "application/xhtml+xml"},
            "json": {
                "application/json",
                "application/vnd.orcid+json",
                "application/vnd.api+json",
                "application/vnd.crossref-api-message+json",
            },
        }
        if mime not in expected[kind]:
            raise ValueError("unexpected response type")
        self.typed.add(url)
        if kind == "pdf" and not body.startswith(b"%PDF-"):
            raise ValueError("expected PDF")
        if kind == "html" and not re.search(
            rb"<(?:html|head|body|pre|table|a)\b", body[:65536], re.I
        ):
            raise ValueError("expected HTML")
        info = {
            n: meta[n]
            for n in ("ETag", "Last-Modified")
            if n in meta and re.fullmatch(r"[\x20-\x7e]{1,160}", meta[n])
        }
        return body, dict(info, sha256=digest(body))

    def html(self, url):
        text = self.fetch(url, "html")[0].decode("utf-8", "replace")
        self.received.add(url)
        return text

    def json(self, url):
        data = json.loads(self.fetch(url, "json")[0])
        if not data or not isinstance(data, dict):
            raise ValueError("empty registry response")
        self.received.add(url)
        return data


def first_pages(body):
    """Bound untrusted extraction to a disposable process and the first two pages."""
    if not body.startswith(b"%PDF-") or len(body) > MAX_PDF:
        raise ValueError("expected PDF")
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), "--cover"],
            input=body,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=12,
        )
        text = result.stdout.decode("utf-8").strip()
    except (subprocess.SubprocessError, UnicodeError) as error:
        raise ValueError("unreadable PDF") from error
    if len(text) < 15 or len(text) > 24001:
        raise ValueError("unreadable cover")
    return text


if __name__ == "__main__" and sys.argv[1:] == ["--cover"]:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (9, 10))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (700_000_000, 700_000_000))
    from pypdf import PdfReader

    logging.disable(logging.CRITICAL)
    pdf = PdfReader(BytesIO(sys.stdin.buffer.read(MAX_PDF + 1)))
    if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 1500:
        raise ValueError("unsupported document")
    pages = [pdf.pages[i].extract_text()[:12000] for i in range(min(2, len(pdf.pages)))]
    sys.stdout.buffer.write("\f".join(pages).encode("utf-8"))
