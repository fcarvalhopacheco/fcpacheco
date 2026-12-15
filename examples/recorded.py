"""Inspect reviewed CPU trials offline. No weights, model calls or network access.

Run `python examples/recorded.py` for the short comparison. Add `--inspect`
to see the retained fields, optionally with `--lesson routing` or another lesson.
"""

import argparse
import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

RECORD = Path(__file__).with_name("recorded.json")
# Integrity check for this particular manually reviewed file. A checksum cannot
# establish that an experiment ran or authorize publishing a replacement.
REVIEWED_SHA256 = "fa79581520a85738c520619fb7a4b284b8c94dfda63350e2c176ec3c31890f52"
LESSONS = ("sampling", "access", "routing", "evaluations")


def require(ok, field):
    if not ok:
        raise ValueError(f"Inconsistent recorded {field}.")


def check_trial(row, run):
    stamp = datetime.fromisoformat(row["started_utc"])
    require(stamp.tzinfo == UTC and stamp.date().isoformat() == run["date_utc"], "date")
    require(math.isfinite(row["seconds"]) and row["seconds"] > 0, "time")
    for name in ("input_tokens", "output_tokens"):
        require(type(row[name]) is int and row[name] > 0, "token count")
    require(row["output_tokens"] <= run["chat"]["limit"], "output limit")
    require(
        (row["temperature"] == 0 and row["seed"] is None)
        or (row["temperature"] > 0 and type(row["seed"]) is int),
        "sampling rule",
    )


def validate(run):
    """Recalculate grades and routing from stored answers and cosine scores."""
    sampling = run["sampling"]
    access = run["access"]
    for mode in ("plain", "grammar"):
        for row in sampling[mode]:
            check_trial(row, run)
            try:
                parsed = json.loads(row["response"])
            except json.JSONDecodeError:
                parsed = None
            require(row["accepted"] is (parsed == sampling["expected"]), "answer grade")
        check_trial(access[mode], run)
    require(
        [(x["temperature"], x["seed"]) for x in sampling["plain"]]
        == [(x["temperature"], x["seed"]) for x in sampling["grammar"]],
        "trial pairing",
    )
    require(
        access["plain"]["response"] is None
        and all(x["decision"] == "No query" for x in access["plain"]["outcomes"].values()),
        "omission",
    )
    require(
        json.loads(access["grammar"]["response"])
        == {"operation": "read_cast", "cast_id": access["cast"]},
        "lookup",
    )
    routing = run["routing"]
    require(routing["gateway_allowed"] is False, "permissions")
    for case in routing["cases"].values():
        for group in ("one", "two"):
            row = case[group]
            edit, research = row["scores"]["edit"], row["scores"]["research"]
            require(-1 <= edit <= 1 and -1 <= research <= 1, "cosine")
            target = "local" if edit > research else "hold"
            if (
                max(edit, research) < routing["minimum"]
                or abs(edit - research) < routing["gap"]
            ):
                target = "clarify"
            require(row["predicted"] == target, "classification")
            require(row["policy"] == ("hold" if case["restricted"] else target), "route")

    evaluation = run["evaluations"]
    pending = {
        (phase, case)
        for phase in ("before", "after", "regression")
        for case in evaluation["questions"]
    }
    for trace in evaluation["traces"]:
        key = trace["phase"], trace["case"]
        require(key in pending, "trace key")
        pending.remove(key)
        steps = trace["steps"]
        names = [step["step"] for step in steps]
        tool = steps[0]["tool"]
        has_hit = steps[1].get("search.hits") == 1
        require(
            names == ["select", tool, *(["extract"] if has_hit else []), "validate"],
            "trace steps",
        )
        check = steps[-1]
        if has_hit:
            check_trial(steps[2], run)
            exact = steps[2]["response"] == sampling["expected"][trace["case"]]
            require(check["exact"] is exact, "trace answer")
        passed = check["exact"] and check["citation.correct"] and check["evidence.correct"]
        require(trace["check.passed"] is passed, "trace outcome")
    require(not pending, "trace coverage")


def load():
    raw = RECORD.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == REVIEWED_SHA256, "file checksum")
    run = json.loads(raw)
    validate(run)
    return run


def agreement(rows):
    return f"{sum(rows)}/{len(rows)}"


