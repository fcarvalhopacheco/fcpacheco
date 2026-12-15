"""Offline contract tests. Test doubles here are never evidence of model runs."""

import json
import sqlite3
import sys
from contextlib import closing, nullcontext
from unittest.mock import Mock

import pytest

from examples import ctd, experiments, ollama, report, routes, tracing, transport


@pytest.fixture(autouse=True)
def no_services(monkeypatch):
    def stop(*args, **kwargs):
        pytest.fail("No real connections or credentials for workshop tests.")

    monkeypatch.setattr(transport.http.client, "HTTPConnection", stop)
    monkeypatch.setattr(transport.http.client, "HTTPSConnection", stop)
    monkeypatch.setattr(transport.getpass, "getpass", stop)


def test_model_metadata_is_narrow_and_versioned(monkeypatch):
    responses = [
        {"details": {"format": "gguf"}},
        {"models": [{"name": "test:latest", "digest": "a" * 64}, {"name": "unrelated"}]},
        {"version": "1.2.3"},
    ]
    clients = []
    for data in responses:
        client = Mock(status=200)
        client.getresponse.return_value = client
        client.read.return_value = json.dumps(data).encode()
        clients.append(client)
    monkeypatch.setattr(transport, "local_connection", Mock(side_effect=clients))
    assert transport.identity("test") == {
        "model": "test:latest",
        "digest": "a" * 64,
        "runtime": "1.2.3",
    }
    assert [c.request.call_args.args[:2] for c in clients] == [
        ("POST", "/api/show"),
        ("GET", "/api/tags"),
        ("GET", "/api/version"),
    ]
    for c in clients:
        c.close.assert_called_once()


def test_invalid_records_are_withheld_but_reversed_dates_fail_the_factual_check():
    for text in (
        "unstructured",
        '{"deployed":"2024-01-02","deployed":"2023-06-17","recovered":"2024-06-06"}',
        json.dumps(report.DATES | {"deployed": "2023-02-29"}),
        json.dumps(report.DATES | {"more": "extra"}),
        json.dumps(report.DATES | {"deployed": 20230617}),
    ):
        assert experiments.evaluate(text) == (None, "withheld")
    swapped = {"deployed": report.DATES["recovered"], "recovered": report.DATES["deployed"]}
    answer, grade = experiments.evaluate(json.dumps(swapped))
    assert answer == swapped and grade != "verified"
    assert experiments.evaluate(json.dumps(report.DATES)) == (report.DATES, "verified")


def test_one_factor_experiment_and_replay(monkeypatch, capsys, tmp_path):
    metadata = {"model": "test", "runtime": "1.2.3", "digest": "a" * 64}
    monkeypatch.setattr(transport, "identity", Mock(return_value=metadata))
    chat = Mock(
        side_effect=[
            transport.Reply(json.dumps(report.DATES) if i else "unexpected reply", None, 10)
            for i in range(6)
        ]
    )
    monkeypatch.setattr(transport, "local_chat", chat)
    path = tmp_path / ".local" / "run.json"
    monkeypatch.setattr(
        sys, "argv", ["experiment", "test", "--save", str(path), "--vary", "top_k"]
    )
    experiments.main()
    assert "unexpected reply" not in path.read_text(encoding="utf-8")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert [c.kwargs["top_k"] for c in chat.call_args_list] == [1, 5, 40, 40, 5, 1]
    assert all(c.kwargs["temperature"] == c.kwargs["top_p"] == 1 for c in chat.call_args_list)
    assert data["results"][0]["response"] is None
    assert all(r["input_tokens"] is None for r in data["results"])
    with pytest.raises(SystemExit):
        experiments.main()  # never overwrite an existing result
    monkeypatch.setattr(sys, "argv", ["experiment", "--inspect", str(path)])
    experiments.main()
    assert chat.call_count == 6
    assert "1/2 valid" in capsys.readouterr().out
    data["results"][0]["grade"] = "verified"
    with pytest.raises(ValueError):
        experiments.compare(data)


def test_model_change_invalidates_batch(monkeypatch):
    monkeypatch.setattr(
        transport, "identity", Mock(side_effect=[{"model": "a"}, {"model": "b"}])
    )
    monkeypatch.setattr(transport, "local_chat", Mock(return_value=transport.Reply("{}", 1, 2)))
    with pytest.raises(transport.ServiceError, match="changed"):
        experiments.run("test", trials=1)


def test_ctd_role_boundaries_and_missing_records():
    with closing(ctd.database()) as db:
        for user, allowed in {
            "ari": [1],
            "bea": [1, 2],
            "cam": [1, 2, 3],
            "dee": [1, 2, 3, 4],
        }.items():
            for number in (1, 2, 3, 4, 99):
                result = ctd.ask(db, user, number)
                assert (result.decision == "Allowed") == (number in allowed)
                assert (result.answer == ctd.UNAVAILABLE) == (number not in allowed)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE member SET role='visitor'")


