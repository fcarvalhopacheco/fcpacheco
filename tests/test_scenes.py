"""Illustrations derive from approved inputs. No external websites, images or videos."""

from xml.etree import ElementTree

import pytest
from bs4 import BeautifulSoup

import ocean
import scenes
import whots_media as media


def test_vector_sources_are_standalone_local_artwork():
    for name in scenes.DRAWINGS:
        doc = ElementTree.fromstring(scenes.drawing(name))
        assert doc.tag == "{http://www.w3.org/2000/svg}svg" and doc.get("viewBox")
        assert not doc.findall(".//{*}script")
        for tag in doc.iter():
            if "href" in tag.attrib:
                assert tag.get("href").startswith("#")
            assert not any(a.startswith("on") for a in tag.attrib)


def test_whots19_upper_scale_and_reference_frame():
    samples = ocean.rows("whots-depths.csv")
    items = list(scenes.stations(samples))
    assert len(items) == len(samples) + 4
    opts = BeautifulSoup(scenes.mooring(), "html.parser").select("#wh-depth option")
    assert len(opts) == len(items)
    for row, option in zip(samples, opts[2:-2], strict=True):
        depth = row["depth_m"]
        assert option["value"] == "z" + depth
        assert float(option["data-y"]) == 2 * float(depth)
        assert option["data-kind"] == row["instrument"]
        seconds = int(row["interval_s"])
        if row["instrument"] == "ADCP":
            assert f"{seconds // 60} min" in option["data-unit"]
            assert "looks up" in option["data-note"]
        else:
            assert str(seconds) in option["data-unit"]
    assert [(k, z) for k, _, z, *_ in items[-2:]] == [
        ("deep", "39 m above anchor"),
        ("anchor", "Seafloor"),
    ]
    assert "March 25, 2024" in scenes.coverage()
    assert "June 6, 2024" in scenes.coverage()


CREDIT = "<p>Video by Fernando C. Pacheco</p>"
FILM = (
    '<video poster="img/preview.jpg"><source src="clip.webm"><source src="movie.mp4"></video>'
)


def test_media_metadata_and_fail_closed_player():
    info = media.candidates(FILM + CREDIT)
    assert info["poster"] == media.HOME + "img/preview.jpg"
    assert info["sources"] == [media.HOME + "clip.webm", media.HOME + "movie.mp4"]
    assert not BeautifulSoup(media.player(()), "html.parser").select("video")
    doc = BeautifulSoup(media.player(info["sources"]), "html.parser")
    assert doc.video["preload"] == "none" and doc.video.has_attr("controls")
    assert doc.video.has_attr("playsinline") and not doc.video.has_attr("autoplay")
    assert doc.video["poster"] == "../../assets/whots-film.svg"
    assert doc.find(id=doc.video["aria-describedby"])
    assert len(doc.video.find_all("source")) == 2
    assert doc.video.a["href"] == media.HOME
    live = BeautifulSoup(media.player(), "html.parser")
    assert live.video.source["src"] == media.HOME + "media/whotsvideo.mp4"
    assert live.video.source["type"] == "video/mp4"
    assert live.figcaption.a["href"] == media.HOME
    assert not live.video.has_attr("autoplay") and live.video["preload"] == "none"
    for body in (
        FILM,
        FILM + FILM + CREDIT,
        '<video src="https://example.org/a.mp4"></video>' + CREDIT,
    ):
        with pytest.raises(media.Unavailable):
            media.candidates(body)


@pytest.mark.parametrize(
    "path",
    [
        "../x.mp4",
        "private.mp4",
        "x.mp4?key=value",
        "x%2f.mp4",
        "x.mp4#fragment",
        "a.html",
        'x.mp4" onerror="x',
    ],
)
def test_reject_unapproved_media_paths(path):
    with pytest.raises(ValueError):
        media.player([media.HOME + path])


def test_media_signatures_are_required():
    body = b"\x00\x00\x00\x18ftypisom"
    assert media.signature(media.HOME + "a.mp4", body, "video/mp4") == "video/mp4"
    for mime, data in [("text/html", body), ("video/mp4", b"<html>"), ("video/mp4", b"")]:
        with pytest.raises(media.Unavailable):
            media.signature(media.HOME + "a.mp4", data, mime)

    class Fixture:
        def _policy(self, url):
            assert url.startswith(media.HOME)

        def _read(self, url, headers, limit, *, prefix=False):
            if url == media.HOME:
                return (FILM + CREDIT).encode(), {}
            assert prefix and limit == 32 and headers == {"Range": "bytes=0-31"}
            return body, {"Content-Type": "video/mp4"}

    info = media.inspect(Fixture())
    assert info["verified"] == [{"url": media.HOME + "movie.mp4", "type": "video/mp4"}]


def test_forecast_interactive_stamps_match_every_point():
    import json
    from datetime import datetime, timedelta

    html = BeautifulSoup(scenes.forecast(), "html.parser")
    frames = json.loads(html.select_one(".wave-tools")["data-frames"])
    entries = ocean.rows("aloha-waves.csv")
    for frame, entry, point in zip(frames, entries, ocean.wave_points(entries), strict=True):
        lead, height, utc, hst, x, y = frame
        dt = datetime.fromisoformat(entry["valid_utc"])
        local = dt - timedelta(hours=10)
        assert int(lead) == int(entry["lead_hours"]) and height == entry["htsgw_m"] + " m"
        assert (x, y) == point[:2]
        assert utc == f"{dt.day} Dec · {dt.hour:02d}:00 UTC"
        assert hst == f"{local.day} Dec · {local.hour:02d}:00 HST"
    assert html.input["value"] == "114"


def test_compare_canonical_site_visits_and_endpoints():
    html = BeautifulSoup(scenes.shared_years(), "html.parser")
    expected = {
        s["site"]: (s["start_year"], s["end_year"], s["visits"])
        for s in ocean.rows("spots.csv")
    }
    for select in html.select("select"):
        assert {
            o.text: (o["data-first"], o["data-last"], o["data-visits"])
            for o in select.select("option")
        } == expected
