"""Compare fixed tasks with local Ollama or authorize one billable OpenAI request."""

import argparse
import http.client
import json
import re
from itertools import combinations
from statistics import mean
from time import perf_counter

if __package__:
    from . import report, transport
else:
    import report
    import transport

PROMPT = (
    "Reply with one JSON object containing box (string), shelf (integer), and "
    "source (string). Record: box R7 is in shelf 4, source note-3."
)
PROMPTS = {
    "extract": PROMPT,
    "brainstorm": (
        "Propose a 14-day test to reduce paper use in a fictional library. "
        "Spend at most 50 US dollars. Reply in JSON with idea (one sentence), "
        "budget_usd (integer) and days (integer)."
    ),
    "report": (
        "Extract the deployment and recovery dates of mooring WHOTS-19. "
        "Return JSON fields deployed and recovered as YYYY-MM-DD. "
        + " ".join(report.NOTES.values())
    ),
}
FIELDS = {
    "extract": {"box": "string", "shelf": "integer", "source": "string"},
    "brainstorm": {"idea": "string", "budget_usd": "integer", "days": "integer"},
    "report": {"deployed": "string", "recovered": "string"},
}


def request(model, temperature, key):
    """Original Chat Completions comparison for compatible models only."""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "temperature": temperature,
        "max_completion_tokens": 200,
        "response_format": {"type": "json_object"},
        "store": False,
    }
    transport.check_secret(key)
    connection = http.client.HTTPSConnection("api.openai.com", timeout=45)
    return transport.post(connection, "/v1/chat/completions", payload, key)


def schema(task):
    return {
        "type": "object",
        "properties": {name: {"type": kind} for name, kind in FIELDS[task].items()},
        "required": list(FIELDS[task]),
        "additionalProperties": False,
    }


def check(task, text):
    if task == "extract":
        # Reuse the exact verification code from the notebook.
        return transport.lesson("grading").grade_response(text)
    try:
        result = json.loads(text)
    except (ValueError, RecursionError):
        return "invalid JSON"
    if not isinstance(result, dict) or set(result) != set(FIELDS[task]):
        return "wrong fields"
    if task == "report":
        return "verified" if result == report.DATES else "check both dates in the abstract"
    budget, days = result["budget_usd"], result["days"]
    if (
        type(budget) is int
        and 0 <= budget <= 50
        and type(days) is int
        and days == 14
        and isinstance(result["idea"], str)
        and result["idea"].strip()
    ):
        return "constraints met, review feasibility"
    return "check idea, budget or duration"


def distance(a, b):
    """Jaccard distance compares word sets, ignoring word order and frequency."""
    left, right = (set(re.findall(r"\w+", t.casefold())) for t in (a, b))
    return 1 - len(left & right) / len(left | right) if left or right else 0.0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--local", action="store_true", help="Use local Ollama")
    target.add_argument("--send", action="store_true", help="Authorize one paid API request")
    parser.add_argument("--task", choices=PROMPTS, default="extract")
    parser.add_argument("--trials", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--temperature", type=float, help="Local only, from 0 through 2")
    parser.add_argument("--top-p", type=float, help="Local only, above 0 and at most 1")
    parser.add_argument("--top-k", type=int, help="Local only, positive integer")
    parser.add_argument("--effort", choices=("none", "low", "medium"), help="Hosted only")
    args = parser.parse_args()
    options = {
        key: value
        for key, value in vars(args).items()
        if key in {"temperature", "top_k", "top_p"} and value is not None
    }
    if not args.model.strip():
        parser.error("Choose a model.")
    if args.send and (args.trials != 1 or options):
        parser.error("Hosted mode permits one request. Use --effort or omit settings.")
    if args.local and args.effort is not None:
        parser.error("--effort is for the hosted model only.")
    if not (
        0 <= options.get("temperature", 0) <= 2
        and 0 < options.get("top_p", 1) <= 1
        and 1 <= options.get("top_k", 40) <= 1000
    ):
        parser.error("Use temperature 0–2, 0 < top-p ≤ 1, and top-k 1–1000.")
    prompt = PROMPTS[args.task]
    if args.task == "report":
        print("Check the abstract at", report.SOURCE)
    print("Model:", args.model, "Prompt:", prompt)
    answers = []
    try:
        if args.local:
            transport.check_local(args.model)
        else:
            key = transport.secret("OpenAI API key for one paid request")
        for number in range(1, args.trials + 1):
            start = perf_counter()
            if args.local:
                result = transport.local_chat(
                    args.model, prompt, schema=schema(args.task), **options
                )
            else:
                result = transport.public_reply(
                    args.model,
                    prompt,
                    key,
                    schema=schema(args.task),
                    effort=args.effort or "none",
                )
            elapsed = perf_counter() - start
            print(f"Trial {number} in {elapsed:.3f} s:", ascii(result.text))
            print("Input and output tokens:", result.input_tokens, result.output_tokens)
            print("Grade:", check(args.task, result.text))
            answers.append(result.text)
    except (ValueError, transport.ServiceError) as exc:
        parser.error(str(exc))
    if len(answers) > 1:
        pairs = [distance(a, b) for a, b in combinations(answers, 2)]
        print("Distinct strings:", len(set(answers)))
        print("Mean pairwise word-set distance:", round(mean(pairs), 3))


if __name__ == "__main__":
    main()
