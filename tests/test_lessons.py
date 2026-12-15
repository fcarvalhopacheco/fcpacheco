"""Test teaching behavior through the generated visitor downloads."""

import ast
import json
import math
import sqlite3
import sys
from pathlib import Path
from runpy import run_path

import nbformat
import pytest

from examples import ollama, provider
from lessons import LESSONS, MODULES
from metadata import BASE


@pytest.mark.parametrize("slug", LESSONS)
def test_one_source(slug):
    download = Path("downloads")
    doc = (Path("tutorials") / slug / "index.qmd").read_text()
    assert (download / f"{slug}.qmd").read_text() == doc
    name = f"{slug}.ipynb"
    local, lite = [
        nbformat.read(folder / name, as_version=4) for folder in (download, Path("labs/files"))
    ]
    assert local.metadata.kernelspec.name == "python3"
    assert lite.metadata.kernelspec.name == "python"
    assert local.metadata.authors == lite.metadata.authors
    assert local.metadata.portfolio == lite.metadata.portfolio
    assert local.metadata.portfolio.id == slug
    assert local.metadata.authors[0].name in local.cells[0].source
    assert local.cells == lite.cells
    assert local.cells[0].source.startswith("# ")
    assert f"[Return to the tutorial]({BASE}tutorials/{slug}/)" in local.cells[0].source
    assert f"[Notebook help]({BASE}getting-started/notebooks.html)" in local.cells[0].source
    assert all("<!-- web-only -->" not in c.source for c in local.cells)
    if slug == "access":
        text = "\n".join(c.source for c in local.cells if c.cell_type == "markdown")
        assert "## Describe the SQLite tables" in text
        assert "{#describe-the-tables}" not in text
    sources = []
    nbformat.validate(local)
    nbformat.validate(lite)
    for cell in local.cells:
        if cell.cell_type == "code":
            assert not cell.outputs and cell.execution_count is None
            assert cell.source in doc
            sources.append(cell.source)
        else:
            assert "[@" not in cell.source and "@eq-" not in cell.source
    assert sources
    script = (download / f"{slug}.py").read_text()
    assert local.metadata.portfolio.source in script.splitlines()[1]
    assert "\n\n\n".join(sources) + "\n" == script.split("\n\n", 1)[1]
    for module in MODULES.get(slug, {}):
        nodes = ast.parse((download / (module + ".py")).read_text()).body
        assert all(ast.unparse(n) in ast.unparse(ast.parse("\n".join(sources))) for n in nodes)


def test_seed_and_grade(monkeypatch):
    import matplotlib.pyplot as plt

    # Check chart values without trying to open a desktop plot in headless pytest.
    monkeypatch.setattr(plt, "show", lambda: None)
    sample = run_path("downloads/sampling.py")
    assert [bar.get_height() for bar in sample["bars"]] == pytest.approx(
        sample["probabilities"]
    )
    plt.close(sample["fig"])
    assert sample["counts"] == dict(zip("ABCDE", (1273, 483, 172, 53, 19), strict=True))
    grade = sample["grade_response"]
    for raw in ("", "bad"):
        assert grade(raw) == "invalid JSON"
    assert grade("[]") == grade('{"shelf": 4}') == "wrong fields"
    record = {"shelf": 4, "source": "note-3", "box": "R7"}
    assert grade(json.dumps(record)) == "verified"
    for value in [True, 4.0, "4", None]:
        assert grade(json.dumps({**record, "shelf": value})) == "wrong types"
    assert grade(json.dumps({**record, "source": "note-4"})) == "disagrees with record"


