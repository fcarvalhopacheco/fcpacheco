"""Read-only WHOTS media check. No requests during rendering or at page load."""

import argparse
import json
import re
from html import escape
from urllib.parse import urljoin

from sync_fetch import Client, Unavailable

HOME = "https://www.soest.hawaii.edu/whots/"
POSTER = "../../assets/whots-film.svg"
# Only manually confirmed, stable source URLs go here. The illustration links to the
# official player when the source file cannot be established in a static build.
# Credited native MP4, decoded and played across origins on 2026-12-15.
# The official source supplied no caption tracks. Recheck before adding any.
REVIEWED = (HOME + "media/whotsvideo.mp4",)
KINDS = {"mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm"}


def official(url, extensions):
    return (
        isinstance(url, str)
        and len(url) < 480
        and not re.search(r"\.\.|private|draft|plans?|internal|prelim", url, re.I)
        and bool(
            re.fullmatch(
                r"https://www\.soest\.hawaii\.edu/(?i:whots)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+",
                url.replace("%20", "_"),
            )
        )
        and url.rsplit(".", 1)[-1].lower() in extensions
    )


def candidates(html, home=HOME):
    """Do not treat unrelated gallery clips or page links as Fernando's video."""
    from bs4 import BeautifulSoup

    page = BeautifulSoup(html, "html.parser")
    videos = page.find_all("video")
    credit = " ".join(page.stripped_strings)
    if len(videos) != 1 or not re.search(r"Video by\s+Fernando C\.?\s+Pacheco\b", credit, re.I):
        raise Unavailable("single credited native video not established")
    video = videos[0]
    sources = []
    for tag in (video, *video.select("source[src]")):
        url = urljoin(home, tag.get("src", ""))
        if official(url, KINDS) and url not in sources:
            sources.append(url)
    if not sources or len(sources) > 4:
        raise Unavailable("no unambiguous official media sources")
    poster = urljoin(home, video.get("poster", ""))
    return {
        "sources": sources,
        "poster": poster if official(poster, {"jpg", "png", "webp", "jpeg"}) else None,
        "tracks": [
            url
            for t in video.select("track[src]")
            if official(url := urljoin(home, t["src"]), {"vtt"})
        ],
    }


def signature(url, data, mime):
    if not official(url, KINDS):
        raise Unavailable("unapproved media host or path")
    kind = KINDS[url.rsplit(".", 1)[-1].lower()]
    magic = data[:4] == b"\x1aE\xdf\xa3" if kind == "video/webm" else data[4:8] == b"ftyp"
    if mime.split(";")[0].lower() != kind or not magic:
        raise Unavailable("media type or file signature mismatch")
    return kind


def inspect(client):
    """Check at most four variants. Stop after reading the first 32 bytes per variant."""
    for home in (HOME, HOME.replace("/whots/", "/WHOTS/")):
        client._policy(home)
        try:
            page, _ = client._read(home, {}, 1_000_000)
            info = candidates(page.decode("utf-8", "replace"), home)
            break
        except Unavailable as exc:
            if home != HOME or str(exc) not in {
                "HTTP 404",
                "single credited native video not established",
                "no unambiguous official media sources",
            }:
                raise
    ok = []
    for url in info["sources"]:
        try:
            client._policy(url)
            data, headers = client._read(url, {"Range": "bytes=0-31"}, 32, prefix=True)
            kind = signature(url, data, headers.get("Content-Type", ""))
            ok.append({"url": url, "type": kind})
        except Unavailable:
            continue
    if not ok:
        raise Unavailable("no source passed the bounded file check")
    return {**info, "official": home, "verified": ok}


def player(urls=REVIEWED):
    if any(not official(url, KINDS) for url in urls):
        raise ValueError("Only the official WHOTS collection may supply the film.")
    link = f'<a href="{HOME}">Watch on WHOTS</a>'
    if urls:
        sources = "".join(
            f'<source src="{escape(url)}" type="{KINDS[url.rsplit(".", 1)[-1].lower()]}">'
            for url in urls
        )
        visual = (
            f'<video controls playsinline preload="none" poster="{POSTER}" '
            f'aria-label="WHOTS field video by Fernando C. Pacheco" aria-describedby="film-caption">{sources}{link}</video>'
        )
    else:
        visual = (
            f'<a class="film-still" href="{HOME}"><img src="{POSTER}" width="960" height="432" '
            'alt="Illustration of a blue mooring buoy in the swell, with a ship on the horizon." loading="lazy">'
            "<span>Watch on WHOTS ↗</span></a>"
        )
    return (
        f'<figure class="wh-film" id="whots-film">{visual}'
        '<figcaption id="film-caption">WHOTS at sea · Video by Fernando C. Pacheco. '
        "Fieldwork for the ocean station north of Oʻahu. "
        "The illustration shows the surface buoy and its weather instruments. "
        f"{link if urls else ''}</figcaption></figure>"
    )


def playback(info, *, published=False):
    """Exercise a user-initiated cross-site load without running external page scripts."""
    from playwright.sync_api import Error, sync_playwright

    from metadata import BASE

    urls = [entry["url"] for entry in info["verified"]]
    if published and tuple(urls) != REVIEWED:
        raise Unavailable("published video differs from the verified source")
    # Only the signed-out deployment probe loads the real site. The independent
    # collector tests the isolated player without requiring a live deployment.
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(service_workers="block")
        preview = BASE + "projects/whots/"

        media_requests = []

        def route(request):
            url = request.request.url
            if published and url.startswith(BASE):
                request.continue_()
            elif url == preview:
                request.fulfill(
                    content_type="text/html",
                    body=player(urls).replace(POSTER, "data:,") + "<button>Play</button>",
                )
            elif url in urls and request.request.resource_type == "media":
                media_requests.append(url)
                request.continue_()
            else:
                request.abort()

        page.route("**/*", route)
        try:
            page.goto(preview)
            video = page.locator("#whots-film video")
            video.scroll_into_view_if_needed()
            if media_requests or not video.evaluate(
                "v => v.paused && !v.autoplay && v.controls && v.preload === 'none'"
            ):
                raise Unavailable("unexpected video controls")
            if published:
                video.focus()
                video.press("Space")
            else:
                page.evaluate("""() => {
                    const video = document.querySelector('video');
                    document.querySelector('button').onclick = () => {
                        video.play().catch(() => {});
                    };
                }""")
                page.get_by_role("button", name="Play", exact=True).last.click()
            page.wait_for_function(
                """() => {
                const v = document.querySelector('#whots-film video');
                return v.currentTime > 0.25 && v.videoWidth > 0 && v.readyState >= 2;
            }""",
                timeout=20000,
            )
            result = video.evaluate(
                "v => { v.pause(); return [v.currentSrc, v.videoWidth, v.videoHeight] }"
            )
            if result[0] not in media_requests:
                raise Unavailable("unexpected video selected")
            return result
        except Error:
            raise Unavailable("browser could not verify a playing frame") from None
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--playback", action="store_true")
    mode.add_argument("--published", action="store_true", help="Test the live Pages player")
    options = parser.parse_args()
    try:
        media = inspect(Client())
        print(json.dumps(media, indent=2), flush=True)
        if options.playback or options.published:
            result = playback(media, published=options.published)
            print(
                "Published playback verified" if options.published else "Playback verified",
                json.dumps(result),
            )
    except Unavailable as exc:
        raise SystemExit(f"WHOTS media unavailable · {exc}") from None