def comparison(slug, data):
    """Return one compact table and its interpretation for Quarto or the terminal."""
    if slug == "sampling":
        lines = ["| Output rule | Accepted | Mean time |", "|:--|--:|--:|"]
        for key, label in (("plain", "Prompt alone"), ("grammar", "JSON grammar")):
            rows = data[key]
            score = agreement([r["accepted"] for r in rows])
            lines.append(f"| {label} | {score} | {mean(r['seconds'] for r in rows):.2f} s |")
        lines.extend(
            [
                "",
                ": WHOTS-19 extractions with exactly the requested fields and both correct dates.",
                "",
                "All unconstrained replies contained both dates. Prose or code fences made each "
                "reply fail a strict JSON reader. The grammar fixed the keys and date shape. "
                "The values still needed checking against the "
                f"[report abstract]({data['source']}).",
                "",
                "Each condition used temperatures 0, 1 and 1.4 twice. Times include process "
                "startup and model loading. This small comparison cannot establish a speed advantage.",
            ]
        )
        return "\n".join(lines)
    if slug == "access":
        plain, constrained = data["plain"], data["grammar"]
        lines = ["| Fictional role | Prompt | Grammar |", "|:--|:--|:--|"]
        for user, role in data["roles"].items():
            decisions = [group["outcomes"][user]["decision"] for group in (plain, constrained)]
            lines.append(f"| {user} ({role}) | {decisions[0]} | {decisions[1]} |")
        lines.extend(
            [
                "",
                ": Reusing each proposal for two identities in the same synthetic SQLite exercise.",
                "",
                f"The first reply reached the {plain['output_tokens']}-token limit. The app rejected "
                "it before querying. Its text is omitted. With a grammar the model proposed "
                f"`read_cast({data['cast']})`. Only the assistant could read the provisional value. "
                "The application made that decision. Selecting a user here simulates sign-in.",
            ]
        )
        return "\n".join(lines)
    if slug == "routing":
        cases = data["cases"]
        lines = ["| Per intent | Matched | Mixed |", "|--:|--:|:--|"]
        for number, key in enumerate(("one", "two"), 1):
            score = agreement(
                [case[key]["policy"] == case["expected"] for case in cases.values()]
            )
            lines.append(f"| {number} | {score} | {cases['mixed'][key]['policy']} |")
        lines.extend(
            [
                "",
                ": Examples per intent, matches across ten questions and the decision for a mixed request. External calls were disabled.",
                "",
                "Adding examples helped the mixed request but pushed a clear edit into clarification. "
                "The edit’s cosine score gap fell from "
                + " to ".join(
                    f"{abs(scores['edit'] - scores['research']):.3f}"
                    for scores in (cases["edit"][k]["scores"] for k in ("one", "two"))
                )
                + f". The required gap stayed at {data['gap']:.2f}. The reported totals include "
                "the separate restriction rule, so they measure the whole decision.",
            ]
        )
        return "\n".join(lines)
    if slug == "evaluations":
        lines = ["| Index | Hits | Checks passed |", "|:--|--:|--:|"]
        for key, label in (
            ("before", "Missing note"),
            ("after", "Repaired"),
            ("regression", "Wrong note"),
        ):
            traces = [t for t in data["traces"] if t["phase"] == key]
            recovery = next(t for t in traces if t["case"] == "recovered")
            score = agreement([t["check.passed"] for t in traces])
            lines.append(f"| {label} | {recovery['steps'][1]['search.hits']} | {score} |")
        lines.extend(
            [
                "",
                ": Local OpenTelemetry traces for four questions per phase.",
                "",
                "In the last phase the search found a deployment note for a recovery question. "
                "The model correctly pointed out that the note lacked the answer. The task still "
                "failed because the system should have retrieved the recovery date. Compare that "
                "with the model-free example, which extracts the wrong date from the same note.",
            ]
        )
        return "\n".join(lines)
    raise ValueError("Unknown lesson.")


def markdown(slug):
    """Produce a self-contained, heading-free block for a lesson."""
    run = load()
    model = "Nomic Embed Text v1.5" if slug == "routing" else "Llama 3.2"
    table, caption = comparison(slug, run[slug]).split("\n\n: ", 1)
    title, note = caption.split("\n\n", 1)
    return (
        f"**Recorded locally on {run['date_utc']} UTC · {model}.** "
        "These results came from direct CPU inference with libllama on an Intel Mac. "
        "The browser displays the saved results. The ZIP’s live examples use a different "
        "interface through Ollama.\n\n"
        + f"{table}\n\n: {title} {{#tbl-recorded-{slug}}}\n\n{note}"
        + "\n\nInspect the prompts, model digests and individual results in the lesson ZIP "
        f"with `python examples/recorded.py --inspect --lesson {slug}`. No model needed.\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lesson", choices=LESSONS)
    parser.add_argument(
        "--inspect", action="store_true", help="Show individual recorded fields"
    )
    args = parser.parse_args()
    try:
        run = load()
        targets = (args.lesson,) if args.lesson else LESSONS
        if args.inspect:
            subset = {k: v for k, v in run.items() if k not in LESSONS or k in targets}
            print(json.dumps(subset, indent=2, ensure_ascii=False))
        else:
            print("Recorded CPU results from", run["date_utc"], "UTC. No model is running.")
            for slug in targets:
                print("\n" + slug.title())
                print(comparison(slug, run[slug]))
            print(
                "\nAdd --inspect to see the saved prompts, model digests and individual results."
            )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