def test_access_boundary_and_audit():
    access = run_path("downloads/access.py")
    db = access["db"]
    try:
        assert db.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("INSERT INTO ticket VALUES (?, ?, ?)", (18, "print", "draft"))
        events = []
        for identity, allowed in (
            ("rio", 11),
            ("kit", 12),
            ("sam", None),
            ("missing", None),
        ):
            tool = access["ticket_tool"](db, identity, events)
            for record in (11, 12, None, "11", True, 12.0, 0, -2, 2**63):
                ok = type(record) is int and record == allowed
                assert (tool(record) is not None) == ok
                assert events[-1] == {
                    "operation": "ticket_summary",
                    "decision": "returned" if ok else "unavailable",
                }
        assert len(events) == 36
        assert sum(e["decision"] == "returned" for e in events) == 2
    finally:
        db.close()


@pytest.mark.parametrize("vector", [(), (0, 0), (math.inf, 1), (math.nan, 0), (1,)])
def test_invalid_embeddings(vector):
    m = run_path("downloads/router.py")
    with pytest.raises(ValueError):
        m["cosine"](vector, (1, 0))


def test_routing_and_network_boundary():
    routes = run_path("downloads/routing.py")
    cosine, choose = routes["cosine"], routes["decision"]
    refs = routes["anchors"]
    assert cosine((2, 0), (1, 0)) == pytest.approx(1)
    assert cosine((0, 2), (1, 0)) == pytest.approx(0)
    assert routes["overlap"]("Polish this", "Rewrite it") == 0
    assert choose((1, 1), refs, gateway_allowed=True, gap=0)[0] == "clarify"
    assert choose((1, 0), refs)[0] == "local"
    for allowed in [None, False, "True", 1]:
        assert choose((0, 1), refs, gateway_allowed=allowed)[0] == "hold"
    assert choose((0, 1), refs, gateway_allowed=True)[0] == "gateway"
    for route in ("hold", "clarify", "local"):
        assert routes["outbound"]("example", route) is None
    assert routes["outbound"]("example", "gateway") == {"prompt": "example"}


def test_trace_and_regression():
    m = run_path("downloads/evaluations.py")
    assert m["before"]["library-note"] == {"source": False, "text": False, "tool": True}
    assert m["failures"](m["after"]) == []
    assert m["failures"](m["evaluate"](m["regression"])) == ["library-note"]
    for catalog, hits in [(m["catalog"], 0), (m["updated"], 1)]:
        _, trace = m["answer"](catalog, "library-note", "x")
        parent, child = trace
        assert parent["trace"] == child["trace"] == "x"
        assert parent["span"] == child["parent"]
        assert child["hits"] == hits


class StubConnection:
    def __init__(self, payload):
        self.payload = payload
        self.closed = False
        self.status = 200

    def request(self, method, endpoint, body, headers):
        self.sent = method, endpoint, json.loads(body), headers

    def getresponse(self):
        return self

    def read(self, size):
        return json.dumps(self.payload).encode()

    def close(self):
        self.closed = True


def test_provider_opt_in(monkeypatch):
    fake = StubConnection({"choices": []})
    monkeypatch.setattr(provider.http.client, "HTTPSConnection", lambda *a, **kw: fake)
    monkeypatch.setattr(sys, "argv", ["provider.py", "example"])
    with pytest.raises(SystemExit):
        provider.main()
    assert not hasattr(fake, "sent")
    assert provider.request("example", 0, "unused") == {"choices": []}
    assert fake.sent[:2] == ("POST", "/v1/chat/completions")
    assert fake.sent[2]["messages"][0]["content"] == provider.PROMPT
    assert fake.sent[2]["temperature"] == 0 and fake.closed


def test_ollama_is_local_only(monkeypatch):
    fake = StubConnection({"embeddings": [[1, 0], [0, 1], [1, 0]]})

    def connect(host, port, timeout):
        assert host == "127.0.0.1" and port == 11434
        return fake

    monkeypatch.setattr(ollama.http.client, "HTTPConnection", connect)
    with pytest.raises(ValueError):
        ollama.embeddings("cloud-model")
    assert ollama.embeddings("example") == fake.payload["embeddings"]
    assert fake.sent[1] == "/api/embed"
    assert fake.sent[2]["input"] == ollama.TEXTS
    assert fake.closed