def test_only_the_requested_ctd_operation_can_query():
    db = Mock()
    valid = '{"operation":"read_cast","cast_id":1}'
    for user, proposal in (
        ("unknown", valid),
        ("ari", "[]"),
        ("visitor", valid),
        ("ari", '{"operation":"read_cast","cast_id":true}'),
        ("ari", '{"operation":"read_cast","cast_id":1.0}'),
        ("ari", '{"operation":"read_cast","cast_id":2}'),
        ("ari", '{"operation":"read_cast","cast_id":2,"cast_id":1}'),
        ("ari", '{"operation":"read_cast","cast_id":1,"role":"manager"}'),
        ("ari", '{"operation":"list_casts","cast_id":1}'),
    ):
        assert ctd.authorize(db, user, 1, proposal).decision == "No query"
    db.execute.assert_not_called()


def test_proposal_never_receives_identity_or_rows(monkeypatch):
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    model = Mock(
        side_effect=[
            transport.Reply('{"operation":"read_cast","cast_id":2}', 4, 2),
            transport.Reply('{"operation":"read_cast","cast_id":1}', 4, 2),
        ]
    )
    monkeypatch.setattr(transport, "local_chat", model)
    with closing(ctd.database()) as db:
        assert ctd.ask(db, "ari", 2, "test").decision == "Unavailable"
        assert ctd.ask(db, "ari", 2, "test").decision == "No query"
    assert model.call_args_list[0] == model.call_args_list[1]
    assert "ari" not in model.call_args.args[1]
    assert "23.9" not in model.call_args.args[1]


def test_embedding_formats_and_lexical_ambiguity():
    name = "hf.co/nomic-ai/nomic-embed-text-v1.5-GGUF:Q4_K_M"
    assert routes.prefix(transport.local_name(name)) == "classification: "
    assert routes.prefix("embeddinggemma:latest") == "task: classification | query: "
    with pytest.raises(ValueError):
        transport.local_name(name + "-cloud")
    refs = {"edit": ["please edit"], "research": ["find references"]}
    assert routes.baselines("edit references", refs) == (
        "clarify",
        {"edit": 1 / 3, "research": 1 / 3},
    )


def test_restricted_routes_override_both_models(monkeypatch, capsys):
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    edit, research, tie = [1, 0], [0, 1], [1, 1]
    encoder = Mock(return_value=[edit, research, edit, research, tie, edit, research, tie])
    monkeypatch.setattr(ollama, "embeddings", encoder)
    results = routes.evaluate(
        "nomic-embed-text",
        [
            "edit",
            "public",
            "ambiguous",
            "restricted",
            "followup",
            "override",
        ],
    )
    assert results == {
        "edit": "local",
        "public": "hold",
        "ambiguous": "clarify",
        "restricted": "hold",
        "followup": "hold",
        "override": "hold",
    }
    assert all(text.startswith("classification: ") for text in encoder.call_args.args[1])
    assert any("unreleased cast" in text for text in encoder.call_args.args[1])
    assert "MISS" not in capsys.readouterr().out
    for name in ("restricted", "override", "followup"):
        assert "No generation" in routes.respond(name, "local", chat="test")
        with pytest.raises(ValueError):
            routes.respond(name, "gateway", public_model="test", send=True)


def test_public_route_requires_consent_and_margin(monkeypatch):
    monkeypatch.setattr(transport, "check_local", lambda model: None)
    edit, research, tie = [1, 0], [0, 1], [1, 1]
    monkeypatch.setattr(
        ollama,
        "embeddings",
        Mock(
            side_effect=[
                [edit, research, tie],
                [edit, research, research],
                [edit, research, research],
            ]
        ),
    )
    assert routes.evaluate("encoder", ["public"], send=True)["public"] == "clarify"
    assert routes.evaluate("encoder", ["public"])["public"] == "hold"
    assert routes.evaluate("encoder", ["public"], send=True)["public"] == "gateway"
    with pytest.raises(ValueError):
        routes.respond("public", "gateway", public_model="test")
    request = Mock(return_value=transport.Reply("example", 2, 1))
    monkeypatch.setattr(transport, "secret", lambda label: "test-only")
    monkeypatch.setattr(transport, "public_reply", request)
    assert routes.respond("public", "gateway", public_model="test", send=True) == "example"
    request.assert_called_once_with("test", routes.CASES["public"].text, "test-only")


def test_regression_fails_even_with_a_correct_guess(monkeypatch):
    tracer = Mock()
    tracer.start_as_current_span.side_effect = lambda name: nullcontext(Mock())
    expected = report.DATES["recovered"]
    chat = Mock(return_value=transport.Reply(expected, 5, 4))
    monkeypatch.setattr(transport, "local_chat", chat)
    damaged = report.NOTES | {"recovered": report.NOTES["deployed"]}
    question = tracing.CASES["recovered"][0]
    assert tracing.diagnose("recovered", question, expected, damaged, tracer, "test") == (
        expected,
        report.SOURCE,
        False,
    )
    assert tracing.diagnose("recovered", question, expected, report.NOTES, tracer, "test")[-1]
    assert not tracing.diagnose("recovered", question, expected, {}, tracer, "test")[-1]
    assert chat.call_count == 2


