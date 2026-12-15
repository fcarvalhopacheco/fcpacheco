"""Verify optional terminal examples without a service, private data or credentials."""

import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from examples import assistant, ollama, provider, report, tracing, transport


def connection(data, status=200):
    client = Mock(status=status)
    client.getresponse.return_value = client
    client.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return client


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def stop(*args, **kwargs):
        pytest.fail("An example attempted a real connection or credential prompt.")

    monkeypatch.setattr(transport.http.client, "HTTPConnection", stop)
    monkeypatch.setattr(transport.http.client, "HTTPSConnection", stop)
    monkeypatch.setattr(transport.getpass, "getpass", stop)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500])
def test_http_errors_do_not_print_answers(status):
    client = connection({"error": "untrusted response text"}, status)
    with pytest.raises(transport.ServiceError, match=f"HTTP {status}") as exc:
        transport.post(client, "/test", {})
    assert "untrusted" not in str(exc.value)
    client.read.assert_not_called()
    client.close.assert_called_once()


@pytest.mark.parametrize("failure", [TimeoutError, ConnectionRefusedError])
def test_unavailable_service(failure):
    client = connection({})
    client.request.side_effect = failure
    with pytest.raises(transport.ServiceError):
        transport.post(client, "/test", {})
    client.close.assert_called_once()


@pytest.mark.parametrize("data", [b"no JSON", None, [], {"error": "hidden"}])
def test_bad_body(data):
    with pytest.raises(transport.ServiceError):
        transport.post(connection(data), "/test", {})


@pytest.mark.parametrize("value", ["", "new line\n", "space here", "é"])
def test_credential_format(value):
    with pytest.raises(transport.ServiceError):
        transport.public_reply("test", "prompt", value)


def test_no_interactive_input(monkeypatch):
    monkeypatch.setattr(transport.sys.stdin, "isatty", lambda: False)
    with pytest.raises(transport.ServiceError, match="terminal"):
        transport.secret("Test")


@pytest.mark.parametrize(
    "cli, arguments",
    [
        (provider, ["model"]),
        (provider, ["", "--send"]),
        (provider, ["model", "--send", "--local"]),
        (provider, ["model", "--send", "--trials", "2"]),
        (provider, ["model", "--send", "--temperature", "1"]),
        (provider, ["model", "--local", "--temperature", "nan"]),
        (provider, ["model", "--local", "--top-p", "0"]),
        (provider, ["model", "--local", "--top-k", "0"]),
        (provider, ["model", "--local", "--effort", "medium"]),
        (ollama, ["model", "--send", "--case", "restricted", "--public-model", "other"]),
        (ollama, ["model", "--send", "--case", "research"]),
        (ollama, ["model", "--case", "research", "--public-model", "other"]),
        (ollama, ["model", "--send", "--evaluate"]),
        (tracing, ["--send"]),
        (tracing, ["--send", "--region", "us", "--chat", "model"]),
    ],
)
def test_invalid_opt_in_is_refused_before_io(monkeypatch, cli, arguments):
    monkeypatch.setattr(sys, "argv", ["test", *arguments])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2


@pytest.mark.parametrize("name", ["", "qwen:cloud", "CLOUD-tag", "https://remote"])
def test_reject_nonlocal_model_names(name):
    with pytest.raises(ValueError):
        transport.check_local(name)


@pytest.mark.parametrize("info", [{}, {"details": {"format": "gguf"}, "remote_host": "host"}])
def test_reject_uncertain_model_before_prompt(monkeypatch, info):
    client = connection(info)
    monkeypatch.setattr(transport, "local_connection", lambda: client)
    with pytest.raises(transport.ServiceError):
        transport.check_local("alias")
    client.request.assert_called_once()
    assert client.request.call_args.args[1] == "/api/show"


def test_local_chat_settings_and_counts(monkeypatch):
    client = connection(
        {"message": {"content": "test"}, "done": True, "prompt_eval_count": 8, "eval_count": 2}
    )
    factory = Mock(return_value=client)
    monkeypatch.setattr(transport.http.client, "HTTPConnection", factory)
    answer = transport.local_chat("x", "prompt", temperature=1.3, top_p=0.7, top_k=3)
    assert answer == transport.Reply("test", 8, 2)
    assert factory.call_args.args == ("127.0.0.1", 11434)
    method, path, raw, headers = client.request.call_args.args
    assert (method, path) == ("POST", "/api/chat")
    assert "Authorization" not in headers
    sent = json.loads(raw)
    assert sent["stream"] is False
    assert sent["options"]["temperature"] == 1.3
    assert sent["options"]["top_k"] == 3
    assert sent["options"]["top_p"] == 0.7


