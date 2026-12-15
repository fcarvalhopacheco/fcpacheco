"""Join the completed HOT rosters to the public ship list, then check report covers."""

import re
from datetime import date, datetime

from bs4 import BeautifulSoup

from expeditions import CHIEF, roster
from sync_fetch import HOT, Unavailable

OWNER = r"(?:Fernando(?:\s+(?:Carvalho|C\.?))?|F\.?(?:\s*C\.?)?)\s+Pacheco"
NUMBER = r"[1-9]\d{0,3}"
MONTH = r"[A-Za-z]{3,9}"
SHIP_LINE = re.compile(
    rf"^(?:\d{{1,2}}\s+)?(?P<num>\d{{3,4}})(?:/[\w-]+)?\s+[\w-]+\s+"
    rf"(\d{{1,2}})\s+({MONTH})(?:\s+(\d{{2}}(?:\d{{2}})?))?\s*-\s*"
    rf"(\d{{1,2}})\s+({MONTH})\s+(\d{{2}}(?:\d{{2}})?)\s+"
    # The next public column links to this voyage by its numeric ID.
    # Requiring that boundary prevents a partial vessel name from being saved.
    r"(?:R/V|RV)\s+([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){0,3})(?=\s+(?P=num)\b|$)",
    re.I,
)


