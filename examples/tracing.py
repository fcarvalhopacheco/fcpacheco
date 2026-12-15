"""Trace a failed public-report lookup, repair it, then run the same checks again."""

import argparse
import http.client
import re

if __package__:
    from . import report, transport
else:
    import report
    import transport

# The same expectations apply in both phases. "No evidence" means the small
# teaching index lacks the answer, not that the full scientific report does.
CASES = {
    "deployed": ("When was WHOTS-19 deployed?", report.DATES["deployed"]),
    "recovered": ("When was WHOTS-19 recovered?", report.DATES["recovered"]),
    "serviced": ("When was WHOTS-19 serviced?", "No evidence"),
}
SERVICE = "whots-reading-exercise"


def search(question, notes):
    terms = set(re.findall("[a-z-]+", question.casefold()))
    return [sentence for key, sentence in notes.items() if key in terms]


def answer(question, notes, tracer, model=None):
    with tracer.start_as_current_span("search") as tool:
        hits = search(question, notes)
        tool.set_attribute("search.hits", len(hits))
    if len(hits) != 1:
        return "No evidence", None
    if model:
        prompt = (
            f"Note: {hits[0]}\nQuestion: {question}\n"
            "Reply with only the ISO date YYYY-MM-DD from the note."
        )
        with tracer.start_as_current_span("extract") as span:
            result = transport.local_chat(model, prompt)
            text = result.text
            for name, count in (
                ("input", result.input_tokens),
                ("output", result.output_tokens),
            ):
                if count is not None:
                    span.set_attribute(name + ".tokens", count)
    else:
        text = re.search(r"\d{4}-\d{2}-\d{2}", hits[0])[0]
    return text, report.SOURCE


def diagnose(case, question, expected, notes, tracer, model=None):
    """Compare format, answer, citation and retrieved evidence independently."""
    with tracer.start_as_current_span("select") as selection:
        tool = "catalog" if "cite" in question.casefold().split() else "search"
        selection.set_attribute("tool", tool)
    if tool == "catalog":
        with tracer.start_as_current_span("catalog"):
            value = source = report.SOURCE
            evidence_ok = case == "citation"
    else:
        value, source = answer(question, notes, tracer, model)
        # Re-check the selected teaching note against the original reference,
        # even if the model happened to guess the right date from memory.
        evidence_ok = notes.get(case) == report.NOTES.get(case)
    with tracer.start_as_current_span("validate") as check:
        exact = value == expected
        citation_ok = source == (report.SOURCE if expected != "No evidence" else None)
        if case in report.DATES:
            check.set_attribute("date.shaped", bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)))
        check.set_attribute("exact", exact)
        check.set_attribute("citation.correct", citation_ok)
        check.set_attribute("evidence.correct", evidence_ok)
        return value, source, exact and citation_ok and evidence_ok


def observe(model=None, *, regression=False):
    # Import only on this pathway, keeping the browser notebook independent.
    from opentelemetry.context import Context
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.sdk.trace.sampling import ALWAYS_ON

    # Construct the resource explicitly. Environment detection could add host
    # or process details irrelevant to this exercise.
    provider = TracerProvider(resource=Resource({"service.name": SERVICE}), sampler=ALWAYS_ON)
    sink = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(sink))
    tracer = provider.get_tracer("portfolio.lesson")
    missing = {"deployed": report.NOTES["deployed"]}
    phases = {"before": missing, "after": report.NOTES}
    cases = CASES.copy()
    if regression:
        # Deliberately index the deployment note under recovery. The true
        # source and all expected answers remain unchanged.
        phases["regression"] = {**report.NOTES, "recovered": report.NOTES["deployed"]}
        cases["citation"] = ("Which source should I cite for WHOTS-19?", report.SOURCE)
    outcomes = {}
    try:
        for phase, index in phases.items():
            failures = []
            for case, (question, expected) in cases.items():
                with tracer.start_as_current_span("answer", context=Context()) as root:
                    root.set_attribute("phase", phase)
                    root.set_attribute("case", case)
                    if regression:
                        value, source, ok = diagnose(
                            case, question, expected, index, tracer, model
                        )
                    else:
                        value, source = answer(question, index, tracer, model)
                        source_ok = source == (
                            report.SOURCE if expected != "No evidence" else None
                        )
                        ok = value == expected and source_ok
                    root.set_attribute("check.passed", ok)
                    if not ok:
                        failures.append(case)
                    print(phase, question, ascii(value), source, "PASS" if ok else "FAIL")
            outcomes[phase] = failures
            print(f"{phase}: {len(cases) - len(failures)}/{len(cases)} checks passed")
        return outcomes, sink.get_finished_spans()
    finally:
        provider.shutdown()