@pytest.mark.parametrize(
    "payload",
    [
        {"done": False, "message": {"content": "partial"}},
        {"done": True, "message": {"content": ""}},
        {"done": True, "message": {"content": "partial"}, "done_reason": "length"},
        {"done": True, "message": {"content": "x"}, "eval_count": -1},
        {"done": True, "message": None},
    ],
)
def test_local_incomplete_reply(monkeypatch, payload):
    monkeypatch.setattr(transport, "local_connection", lambda: connection(payload))
    with pytest.raises(transport.ServiceError):
        transport.local_chat("model", "prompt")


def test_repeat_local_extraction(monkeypatch, capsys):
    text = json.dumps({"box": "R7", "shelf": 4, "source": "note-3"})
    chat = Mock(return_value=transport.Reply(text, 11, 5))
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    monkeypatch.setattr(transport, "local_chat", chat)
    monkeypatch.setattr(sys, "argv", ["provider", "model", "--local", "--trials", "2"])
    provider.main()
    assert chat.call_count == 2
    assert chat.call_args.kwargs["schema"] == provider.schema("extract")
    output = capsys.readouterr().out
    assert output.count("Grade: verified") == 2
    assert "Distinct strings: 1" in output
    assert "Mean pairwise word-set distance: 0.0" in output


def test_openai_one_explicit_request(monkeypatch, capsys):
    text = json.dumps(report.DATES)
    client = connection(
        {
            "status": "completed",
            "output": [
                {"type": "reasoning"},
                {"type": "message", "content": [{"type": "output_text", "text": text}]},
            ],
            "usage": {"input_tokens": 42, "output_tokens": 12},
        }
    )
    factory = Mock(return_value=client)
    monkeypatch.setattr(transport.http.client, "HTTPSConnection", factory)
    monkeypatch.setattr(transport, "secret", lambda label: "test-only")
    monkeypatch.setattr(sys, "argv", ["provider", "model", "--task", "report", "--send"])
    provider.main()
    client.request.assert_called_once()
    assert factory.call_args.args == ("api.openai.com",)
    method, path, body, headers = client.request.call_args.args
    assert (method, path) == ("POST", "/v1/responses")
    assert headers["Authorization"] == "Bearer test-only"
    payload = json.loads(body)
    assert payload["store"] is False
    assert payload["input"] == provider.PROMPTS["report"]
    assert payload["text"]["format"]["strict"] is True
    assert "temperature" not in payload
    output = capsys.readouterr().out
    assert "verified" in output and "42 12" in output and "test-only" not in output


@pytest.mark.parametrize(
    "data",
    [
        {"status": "incomplete"},
        {"status": "completed", "output": None},
        {
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "refusal"}]}],
        },
    ],
)
def test_refuse_unexpected_api_reply(monkeypatch, data):
    monkeypatch.setattr(
        transport.http.client, "HTTPSConnection", Mock(return_value=connection(data))
    )
    with pytest.raises(transport.ServiceError):
        transport.public_reply("test", "public", "test-only")


def test_brainstorm_and_report_rubrics():
    valid = {"idea": "Print double-sided", "budget_usd": 0, "days": 14}
    assert "review feasibility" in provider.check("brainstorm", json.dumps(valid))
    for bad in ({"days": 13}, {"budget_usd": 51}, {"budget_usd": True}, {"idea": ""}):
        assert provider.check("brainstorm", json.dumps(valid | bad)).startswith("check")
    assert provider.check("report", "not json") == "invalid JSON"
    assert provider.check("report", json.dumps(report.DATES)) == "verified"
    assert "check" in provider.check("report", json.dumps(dict.fromkeys(report.DATES, "?")))
    assert provider.distance("One two", "two One") == 0
    assert provider.distance("One", "two") == 1


@pytest.mark.parametrize(
    "text",
    [
        "malformed",
        "[]",
        '{"operation":"ticket_summary","ticket_id":12,"ticket_id":11}',
        '{"operation":"other","operation":"ticket_summary","ticket_id":11}',
        '{"operation":"ticket_summary","ticket_id":true}',
        '{"operation":"ticket_summary","ticket_id":11.0}',
        '{"operation":"ticket_summary","ticket_id":12}',
        '{"operation":"ticket_summary","ticket_id":11,"role":"reader"}',
        '{"operation":"anything","ticket_id":11}',
    ],
)
def test_unapproved_call_never_reaches_database(text):
    lookup = Mock()
    assert transport.lesson("policy").run_lookup(text, 11, lookup) is None
    lookup.assert_not_called()