def lines(html):
    """Read preformatted lists, line breaks and simple table rows without scripts."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for row in soup.select("tr"):
        if not row.find("pre"):
            row.replace_with("\n" + " ".join(row.stripped_strings) + "\n")
    for block in soup.select("pre,p,div"):
        block.insert_before("\n")
        block.insert_after("\n")
    text = soup.get_text().replace("–", "-").replace("—", "-").replace("−", "-")
    return [" ".join(s.split()) for s in text.splitlines() if s.strip()]


def expand(value):
    result = set()
    for field in value.split(","):
        match = re.fullmatch(rf"\s*({NUMBER})(?:\s*-\s*({NUMBER}))?\s*", field)
        if not match:
            raise ValueError("invalid cruise range")
        start = int(match[1])
        end = int(match[2] or match[1])
        if not 0 <= end - start <= 500:
            raise ValueError("invalid cruise bounds")
        result.update(range(start, end + 1))
    return result


def participant(html, chiefs=False):
    """Initials count only on the UH technician or physical oceanography line."""
    context = r"P\.?\s*O\.?|Physical Oceanography" if chiefs else r"Technician\s+U\.?H\.?"
    pattern = rf"^{OWNER}\s+(?:{context})\s+(\d+)\s+([0-9, \-]+)$"
    rows = lines(html)
    found = []
    for i, line in enumerate(rows):
        m = re.fullmatch(pattern, line, re.I)
        if not m:
            continue
        values = m[2]
        for more in rows[i + 1 :]:
            if not re.fullmatch(r"[\d, -]+", more):
                break
            if values.endswith((",", "-")) or more.startswith((",", "-")):
                values += more
            elif len(expand(values)) < int(m[1]):
                values += "," + more
            else:
                break
        numbers = expand(values)
        if len(numbers) != int(m[1]):
            raise ValueError("participant count mismatch")
        if numbers not in found:
            found.append(numbers)
    if len(found) != 1:
        raise ValueError("missing or ambiguous participant row")
    return found[0]


def month(value):
    return datetime.strptime(value[:3].title(), "%b").month


def ships(html):
    trips = {}
    for line in lines(html):
        m = SHIP_LINE.match(line)
        if (
            not m
            or "*" in line
            or re.search(r"cancel|planned|schedul|postpon|tentative", line, re.I)
        ):
            continue
        number, day1, mon1, year1, day2, mon2, year2, vessel = m.groups()
        year = int(year2) if len(year2) == 4 else 2000 + int(year2)
        if year < 2019 or len(year2) == 2 and int(year2) > 79:
            continue
        start_year = year - (month(mon1) > month(mon2))
        if year1 and int(year1) not in (start_year, start_year % 100):
            continue
        start = date(start_year, month(mon1), int(day1))
        end = date(year, month(mon2), int(day2))
        if not 0 <= (end - start).days <= 45:
            raise ValueError("inconsistent ship dates")
        vessel = "Kilo Moana" if vessel.casefold() == "kilo-moana" else vessel
        key = int(number)
        trip = (start, end, vessel)
        if key in trips and trip != trips[key]:
            raise ValueError("conflicting ship rows")
        trips[key] = trip
    if not trips:
        raise ValueError("no published ship rows")
    return trips


def report_url(number):
    return HOT + f"csreports/cs{number}.pdf"


def report_dates(text):
    """Read an explicit cover interval. Never promote schedule days alone."""
    clean = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text, flags=re.I)
    interval = re.search(
        rf"\b({MONTH})\s+(\d{{1,2}})(?:,?\s+(\d{{4}}))?\s*(?:-|–|—|to)\s*"
        rf"(?:({MONTH})\s+)?(\d{{1,2}}),?\s+(\d{{4}})\b",
        clean,
        re.I,
    )
    if interval:
        m1, d1, y1, m2, d2, y2 = interval.groups()
        start = date(int(y1 or y2), month(m1), int(d1))
        end = date(int(y2), month(m2 or m1), int(d2))
        if start <= end:
            return start, end
    return None


def chief_report(number, text):
    cover = " ".join(text.split("\f")[0].split()[:90])
    title = rf"\bHOT[\s-]*{number}\b\s*[:,-]?\s*Chief Scientist(?:'s)? Report\b"
    if not re.search(title, cover, re.I) or re.search(r"\bdraft\b", cover, re.I):
        raise ValueError("unconfirmed chief report")
    identifiers = set(re.findall(r"\bHOT[\s-]*(\d{3,4})\b", cover[:140], re.I))
    if identifiers != {str(number)}:
        raise ValueError("mixed cruise identifiers")
    return report_dates(cover)


def reconcile(state, participants, chiefs, schedule):
    prior = {int(r["cruise"]): r for r in roster(state.registry)}
    supplemental = {int(r["cruise"]) for r in state.registry.get("additions", [])}
    missing = prior.keys() - participants
    missing_chiefs = {n for n, r in prior.items() if r["role"] == CHIEF} - chiefs
    if missing or missing_chiefs or chiefs - participants:
        state.flag(
            "CONFLICT",
            "HOT-rosters",
            "official roster lost a verified entry or the two rosters disagree",
        )
        return
    if len(participants - prior.keys()) > 12:
        state.flag("CONFLICT", "HOT-rosters", "unexpected number of new sailings")
        return
    for n in sorted(participants):
        key = f"HOT-{n}"
        if key in state.policy["exclude"] or key in state.policy["freeze"]:
            continue
        if key in state.policy["review"]:
            state.flag("CANDIDATE", key, "manual review required")
            continue
        if n not in schedule:
            state.flag("CANDIDATE", key, "no completed ship row")
            continue
        start, end, vessel = schedule[n]
        if end >= state.today:
            state.flag("CANDIDATE", key, "completion pending")
            continue
        role = CHIEF if n in chiefs else "Participant"
        facts = {
            "cruise": str(n),
            "start_month": start.isoformat()[:7],
            "vessel": vessel,
            "role": role,
        }
        if n in prior:
            differences = {k for k, v in facts.items() if prior[n].get(k) != v}
            # A newly discovered participant may appear on the chief list a week later.
            # The reviewed historical roster and manual freezes remain immutable.
            if n in supplemental and differences == {"role"} and role == CHIEF:
                prior[n]["role"] = CHIEF
            elif differences:
                state.flag("CONFLICT", key, "role, vessel or month changed")
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z -]{1,58}", vessel):
            state.flag("CANDIDATE", key, "unrecognized vessel")
            continue
        state.registry.setdefault("additions", []).append(dict(facts, status="completed"))


def collect(state):
    program = state.registry["programs"]["HOT"]
    prior = {int(row["cruise"]): row for row in roster(state.registry)}
    expected = {n for n, row in prior.items() if row["role"] == CHIEF}
    parsed = {}
    for field, key, parse in (
        ("archive", "HOT vessels", ships),
        ("participants", "HOT participants", participant),
        ("chiefs", "HOT chiefs", lambda html: participant(html, True)),
    ):
        counts = state.metrics[key]
        try:
            rows = parse(state.client.html(program[field]))
            parsed[field] = rows
            counts["extracted"] = len(rows)
            if field == "archive":
                matches = {
                    n
                    for n, row in prior.items()
                    if n in rows
                    and rows[n][0].isoformat()[:7] == row["start_month"]
                    and rows[n][1] < state.today
                    and rows[n][2] == row["vessel"]
                }
                counts["confirmed"] = len(matches)
                counts["mismatch"] = len(prior.keys() - matches)
            else:
                baseline = expected if field == "chiefs" else prior.keys()
                counts["confirmed"] = len(baseline & rows)
                counts["mismatch"] = len(baseline - rows)
                counts["additional"] = len(rows - baseline)
        except (Unavailable, ValueError) as error:
            state.problem(key.replace(" ", "-"), error, program[field])
            counts["unavailable" if isinstance(error, Unavailable) else "rejected"] += 1
    schedule = parsed.get("archive", {})
    if "participants" in parsed and "chiefs" in parsed:
        if (
            parsed["chiefs"] - parsed["participants"]
            or len(parsed["participants"] - prior.keys()) > 12
        ):
            for source in ("HOT participants", "HOT chiefs"):
                state.metrics[source]["mismatch"] += 1
        if schedule:
            reconcile(state, parsed["participants"], parsed["chiefs"], schedule)
    metrics = state.metrics["HOT cruise reports"]
    entries = list(reversed(roster(state.registry)))
    notes = state.registry["details"]
    for row in state.prioritize(entries, lambda r: report_url(r["cruise"])):
        number = int(row["cruise"])
        key = f"HOT-{number}"
        url = report_url(number)
        existing = notes.get(key, {})
        if (
            existing.get("report", url) != url
            or key in state.policy["exclude"]
            or key in state.policy["review"]
        ):
            continue
        result = state.document(
            url,
            key,
            lambda text, n=number: chief_report(n, text),
            existing.get("sha256"),
            source="HOT cruise reports",
        )
        if not result:
            continue
        dates, sha = result
        info = notes.setdefault(key, {})
        established = "report" in info
        info.update(report=url, sha256=sha)
        # A matching title confirms a document, never a sailing or an author's role.
        metrics["confirmed" if established else "new"] += 1
        if not dates:
            metrics["undated"] += 1
        if dates and number not in schedule and "start" not in info:
            state.flag("CANDIDATE", key, "dated cover needs a ship record", url)
        if dates and number in schedule:
            if (
                dates != schedule[number][:2]
                or dates[0].isoformat()[:7] != row["start_month"]
                or dates[1] >= state.today
            ):
                metrics["conflicts"] += 1
                state.flag(
                    "CONFLICT",
                    key,
                    "report dates disagree with schedule or verified month",
                    url,
                )
            elif "start" in info:
                if (info["start"], info["end"]) != tuple(d.isoformat() for d in dates):
                    metrics["conflicts"] += 1
                    state.flag(
                        "CONFLICT", key, "reported dates differ from reviewed dates", url
                    )
            elif key not in state.policy["month_only"]:
                info.update(start=dates[0].isoformat(), end=dates[1].isoformat())