def check_export(spans):
    """Only the six fixed, model-free trace pairs belong in the hosted exercise."""
    roots = {span.context.trace_id: span for span in spans if span.name == "answer"}
    children = {span.context.trace_id: span for span in spans if span.name == "search"}
    pending = {(phase, case) for phase in ("before", "after") for case in CASES}
    if (
        len(spans) != 2 * len(pending)
        or len(roots) != len(pending)
        or roots.keys() != children.keys()
    ):
        raise transport.ServiceError("Expected six paired traces. No data sent.")
    for span in spans:
        if (
            dict(span.resource.attributes) != {"service.name": SERVICE}
            or span.events
            or span.links
            or span.status.description
            or span.instrumentation_scope.name != "portfolio.lesson"
            or getattr(span.instrumentation_scope, "attributes", None)
            or getattr(span.instrumentation_scope, "version", None)
            or getattr(span.instrumentation_scope, "schema_url", None)
        ):
            raise transport.ServiceError("Unexpected trace metadata. No data sent.")
    for trace, root in roots.items():
        child = children[trace]
        fields = root.attributes
        if (
            root.parent is not None
            or child.parent != root.context
            or set(fields) != {"phase", "case", "check.passed"}
            or (fields["phase"], fields["case"]) not in pending
            or type(fields["check.passed"]) is not bool
            or type(child.attributes.get("search.hits")) is not int
            or dict(child.attributes) not in ({"search.hits": 0}, {"search.hits": 1})
        ):
            raise transport.ServiceError("Unexpected trace fields. No data sent.")
        pending.remove((fields["phase"], fields["case"]))


def publish(spans, region):
    """Single OTLP/HTTP export to a chosen Logfire region. No automatic retries."""
    check_export(spans)
    from google.protobuf.message import DecodeError
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
        ExportTraceServiceResponse,
    )

    host = {"us": "logfire-us.pydantic.dev", "eu": "logfire-eu.pydantic.dev"}[region]
    wire = encode_spans(spans).SerializeToString()
    print(f"Send {len(spans)} spans to {host}. Cancel with Ctrl+C.")
    token = transport.secret("Logfire project write token")
    raw = transport.exchange(
        http.client.HTTPSConnection(host, timeout=30),
        "/v1/traces",
        wire,
        {"Content-Type": "application/x-protobuf", "Authorization": token},
    )
    try:
        result = ExportTraceServiceResponse.FromString(raw)
    except DecodeError:
        raise transport.ServiceError("Unexpected OTLP reply. Check Live View.") from None
    if result.partial_success.rejected_spans or result.partial_success.error_message:
        raise transport.ServiceError("Logfire reported a partial export. Check Live View.")
    print("OTLP accepted. Confirm in Logfire Live View for", SERVICE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat", help="Use a local model for date extraction")
    parser.add_argument("--send", action="store_true", help="Authorize one Logfire batch")
    parser.add_argument("--region", choices=("us", "eu"))
    parser.add_argument(
        "--regression", action="store_true", help="Trace a misindexed note locally"
    )
    args = parser.parse_args()
    if args.send != bool(args.region) or (
        args.send and (args.chat is not None or args.regression)
    ):
        parser.error("Use --send and --region together, without --chat or --regression.")
    try:
        if args.chat:
            transport.check_local(args.chat)
        outcomes, spans = observe(args.chat, regression=args.regression)
        for span in sorted(spans, key=lambda s: s.start_time):
            context = span.context
            parent = f"{span.parent.span_id:016x}" if span.parent else "root"
            elapsed = (span.end_time - span.start_time) / 1e6
            if args.regression:
                prefix = "    " if span.parent else f"{context.trace_id:032x} "
            else:
                prefix = f"{context.trace_id:032x} {context.span_id:016x} parent={parent} "
            print(f"{prefix}{span.name} {elapsed:.3f} ms {dict(span.attributes)}")
        print("Failed cases:", outcomes)
        expected = {"before": ["recovered"], "after": []}
        if args.regression:
            expected["regression"] = ["recovered"]
        if outcomes != expected:
            parser.error("Unexpected results. Inspect the trace and compare the source dates.")
        if args.send:
            publish(spans, args.region)
    except ImportError:
        parser.error("Missing tracing dependency. Check the local and optional export setup.")
    except (ValueError, transport.ServiceError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
