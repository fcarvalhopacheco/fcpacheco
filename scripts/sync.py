"""Maintain the two canonical record files separately from the offline Quarto build."""

import argparse
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime
from zoneinfo import ZoneInfo

import yaml

import catalog
import expeditions
import sync_hot
import sync_reports
import sync_works
from sync_fetch import Client, Unavailable, first_pages, permitted

COLLECTORS = {
    "hot": sync_hot.collect,
    "reports": sync_reports.collect,
    "works": sync_works.collect,
}
SAFE_FIELDS = ("volume", "issue", "pages", "number", "version", "sha256", "evidence")
LOCAL = catalog.ROOT / ".local/sync"
FILES = ("expeditions.yml", "publications.yml", "overrides.yml", "career.yml")


def atomic(path, data):
    if path.is_symlink():
        raise ValueError("unexpected linked output")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            if path.is_file():
                os.chmod(out.name, path.stat().st_mode & 0o777)
            os.replace(out.name, path)
        finally:
            if os.path.exists(out.name):
                os.unlink(out.name)


def load_json(path):
    if path.is_symlink() or (path.is_file() and path.stat().st_size > 1_000_000):
        raise ValueError("unexpected cache")
    return json.loads(path.read_bytes()) if path.exists() else {}


def store_json(path, body):
    atomic(
        path, (json.dumps(body, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    )


def safe_field(value):
    """Fail closed on control text, links or executable Markdown and TeX syntax."""
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 500
        or not value[0].isalnum()
    ):
        return False
    return not any(unicodedata.category(c).startswith("C") for c in value) and not re.search(
        r"[<>@{}\[\]\\^\x60$*|~]|://|(?:^|\s)(?:www\.|javascript:|data:)|&(?:#\d+|\w+);|_{2}",
        value,
        re.I,
    )


def validate_work(record):
    for key in ("name", "publisher", "verification", *SAFE_FIELDS[:-2]):
        if key in record and not safe_field(record[key]):
            raise ValueError("untrusted field")
    if len(record["authors"]) > 180 or any(not safe_field(x) for x in record["authors"]):
        raise ValueError("invalid author")
    if "doi" in record:
        doi = sync_works.normalize_doi(record["doi"])
        if record["url"] != "https://doi.org/" + doi or record["id"] != sync_works.work_id(doi):
            raise ValueError("inconsistent DOI")
        if (
            record["registry"] not in ("datacite", "crossref")
            or record["type"] not in sync_works.KINDS.values()
        ):
            raise ValueError("unknown registry or output type")
        if any(
            set(parts) - {"given", "family", "suffix"} or not parts.get("family")
            for parts in record["authorParts"]
        ):
            raise ValueError("invalid name parts")
    else:
        if (
            not permitted(record["url"])
            or not record["url"].lower().endswith((".pdf", "/pdf/"))
            or not re.fullmatch("[0-9a-f]{64}", record["sha256"])
        ):
            raise ValueError("missing report evidence")
        program = record["program"]
        if program not in {"HOT", "WHOTS"} or record["type"] not in {
            "Technical report",
            "Processing report",
        }:
            raise ValueError("unsupported report")
        if not record["id"].startswith(program.lower()) or record["projects"] != [
            program.lower()
        ]:
            raise ValueError("wrong report association")
        if (
            not record["url"]
            .casefold()
            .startswith(
                sync_reports.HOT
                if program == "HOT"
                else (
                    sync_reports.WHOTS.casefold(),
                    "https://whots-annual-report.readthedocs.io/",
                )
            )
        ):
            raise ValueError("wrong source program")
    if not re.fullmatch(r"\d{4}(?:-\d\d(?:-\d\d)?)?", record["releaseDate"]):
        raise ValueError("invalid date")
    date.fromisoformat((record["releaseDate"] + "-01-01")[:10])


def encode(value):
    return yaml.safe_dump(value, allow_unicode=True, width=100, sort_keys=False)


class State:
    def __init__(
        self, root=catalog.RECORDS, cache=LOCAL, client=None, today=None, history=False
    ):
        self.root = root
        self.cache = cache
        self.history = history
        self.weekly = False
        self.today = today or datetime.now(ZoneInfo("Pacific/Honolulu")).date()
        self.client = client or Client()
        self.original = {}
        for name in FILES:
            if (root / name).is_symlink():
                raise ValueError("unexpected linked input")
            self.original[name] = (root / name).read_bytes()
        self.registry, self.works, self.policy, career = (
            yaml.safe_load(self.original[name]) for name in FILES
        )
        self.start = deepcopy((self.registry, self.works))
        self.identifier = next(
            p["username"] for p in career["basics"]["profiles"] if p["network"] == "ORCID"
        )
        self.findings = []
        self.metrics = defaultdict(Counter)
        self.failed_scopes = set()
        self.registry_conflicts = {}
        self.require_live = False
        self.ledger = load_json(cache / "ledger.json")
        self.scope = "all"
        self.budget = 0
        self.examined = 0
        self.deferred = 0
        self.parsed = 0
        self.validate()

    def validate(self):
        if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", self.identifier):
            raise ValueError("invalid ORCID")
        if set(self.policy) != {"freeze", "exclude", "review", "month_only"} or any(
            not isinstance(v, list) or any(not isinstance(k, str) for k in v)
            for v in self.policy.values()
        ):
            raise ValueError("invalid overrides")
        if set(self.registry) - {"programs", "details", "additions"}:
            raise ValueError("invalid expedition registry")
        catalog.read_records(self.works, self.registry)
        seen = set()
        for row in self.works:
            if row.get("evidence") and not permitted(row["evidence"]):
                raise ValueError("invalid report URL")
            if row.get("sha256") and not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
                raise ValueError("invalid report digest")
            if row.get("doi"):
                doi = sync_works.normalize_doi(row["doi"])
                if doi in seen:
                    raise ValueError("duplicate DOI")
                seen.add(doi)
        for row in self.registry.get("additions", []):
            if row["start_month"] > self.today.isoformat()[:7]:
                raise ValueError("future sailing")
        for detail in self.registry["details"].values():
            if detail.get("end", "") >= self.today.isoformat():
                raise ValueError("incomplete sailing")

    def flag(self, status, key, reason, url=None):
        if not re.fullmatch("[a-zA-Z0-9-]{1,90}", key) or status not in {
            "CANDIDATE",
            "CONFLICT",
            "UNAVAILABLE",
        }:
            raise ValueError("invalid finding")
        info = {"status": status, "id": key, "reason": reason, "scope": self.scope}
        if url and permitted(url):
            info["source"] = url
        if info not in self.findings:
            self.findings.append(info)

    def problem(self, key, error, url=None):
        if isinstance(error, Unavailable):
            self.flag("UNAVAILABLE", key, str(error), url)
        else:
            reason = str(error)
            # Never copy remote text or a parser traceback into logs or public output.
            if not re.fullmatch(r"[A-Za-z ,/-]{4,85}", reason):
                reason = "check source structure"
            self.flag("CANDIDATE", key, reason, url)

    def prioritize(self, rows, url_for):
        """New URLs first, then the oldest rechecks. Keep stable order within a cohort."""

        def last(row):
            return self.ledger.get(url_for(row), {}).get("checked", "")

        ordered = sorted(rows, key=last)
        # A fresh hosted runner needs no persistent artifact or shared cache.
        # Check the latest items plus a different slice of older URLs each Monday.
        if self.weekly and len(ordered) > self.budget:
            head = 2 if self.scope == "hot" else 6
            older = ordered[head:]
            count = self.budget - head
            offset = (self.today.toordinal() // 7 * count) % len(older)
            ordered = ordered[:head] + older[offset:] + older[:offset]
        return ordered

    def document(self, url, key, parse, expected=None, *, source):
        metrics = self.metrics[source]
        if key in self.policy["freeze"]:
            return None
        entry = self.ledger.get(url, {})
        checked = date.fromisoformat(entry.get("checked", "1900-01-01"))
        if (
            not self.require_live
            and not self.history
            and 0 <= (self.today - checked).days < (21 if entry.get("problem") else 90)
        ):
            if entry.get("problem"):
                self.flag(*entry["problem"], url)
            return None
        if self.budget <= 0:
            self.deferred += 1
            metrics["deferred"] += 1
            return None
        self.budget -= 1
        self.examined += 1
        metrics["checked"] += 1
        meta = {}
        try:
            body, meta = self.client.fetch(
                url, "pdf", entry if not self.require_live and not entry.get("problem") else {}
            )
            if body is None:
                self.ledger[url] = dict(entry, checked=self.today.isoformat())
                return None
            metrics["downloaded"] += 1
            if expected and expected != meta["sha256"]:
                metrics["conflicts"] += 1
                self.flag("CONFLICT", key, "document revised at existing URL", url)
            else:
                item = parse(first_pages(body))
                self.parsed += 1
                metrics["parsed"] += 1
                self.ledger[url] = dict(meta, checked=self.today.isoformat())
                return item, meta["sha256"]
        except (Unavailable, ValueError) as error:
            self.problem(key, error, url)
            metrics["unavailable" if isinstance(error, Unavailable) else "rejected"] += 1
            # Give the reviewer source-specific reasons without quoting remote content.
            field = {
                "HTTP 404": "not_found",
                "empty response": "empty",
                "oversized response": "oversized",
                "invalid response length": "invalid_length",
                "inconsistent response length": "invalid_length",
                "unexpected response type": "wrong_format",
                "expected PDF": "wrong_format",
                "unexpected line after author names": "byline_continuation",
                "uncertain byline boundary": "byline_boundary",
                "unrecognized title page": "unrecognized_title",
            }.get(str(error))
            if field:
                metrics[field] += 1
        issue = next(f for f in reversed(self.findings) if f.get("source") == url)
        self.ledger[url] = dict(
            meta,
            checked=self.today.isoformat(),
            problem=[issue["status"], key, issue["reason"]],
        )
        return None

    def offer(self, record, url):
        key = record["id"]
        doi = record.get("doi", "").casefold()
        old = next(
            (
                w
                for w in self.works
                if w["id"] == key or doi and w.get("doi", "").casefold() == doi
            ),
            None,
        )
        if any(
            (old or record)["id"] in self.policy[k] or doi in self.policy[k]
            for k in ("freeze", "exclude")
        ):
            return
        if (old or record)["id"] in self.policy["review"] or doi in self.policy["review"]:
            self.flag("CANDIDATE", key, "manual review required", url)
            return
        try:
            validate_work(record)
        except (KeyError, TypeError, ValueError) as error:
            self.problem(key, error, url)
            return
        if old:
            conflict = [
                k
                for k in (
                    "authors",
                    "type",
                    "releaseDate",
                    "name",
                    "publisher",
                    "cruise",
                    "doi",
                    *SAFE_FIELDS,
                )
                if k in record
                and k in old
                and str(record[k]).casefold() != str(old[k]).casefold()
            ]
            if conflict:
                if doi and self.scope == "works":
                    self.registry_conflicts[doi] = conflict
                self.flag("CONFLICT", old["id"], "review " + ", ".join(conflict), url)
                return
            for field in SAFE_FIELDS:
                if field not in old and field in record:
                    old[field] = record[field]
            if "sha256" in record and old["url"] != url:
                old.setdefault("evidence", url)
            return "confirmed"
        if any(
            sync_works.comparable(record["name"]) == sync_works.comparable(w["name"])
            or record["url"] == w["url"]
            for w in self.works
        ):
            self.flag("CANDIDATE", key, "possible duplicate", url)
            return
        # The human-maintained list starts each item with its stable identifier.
        # Subsequent enrichment can then insert fields without dumping the whole file.
        self.works.append({"id": key, **record})
        return "new"

    def run(self, scopes):
        for scope in scopes:
            self.scope = scope
            self.budget = (
                {"hot": 60, "reports": 200, "works": 0}[scope]
                if self.history
                else {"hot": 8, "reports": 18, "works": 0}[scope]
            )
            before = deepcopy((self.registry, self.works, self.ledger))
            try:
                COLLECTORS[scope](self)
                self.validate()
                self.validate_delta(*self.start)
                # Retain review decisions across conditional PDF skips.
                for issue in self.findings:
                    if issue["scope"] == scope and issue.get("source") in self.ledger:
                        self.ledger[issue["source"]]["problem"] = [
                            issue[k] for k in ("status", "id", "reason")
                        ]
            except (
                Unavailable,
                ValueError,
                KeyError,
                AttributeError,
                IndexError,
                TypeError,
                OverflowError,
                RecursionError,
            ):
                self.failed_scopes.add(scope)
                self.registry, self.works, self.ledger = before
                self.flag("CONFLICT", scope, "collection rejected by validation")
        self.validate()

    def validate_delta(self, registry, works):
        """Automatic changes can add evidence, never replace reviewed metadata."""
        if self.registry["programs"] != registry["programs"]:
            raise ValueError("program sources changed")
        before = registry.get("additions", [])
        more = self.registry.get("additions", [])[len(before) :]
        if len(more) > 12 or any(
            f"HOT-{row['cruise']}" in self.policy[k]
            for row in more
            for k in ("freeze", "review", "exclude")
        ):
            raise ValueError("unexpected sailing additions")
        for old, updated in zip(
            before, self.registry.get("additions", [])[: len(before)], strict=True
        ):
            if old == updated:
                continue
            key = "HOT-" + old["cruise"]
            if (
                old["role"] != "Participant"
                or updated != dict(old, role=expeditions.CHIEF)
                or any(key in self.policy[k] for k in ("freeze", "review", "exclude"))
            ):
                raise ValueError("prior sailings changed")
        for key, row in registry["details"].items():
            if any(self.registry["details"].get(key, {}).get(k) != v for k, v in row.items()):
                raise ValueError("reviewed cruise detail changed")
        for key, row in self.registry["details"].items():
            if row == registry["details"].get(key):
                continue
            fields = row.keys() - registry["details"].get(key, {}).keys()
            if (
                fields - {"start", "end", "report", "sha256"}
                or not row.get("sha256")
                or any(key in self.policy[k] for k in ("freeze", "review", "exclude"))
                or ("start" in fields and key in self.policy["month_only"])
            ):
                raise ValueError("unexpected report enrichment")
        if len(self.works) < len(works):
            raise ValueError("catalog shrank")
        for i, item in enumerate(self.works):
            if i < len(works):
                old = works[i]
                if old == item:
                    continue
                if any(
                    item.get(k) != v for k, v in old.items()
                ) or item.keys() - old.keys() - set(SAFE_FIELDS):
                    raise ValueError("curated metadata changed")
                for field in item.keys() - old.keys() - {"evidence"}:
                    if not safe_field(str(item[field])):
                        raise ValueError("invalid enrichment")
            else:
                if set(item) - {
                    "id",
                    "doi",
                    "type",
                    "name",
                    "authors",
                    "authorParts",
                    "url",
                    "releaseDate",
                    "publisher",
                    "verification",
                    "registry",
                    "series",
                    "program",
                    "cruise",
                    "projects",
                    "subject",
                    "instrument",
                    *SAFE_FIELDS,
                }:
                    raise ValueError("unknown publication field")
                validate_work(item)
                if item["releaseDate"] > self.today.isoformat()[: len(item["releaseDate"])]:
                    raise ValueError("future publication")
            if any(
                item["id"] in self.policy[k] or item.get("doi", "").casefold() in self.policy[k]
                for k in ("freeze", "review", "exclude")
            ):
                raise ValueError("override violated")

    def changes(self):
        """Add facts without reformatting edited records or replacing reviewed fields."""
        registry, works = self.start
        self.validate_delta(registry, works)
        updates = {}
        if registry != self.registry:
            name = "expeditions.yml"
            original = self.original[name].decode()
            # Keep program definitions, roles, comments and reviewed detail text verbatim.
            prefix, details = original.split("details:\n", 1)
            details = details.split("\nadditions:", 1)[0].rstrip() + "\n"
            for key, row in self.registry["details"].items():
                delta = {
                    k: v for k, v in row.items() if k not in registry["details"].get(key, {})
                }
                if delta:
                    extra = "".join("    " + line + "\n" for line in encode(delta).splitlines())
                    marker = f"  {key}:\n"
                    if key in registry["details"]:
                        details = details.replace(marker, marker + extra)
                    else:
                        details += marker + extra
            if "additions" in self.registry:
                details += encode({"additions": self.registry["additions"]})
            updated = prefix + "details:\n" + details
            if yaml.safe_load(updated) != self.registry:
                raise ValueError("cannot preserve the edited expedition file")
            updates[name] = updated.encode()
        if works != self.works:
            name = "publications.yml"
            original = self.original[name].decode()
            for old, new in zip(works, self.works[: len(works)], strict=True):
                fields = {k: v for k, v in new.items() if k not in old}
                if fields:
                    marker = "- id: " + old["id"] + "\n"
                    if marker not in original:
                        marker = "  id: " + old["id"] + "\n"
                    if original.count(marker) != 1:
                        raise ValueError("cannot locate unique publication identifier")
                    original = original.replace(
                        marker,
                        marker
                        + "".join("  " + line + "\n" for line in encode(fields).splitlines()),
                    )
            if len(self.works) > len(works):
                original = original.rstrip() + "\n" + encode(self.works[len(works) :])
            if yaml.safe_load(original) != self.works:
                raise ValueError("cannot preserve the edited publication file")
            updates[name] = original.encode()
        return updates

    def summary(self):
        initial, prior = self.start

        def counts(registry):
            trips = expeditions.roster(registry)
            return [len(trips), sum(r["role"] == expeditions.CHIEF for r in trips)]

        new = self.works[len(prior) :]
        reports = sum(r["type"].endswith("report") for r in new)
        return {
            "before": counts(initial),
            "after": counts(self.registry),
            "catalog": len(self.works),
            "new_cruise_links": sum(
                "report" in row and "report" not in initial["details"].get(k, {})
                for k, row in self.registry["details"].items()
            ),
            "new_cruise_dates": sum(
                "start" in row and "start" not in initial["details"].get(k, {})
                for k, row in self.registry["details"].items()
            ),
            "new_reports": reports,
            "new_works": len(new) - reports,
            "enriched_outputs": sum(
                x != y for x, y in zip(prior, self.works[: len(prior)], strict=True)
            ),
            "document_checks": self.examined,
            "parsed_covers": self.parsed,
            "deferred": self.deferred,
            "request_attempts": getattr(self.client, "n", None),
            "findings": dict(Counter(f["status"] for f in self.findings)),
        }

    def source_urls(self):
        hot = self.registry["programs"]["HOT"]
        indexes = {
            "HOT vessels": hot["archive"],
            "HOT participants": hot["participants"],
            "HOT chiefs": hot["chiefs"],
            **{label: url for url, label in sync_reports.SOURCES.items()},
            "ORCID works": f"https://pub.orcid.org/v3.0/{self.identifier}/works",
            **sync_works.filters(self.identifier),
        }
        return indexes

    def sources(self):
        """Track decoded responses separately from scientific acceptance."""
        urls = getattr(self.client, "received", set())
        return {key: url in urls for key, url in self.source_urls().items()}

    def evidence(self):
        """Accept only a fresh, attributed extraction, never a fixture or a cached response."""
        result = {}
        for key, url in {**self.source_urls(), "HOT cruise reports": None}.items():
            counts = self.metrics[key]
            scope = (
                "works"
                if key in {"ORCID works", "crossref", "datacite"}
                else "reports"
                if key in sync_reports.SOURCES.values()
                else "hot"
            )
            if url:
                network = {
                    "attempted": url in getattr(self.client, "attempted", set()),
                    "http": getattr(self.client, "http", {}).get(url),
                    "typed": url in getattr(self.client, "typed", set()),
                    "decoded": self.sources()[key],
                }
                received = network["http"] == 200 and network["typed"] and network["decoded"]
            else:
                # Cruise covers have no shared HTML index. Require a real PDF response.
                urls = [
                    sync_hot.report_url(r["cruise"]) for r in expeditions.roster(self.registry)
                ]
                typed = getattr(self.client, "typed", set())
                statuses = getattr(self.client, "http", {})
                network = {
                    "attempted": sum(
                        u in getattr(self.client, "attempted", set()) for u in urls
                    ),
                    "http": sum(u in statuses for u in urls),
                    "typed": sum(u in typed and statuses.get(u) == 200 for u in urls),
                }
                received = bool(network["typed"] and counts["downloaded"])
            matched = counts["confirmed"] + counts["new"]
            if scope in self.failed_scopes:
                status = "rejected"
            elif not received:
                status = "invalid response" if network["http"] == 200 and url else "unavailable"
            elif not matched:
                status = "unverified"
            elif (
                counts["rejected"]
                or counts["mismatch"]
                or counts["deferred"]
                or counts["unavailable"]
            ):
                status = "partial"
            else:
                status = "verified"
            result[key] = {**network, **counts, "status": status}
        return result

    def proposed_ids(self):
        """Allow reviewers to locate a delta without forwarding untrusted source text."""
        initial, prior = self.start
        before = {r["cruise"]: r for r in initial.get("additions", [])}
        changed = {
            "HOT-" + r["cruise"]
            for r in self.registry.get("additions", [])
            if r != before.get(r["cruise"])
        }
        changed.update(
            key
            for key, row in self.registry["details"].items()
            if row != initial["details"].get(key)
        )
        changed.update(
            r["id"] for i, r in enumerate(self.works) if i >= len(prior) or prior[i] != r
        )
        return sorted(changed)

    def save(self, apply):
        updates = self.changes()
        self.validate()
        if apply:
            if any(
                (self.root / name).read_bytes() != content
                for name, content in self.original.items()
            ):
                raise ValueError("source changed during discovery")
            written = []
            try:
                for name, content in updates.items():
                    path = self.root / name
                    if path.read_bytes() != self.original[name]:
                        raise ValueError("source changed during discovery")
                    atomic(path, content)
                    written.append(name)
            except (ValueError, OSError):
                for name in written:
                    if (self.root / name).read_bytes() == updates[name]:
                        atomic(self.root / name, self.original[name])
                raise
            store_json(self.cache / "ledger.json", self.ledger)
        report = {
            "applied": apply,
            "summary": self.summary(),
            "changed": list(updates),
            "proposals": self.proposed_ids(),
            "retrieved": self.sources(),
            "evidence": self.evidence(),
            "findings": self.findings,
        }
        store_json(self.cache / "review.json", report)
        return report


def review_summary(report):
    """Public Actions log. Only bounded labels, IDs and aggregate counts are safe here."""
    sources, result = report["retrieved"], report["summary"]
    found = sum(sources.values())
    lines = [
        "### Scientific records",
        "",
        f"Index and registry responses received · **{found} of {len(sources)}**",
        "",
        "Receipt alone does not verify a person, date, byline or parser result.",
        "",
        *[f"- {key} · " + ("received" if ok else "unconfirmed") for key, ok in sources.items()],
        "",
        "Cruises / chief scientist · "
        + " / ".join(map(str, result["before"]))
        + " → "
        + " / ".join(map(str, result["after"])),
        "",
        f"New works · {result['new_works']}   New reports · {result['new_reports']}   "
        f"Enriched outputs · {result['enriched_outputs']}",
        "",
        f"PDF checks · {result['document_checks']}   Covers parsed · {result['parsed_covers']}   "
        f"Deferred · {result['deferred']}",
        "",
        "Applied in the job workspace."
        if report["applied"]
        else "Read-only proposal. No records saved.",
    ]
    for key, stats in report["evidence"].items():
        lines.append(
            f"- {key} · **{stats['status']}** · "
            + ", ".join(
                f"{name.upper() if name == 'http' else name} {value}"
                for name, value in stats.items()
                if name != "status"
            )
        )
    if not found:
        lines += ["", "**No index retrieval confirmed. An empty proposal is inconclusive.**"]
    for label, keys in [
        ("Changed records", report["proposals"]),
        *(
            (status, sorted({r["id"] for r in report["findings"] if r["status"] == status}))
            for status in ("CONFLICT", "CANDIDATE", "UNAVAILABLE")
        ),
    ]:
        safe = [key for key in keys if re.fullmatch("[a-zA-Z0-9-]{1,90}", key)]
        values = ", ".join(f"`{key}`" for key in safe[:40])
        lines += [
            "",
            f"{label} ({len(keys)}) " + values + (" …" if len(keys) > len(safe[:40]) else ""),
        ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        nargs="?",
        default="all",
        choices=["all", "history", "validate", "status", "weekly", *COLLECTORS],
    )
    parser.add_argument(
        "--check", action="store_true", help="No changes to canonical records or ledger"
    )
    parser.add_argument(
        "--from-head", action="store_true", help="Also compare staged data with the Git base"
    )
    parser.add_argument(
        "--require-live",
        action="store_true",
        help="Require live, parsed, identity-matched evidence for every collector",
    )
    args = parser.parse_args()
    if args.require_live and (not args.check or args.mode not in {"all", "weekly", "history"}):
        parser.error("--require-live needs a read-only all-source check")
    state = State(history=args.mode == "history")
    state.weekly = args.mode == "weekly"
    state.require_live = args.require_live
    if args.from_head:
        originals = [
            yaml.safe_load(
                subprocess.check_output(
                    ["git", "show", "HEAD:records/" + name], cwd=catalog.ROOT
                )
            )
            for name in FILES[:2]
        ]
        state.validate_delta(*originals)
    if args.mode in ("status", "validate"):
        print("Validated current records", json.dumps(state.summary()))
        if args.mode == "status":
            print("Manual review holds", json.dumps(state.policy["review"], ensure_ascii=False))
        if args.mode == "status" and (LOCAL / "review.json").is_file():
            report = load_json(LOCAL / "review.json")
            print(
                "Latest discovery", json.dumps(report["summary"]), "applied", report["applied"]
            )
            for kind in ("CONFLICT", "CANDIDATE"):
                ids = sorted(
                    {item["id"] for item in report["findings"] if item["status"] == kind}
                )
                if ids:
                    print(kind, len(ids), json.dumps(ids[:20]))
            print("Review .local/sync/review.json")
        return
    state.run([args.mode] if args.mode in COLLECTORS else list(COLLECTORS))
    report = state.save(not args.check)
    print("Applied" if report["applied"] else "Proposed", json.dumps(report["summary"]))
    print("Review .local/sync/review.json")
    print("Source responses", json.dumps(report["retrieved"]))
    for key, evidence in report["evidence"].items():
        print("Evidence", key, json.dumps(evidence, sort_keys=True))
    print(
        "Finding counts",
        json.dumps(
            Counter(
                item["reason"]
                for item in report["findings"]
                if item["reason"]
                in {
                    "unrecognized title page",
                    "unreadable PDF",
                    "unexpected response type",
                    "unlabelled author role",
                    "missing or ambiguous participant row",
                    "empty or oversized search page",
                    "network unavailable",
                    "source policy unavailable",
                    "source access policy",
                    "HTTP 403",
                    "HTTP 404",
                    "HTTP 429",
                    "issue date missing or inconsistent",
                    "no published ship rows",
                    "missing or unexpected report index",
                    "author identity requires corroboration",
                    "ambiguous registry byline",
                    "author identifier conflict",
                    "group byline requires review",
                    "unsupported publication type",
                    "unreleased deposit",
                    "ORCID and registry titles disagree",
                    "search and deposit titles disagree",
                    "check date precision or availability",
                    "collection rejected by validation",
                    "unsupported document",
                    "unconfirmed chief report",
                    "expected PDF",
                    "document revised at existing URL",
                    "mixed cruise identifiers",
                    "empty response",
                    "oversized response",
                    "invalid response length",
                    "inconsistent response length",
                    "unexpected response",
                    "deferred after source limit",
                    "unsupported DOI form",
                    "unsupported issue date",
                    "unrecognized vessel",
                    "registry identifier mismatch",
                    "no author byline",
                    "ambiguous personal names",
                    "uncertain byline boundary",
                    "unexpected line after author names",
                }
            )
        ),
    )
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(review_summary(report))
    if args.require_live and not all(
        v["status"] == "verified" for v in report["evidence"].values()
    ):
        raise SystemExit("Incomplete primary source coverage. See the review summary.")


if __name__ == "__main__":
    main()