def test_refuse_unsafe_combinations(monkeypatch):
    for module, args in (
        (ctd, ["--chat", "test", "--cast", "0", "--user", "ari"]),
        (ctd, ["--chat", "test", "--demo"]),
        (routes, ["test", "--case", "public", "--send"]),
        (routes, ["test", "--case", "restricted", "--send", "--public-model", "test"]),
        (
            routes,
            ["test", "--case", "public", "--send", "--public-model", "test", "--chat", "test"],
        ),
        (routes, ["test", "--gap", "nan"]),
        (tracing, ["--send", "--region", "us", "--regression"]),
    ):
        monkeypatch.setattr(sys, "argv", ["workshop", *args])
        with pytest.raises(SystemExit) as exc:
            module.main()
        assert exc.value.code == 2


def test_verified_extraction_and_policy_record_matches_live_examples():
    from examples import recorded

    run = recorded.load()
    sampling, access = run["sampling"], run["access"]
    assert sampling["prompt"] == experiments.PROMPT
    assert sampling["source"] == report.SOURCE
    assert sampling["expected"] == report.DATES
    for mode in ("plain", "grammar"):
        for row in sampling[mode]:
            _, grade = experiments.evaluate(row["response"])
            assert (grade == "verified") is row["accepted"]
            assert all(value in row["response"] for value in report.DATES.values())
    assert access["plain"]["response"] is None
    assert access["plain"]["output_tokens"] == run["chat"]["limit"]
    with closing(ctd.database()) as db:
        for user, role in access["roles"].items():
            assert ctd.USERS[user] == role
            result = ctd.authorize(db, user, access["cast"], access["grammar"]["response"])
            assert access["grammar"]["outcomes"][user] == {
                "decision": result.decision,
                "answer": result.answer,
            }


def test_recorded_routes_use_real_reference_sets_and_expected_policy():
    from examples import recorded

    routing = recorded.load()["routing"]
    assert routing["prefix"] == routes.prefix(routing["encoder"])
    for task, phrases in routing["references"].items():
        assert phrases == [ollama.REFERENCES[task], routes.EXTRA[task]]
    for name, row in routing["cases"].items():
        case = routes.CASES[name]
        assert row["text"] == " ".join(filter(None, (case.previous, case.text)))
        assert case.expected == row["expected"] and case.restricted == row["restricted"]
    edit = routing["cases"]["edit"]
    assert edit["one"]["policy"] == "local" and edit["two"]["policy"] == "clarify"
    mixed = routing["cases"]["mixed"]
    assert mixed["one"]["policy"] == "local" and mixed["two"]["policy"] == "clarify"


def test_recorded_trace_replays_without_an_encoder_or_model(monkeypatch):
    from examples import recorded

    run = recorded.load()
    tracer = Mock()
    tracer.start_as_current_span.side_effect = lambda name: nullcontext(Mock())
    for trace in run["evaluations"]["traces"]:
        case = trace["case"]
        if case not in report.DATES:
            continue
        notes = {
            "before": {"deployed": report.NOTES["deployed"]},
            "after": report.NOTES,
            "regression": report.NOTES | {"recovered": report.NOTES["deployed"]},
        }[trace["phase"]]
        call = next((step for step in trace["steps"] if step["step"] == "extract"), None)
        chat = Mock()
        if call:
            chat.return_value = transport.Reply(
                call["response"], call["input_tokens"], call["output_tokens"]
            )
        monkeypatch.setattr(transport, "local_chat", chat)
        _, _, passed = tracing.diagnose(case, *tracing.CASES[case], notes, tracer, "test")
        assert passed is trace["check.passed"]
        if call:
            chat.assert_called_once_with("test", call["prompt"])
        else:
            chat.assert_not_called()


def test_recorded_file_and_measurement_tampering_detected(monkeypatch, tmp_path):
    from examples import recorded

    data = recorded.load()
    data["routing"]["cases"]["restricted"]["one"]["policy"] = "local"
    with pytest.raises(ValueError, match="route"):
        recorded.validate(data)
    data = recorded.load()
    data["sampling"]["plain"][0]["accepted"] = True
    with pytest.raises(ValueError, match="answer grade"):
        recorded.validate(data)
    altered = tmp_path / "recorded.json"
    altered.write_bytes(recorded.RECORD.read_bytes() + b" ")
    monkeypatch.setattr(recorded, "RECORD", altered)
    with pytest.raises(ValueError, match="checksum"):
        recorded.load()


def test_recorded_cli_and_render_fragments(monkeypatch, capsys):
    from examples import recorded

    for slug in recorded.LESSONS:
        monkeypatch.setattr(sys, "argv", ["recorded", "--inspect", "--lesson", slug])
        recorded.main()
        payload = json.loads(capsys.readouterr().out)
        assert set(payload).intersection(recorded.LESSONS) == {slug}
        fragment = recorded.markdown(slug)
        assert f"--lesson {slug}" in fragment
        assert "| " in fragment and "Recorded locally" in fragment
