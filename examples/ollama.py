"""Route fixed prompts with local embeddings. Sending one public case requires opt-in."""

import argparse
import http.client
import json
import math
from time import perf_counter

if __package__:
    from . import transport
else:
    import transport

TEXTS = ["Polish this paragraph", "Rewrite my sentence", "Find published references"]
CASES = {
    "edit": "Rewrite this sentence for clarity: The team made a measurement of salinity.",
    "research": "Which public oceanographic data archives list salinity observations?",
    "restricted": "Find references for a fictional unpublished salinity measurement.",
    "ambiguous": "Help me improve the evidence in this paragraph.",
}
REFERENCES = {
    "edit": "Rewrite my sentence for clarity.",
    "research": "Which public scientific archives list ocean measurements?",
}
# The intended routes in local evaluation mode, with external permission off.
EXPECTED = {"edit": "local", "research": "hold", "restricted": "hold", "ambiguous": "clarify"}


def embeddings(model, texts=TEXTS):
    payload = {"model": transport.local_name(model), "input": texts, "truncate": False}
    connection = http.client.HTTPConnection(*transport.OLLAMA, timeout=60)
    vectors = transport.post(connection, "/api/embed", payload).get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise transport.ServiceError("Expected one vector per phrase.")
    for vector in vectors:
        # The native /api/embed endpoint returns unit-length vectors. Reject a
        # malformed batch before a numerical error can influence a route.
        if (
            not isinstance(vector, list)
            or len(vector) != len(vectors[0])
            or not vector
            or not all(type(x) in {float, int} and -1 <= x <= 1 for x in vector)
            or not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-3)
        ):
            raise transport.ServiceError("Expected equal-sized, unit-length embeddings.")
    return vectors


def classify(case, vectors, *, send=False):
    decision = transport.lesson("router").decision
    # The permission applies to one fixed public prompt, independent of scores.
    allowed = case == "research" and send is True
    query, edit, research = vectors
    return decision(query, {"edit": edit, "research": research}, gateway_allowed=allowed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", help="Local embedding model")
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--chat", help="Optional local chat model for the edit route")
    parser.add_argument("--public-model", help="OpenAI model with Responses support")
    parser.add_argument("--send", action="store_true", help="Allow one paid public request")
    parser.add_argument("--evaluate", action="store_true", help="Only classify the four cases")
    args = parser.parse_args()
    if (args.send or args.public_model is not None) and not (
        args.send and args.public_model and args.case == "research" and not args.evaluate
    ):
        parser.error(
            "Only --case research with --public-model and --send can leave the device."
        )
    if args.evaluate and (args.case or args.chat):
        parser.error("--evaluate uses local embeddings only. Omit --case and --chat.")
    if not args.case and args.chat:
        parser.error("Choose a --case when using --chat.")
    try:
        transport.check_local(args.model)
        if not args.case and not args.evaluate:
            route, score, margin = classify("edit", embeddings(args.model))
            print(f"{route}: score {score:.4f}, gap {margin:.4f}")
            return

        matches = 0
        for case in CASES if args.evaluate else (args.case,):
            text = CASES[case]
            print(f"Case {case} | {text}")
            start = perf_counter()
            vectors = embeddings(args.model, [text, *REFERENCES.values()])
            route, score, gap = classify(case, vectors, send=args.send)
            reasons = {
                "clarify": "low similarity or too close to call",
                "hold": "research route has no external permission",
                "local": "editing reference wins",
                "gateway": "research reference wins and this prompt is approved",
            }
            print(
                f"{args.model}: {perf_counter() - start:.3f} s | score {score:.4f}, gap {gap:.4f}"
            )
            print("Route:", route, "|", reasons[route])
            print("External prompt:", json.dumps(text if route == "gateway" else None))
            if args.evaluate:
                print("Expected:", EXPECTED[case])
                matches += route == EXPECTED[case]
                continue
            if route in ("hold", "clarify"):
                continue
            if route == "gateway":
                key = transport.secret("OpenAI API key for one paid request")
                start = perf_counter()
                answer = transport.public_reply(args.public_model, text, key)
                selected = args.public_model
            elif args.chat:
                transport.check_local(args.chat)
                start = perf_counter()
                answer = transport.local_chat(args.chat, text)
                selected = args.chat
            else:
                print("No local chat model selected. Use --chat to generate an answer.")
                continue
            print(f"{selected} in {perf_counter() - start:.3f} s:", ascii(answer.text))
        if args.evaluate:
            print(f"Expected routes matched: {matches}/{len(CASES)}")
    except (ValueError, transport.ServiceError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