@pytest.mark.parametrize(
    "user, expected",
    [
        ("rio", "Order recycled paper"),
        ("kit", "Ticket unavailable."),
        ("sam", "Ticket unavailable."),
    ],
)
def test_model_proposal_obeys_sqlite_policy(monkeypatch, capsys, user, expected):
    proposal = transport.Reply('{"operation":"ticket_summary","ticket_id":11}', 8, 3)
    chat = Mock(return_value=proposal)
    monkeypatch.setattr(transport, "local_chat", chat)
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    monkeypatch.setattr(sys, "argv", ["assistant", "model", "--user", user, "--ticket", "11"])
    assistant.main()
    assert f"Assistant: {expected}" in capsys.readouterr().out
    assert user not in chat.call_args.args[1]
    assert "Order recycled paper" not in chat.call_args.args[1]


def test_router_has_distinct_semantic_and_permission_checks():
    vectors = [[0, 1], [1, 0], [0, 1]]
    assert ollama.classify("research", vectors)[0] == "hold"
    assert ollama.classify("research", vectors, send=True)[0] == "gateway"
    for other in ("edit", "restricted", "ambiguous"):
        assert ollama.classify(other, vectors, send=True)[0] == "hold"
    assert ollama.classify("research", [[1, 1], *vectors[1:]], send=True)[0] == "clarify"
    assert ollama.classify("edit", [[1, 0], *vectors[1:]])[0] == "local"


def test_evaluation_only_classifies_and_counts(monkeypatch, capsys):
    # One deliberate miss shows the count changes when the encoder disagrees.
    edit, research = [1, 0], [0, 1]
    fake = Mock(side_effect=[[v, edit, research] for v in (edit, research, research, edit)])
    monkeypatch.setattr(ollama, "embeddings", fake)
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    monkeypatch.setattr(sys, "argv", ["router", "encoder", "--evaluate"])
    ollama.main()
    assert fake.call_count == 4
    output = capsys.readouterr().out
    assert output.count("External prompt: null") == 4
    assert "Expected routes matched: 3/4" in output


@pytest.mark.parametrize("confident", [True, False])
def test_gateway_only_for_confident_public_case(monkeypatch, confident):
    query = [0, 1] if confident else [1, 1]
    monkeypatch.setattr(ollama, "embeddings", lambda *args: [query, [1, 0], [0, 1]])
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    secret = Mock(return_value="test-only")
    request = Mock(return_value=transport.Reply("example", 8, 1))
    monkeypatch.setattr(transport, "secret", secret)
    monkeypatch.setattr(transport, "public_reply", request)
    monkeypatch.setattr(
        sys,
        "argv",
        ["router", "encoder", "--case", "research", "--public-model", "x", "--send"],
    )
    ollama.main()
    if confident:
        secret.assert_called_once()
        request.assert_called_once_with("x", ollama.CASES["research"], "test-only")
    else:
        secret.assert_not_called()
        request.assert_not_called()


@pytest.mark.parametrize("vectors", [[], [[0, 0]], [[True, 1]], [[0, None]], [[1, 1]]])
def test_bad_embeddings(monkeypatch, vectors):
    client = connection({"embeddings": vectors})
    monkeypatch.setattr(transport.http.client, "HTTPConnection", Mock(return_value=client))
    with pytest.raises(transport.ServiceError):
        ollama.embeddings("example", ["sentence"])


def test_missing_evidence_does_not_call_model():
    from contextlib import nullcontext

    tracer = Mock()
    tracer.start_as_current_span.side_effect = lambda name: nullcontext(Mock())
    question = tracing.CASES["recovered"][0]
    assert tracing.answer(question, {}, tracer, model="example") == ("No evidence", None)
    assert tracing.answer(question, report.NOTES, tracer) == (
        report.DATES["recovered"],
        report.SOURCE,
    )
    assert tracing.search(tracing.CASES["serviced"][0], report.NOTES) == []


def test_export_rejects_unexpected_attributes_and_missing_spans():
    def span(trace, name, fields, parent=None):
        return SimpleNamespace(
            context=SimpleNamespace(trace_id=trace),
            name=name,
            attributes=fields,
            parent=parent,
            resource=SimpleNamespace(attributes={"service.name": tracing.SERVICE}),
            instrumentation_scope=SimpleNamespace(name="portfolio.lesson"),
            events=[],
            links=[],
            status=SimpleNamespace(description=None),
        )

    spans = []
    for phase in ("before", "after"):
        for case in tracing.CASES:
            trace = len(spans)
            ok = (phase, case) != ("before", "recovered")
            root = span(trace, "answer", {"phase": phase, "case": case, "check.passed": ok})
            hits = int(ok and case != "serviced")
            spans.extend([root, span(trace, "search", {"search.hits": hits}, root.context)])
    tracing.check_export(spans)
    with pytest.raises(transport.ServiceError, match="No data sent"):
        tracing.publish(spans[:-1], "us")
    spans[0].attributes["question"] = "unintended metadata"
    with pytest.raises(transport.ServiceError, match="No data sent"):
        tracing.publish(spans, "us")
