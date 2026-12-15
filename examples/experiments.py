"""Run one-factor WHOTS-19 extraction trials with Ollama, or inspect a saved batch.

Try `python examples/experiments.py llama3.2:latest --trials 2 --save .local/run.json`.
A saved example is local working material. Check the identity, times and original
source before sharing it. A JSON file cannot prove where the answers came from.
"""

import argparse
import json
import math
import os
import platform
import re
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import UUID, uuid4

if __package__:
    from . import provider, report, transport
else:
    import provider
    import report
    import transport

PROMPT = provider.PROMPTS["report"]
PROMPT_VERSION = "whots19-v1"
LEVELS = {"temperature": (0, 1, 1.4), "top_p": (0.2, 0.7, 1), "top_k": (1, 5, 40)}
DEFAULTS = {"temperature": 1, "top_p": 1, "top_k": 40}


def evaluate(text):
    """Keep just the two dates. A well-formed answer can still be wrong."""
    obj = transport.object_reply(text)
    if obj is None or obj.keys() != report.DATES.keys():
        return None, "withheld"
    try:
        if any(date.fromisoformat(v).isoformat() != v for v in obj.values()):
            return None, "withheld"
    except (ValueError, TypeError):
        return None, "withheld"
    return obj, provider.check("report", text)


def run(model, vary="temperature", trials=2):
    """Collect measured times and reported usage. Null counts mean unreported."""
    if vary not in LEVELS or type(trials) is not int or not 1 <= trials <= 5:
        raise ValueError("Choose a known parameter and one to five repetitions.")
    identity = transport.identity(model)
    rows = []
    for repeat in range(trials):
        # Reverse alternate rounds to expose possible order or warm-up effects.
        levels = LEVELS[vary]
        for value in levels[::-1] if repeat % 2 else levels:
            settings = DEFAULTS | {vary: value}
            stamp = datetime.now(UTC).isoformat()
            start = perf_counter()
            reply = transport.local_chat(
                model, PROMPT, schema=provider.schema("report"), **settings
            )
            elapsed = perf_counter() - start
            response, grade = evaluate(reply.text)
            rows.append(
                {
                    "trial": repeat + 1,
                    "started_utc": stamp,
                    "settings": settings,
                    "seconds": elapsed,
                    "input_tokens": reply.input_tokens,
                    "output_tokens": reply.output_tokens,
                    "response": response,
                    "valid": response is not None,
                    "grade": grade,
                }
            )
    if transport.identity(model) != identity:
        raise transport.ServiceError("Runtime or model changed during the comparison.")
    return {
        "experiment_id": str(uuid4()),
        "provider": "ollama",
        **identity,
        "os": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "prompt_version": PROMPT_VERSION,
        "prompt": PROMPT,
        "source": report.SOURCE,
        "format": provider.schema("report"),
        "limits": transport.CHAT_LIMITS,
        "vary": vary,
        "results": rows,
    }


def compare(batch):
    """Redraw a small terminal chart and recompute grades from retained dates."""
    vary = batch["vary"]
    rows = batch["results"]
    if (
        batch["provider"] != "ollama"
        or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", batch["digest"])
        or UUID(batch["experiment_id"]).version != 4
        or not batch["runtime"]
        or not transport.local_name(batch["model"])
        or batch["prompt_version"] != PROMPT_VERSION
        or batch["prompt"] != PROMPT
        or batch["source"] != report.SOURCE
        or batch["limits"] != transport.CHAT_LIMITS
        or batch["format"] != provider.schema("report")
        or vary not in LEVELS
        or not isinstance(rows, list)
        or not 1 <= len(rows) <= 15
    ):
        raise ValueError("Expected a WHOTS-19 experiment.")
    print("Fixed public summaries:", report.SOURCE)
    print("Model:", ascii(batch["model"]), "Ollama:", ascii(batch["runtime"]))
    print("Trial |", vary, "| seconds | input / output tokens | retained dates | check")
    for row in rows:
        response, grade = evaluate(json.dumps(row["response"]))
        value = row["settings"][vary]
        seconds = row["seconds"]
        counts = row["input_tokens"], row["output_tokens"]
        if (
            datetime.fromisoformat(row["started_utc"]).tzinfo != UTC
            or type(row["trial"]) is not int
            or not 1 <= row["trial"] <= 5
            or type(value) not in (int, float)
            or value not in LEVELS[vary]
            or row["settings"] != DEFAULTS | {vary: value}
            or any(type(v) not in (int, float) for v in row["settings"].values())
            or type(seconds) not in (int, float)
            or not math.isfinite(seconds)
            or seconds < 0
            or any(n is not None and (type(n) is not int or n < 0) for n in counts)
            or row["response"] != response
            or row["grade"] != grade
            or row["valid"] is not (response is not None)
        ):
            raise ValueError("Inconsistent comparison data.")
        print(row["trial"], value, f"{seconds:.3f}", *counts, response, grade, sep=" | ")
    print("Mean request time in seconds. Bars scale to the slowest group.")
    groups = {
        level: [row for row in rows if row["settings"][vary] == level] for level in LEVELS[vary]
    }
    if any(
        sorted(r["trial"] for r in group) != list(range(1, len(rows) // len(groups) + 1))
        for group in groups.values()
    ):
        raise ValueError("Incomplete trial groups.")
    means = {level: mean(r["seconds"] for r in group) for level, group in groups.items()}
    for level, group in groups.items():
        valid = sum(r["valid"] for r in group)
        matched = sum(r["grade"] == "verified" for r in group)
        distinct = len({tuple(sorted(r["response"].items())) for r in group if r["valid"]})
        bar = "#" * round(24 * means[level] / (max(means.values()) or 1))
        print(
            f"{level:>4} {means[level]:7.3f} {bar:<24} {valid}/{len(group)} valid, "
            f"{matched}/{len(group)} agree with source, {distinct} distinct valid date pairs"
        )
    print(
        "Withheld means the response was not exactly two ISO dates. "
        "Times include local HTTP, inference and any model loading."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", nargs="?", help="An installed Ollama chat tag")
    parser.add_argument("--vary", choices=LEVELS)
    parser.add_argument("--trials", choices=range(1, 6), type=int, help="Repetitions per level")
    parser.add_argument("--save", type=Path, help="New JSON file for private review")
    parser.add_argument("--inspect", type=Path, help="Read a previous file, no model calls")
    args = parser.parse_args()
    try:
        if args.inspect:
            if args.model or args.vary or args.trials or args.save:
                parser.error("Use --inspect alone.")
            if not args.inspect.is_file() or args.inspect.stat().st_size > 100_000:
                parser.error("Expected a small local JSON file.")
            print("Reading a local file. Provenance requires independent review.")
            compare(transport.object_reply(args.inspect.read_text(encoding="utf-8")))
            return
        if not args.model:
            parser.error("Select an installed chat model or use --inspect FILE.")
        if args.save and (args.save.exists() or args.save.suffix != ".json"):
            parser.error("Choose a new .json file.")
        print("Local model request:", PROMPT)
        batch = run(args.model, args.vary or "temperature", args.trials or 2)
        compare(batch)
        if args.save:
            args.save.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(args.save, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(batch, output, indent=2, allow_nan=False)
                output.write("\n")
            print("Saved for private review. Check the file before sharing.")
    except (
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
        ValueError,
        OSError,
    ):
        parser.error("Check the model tag, file location and experiment data.")
    except transport.ServiceError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
