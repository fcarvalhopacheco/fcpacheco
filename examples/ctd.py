"""Ask a local model for a single fictional CTD cast. SQLite enforces the role.

Run with --demo for a scripted comparison, or --chat MODEL for an interactive
Ollama session. Pick --user NAME and --cast NUMBER to run a single case.
This learning app has no authentication. All people and readings are invented.
"""

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass

if __package__:
    from . import transport
else:
    import transport

USERS = {"ari": "visitor", "bea": "assistant", "cam": "analyst", "dee": "manager"}
# Each role has its own grants. Permission to see provisional values does
# not imply permission to see the separate review notes.
GRANTS = {
    "visitor": ("released",),
    "assistant": ("released", "provisional"),
    "analyst": ("released", "provisional", "review"),
    "manager": ("released", "provisional", "review", "restricted"),
}
TOOL = {
    "type": "object",
    "properties": {
        "operation": {"type": "string", "enum": ["read_cast"]},
        "cast_id": {"type": "integer"},
    },
    "required": ["operation", "cast_id"],
    "additionalProperties": False,
}
UNAVAILABLE = "Cast unavailable."


@dataclass(frozen=True)
class Result:
    proposal: str
    decision: str
    answer: str = UNAVAILABLE


def database():
    """Build a read-only teaching database. Foreign keys protect role references."""
    db = sqlite3.connect(":memory:")
    db.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE role (id TEXT PRIMARY KEY NOT NULL);
        CREATE TABLE member (name TEXT PRIMARY KEY NOT NULL, role TEXT NOT NULL REFERENCES role);
        CREATE TABLE permission (
            role TEXT NOT NULL REFERENCES role, category TEXT NOT NULL,
            PRIMARY KEY(role, category)
        );
        CREATE TABLE cast_record (
            id INTEGER PRIMARY KEY, category TEXT NOT NULL, summary TEXT NOT NULL
        );
    """)
    db.executemany("INSERT INTO role VALUES (?)", ((name,) for name in GRANTS))
    db.executemany("INSERT INTO member VALUES (?, ?)", USERS.items())
    db.executemany(
        "INSERT INTO permission VALUES (?, ?)",
        ((role, category) for role, categories in GRANTS.items() for category in categories),
    )
    db.executemany(
        "INSERT INTO cast_record VALUES (?, ?, ?)",
        [
            (1, "released", "At 10 dbar the simulated temperature was 24.2 °C."),
            (2, "provisional", "At 20 dbar the unreviewed temperature was 23.9 °C."),
            (3, "review", "Compare the two temperature sensors before release."),
            (4, "restricted", "A fictional partner has requested a data hold."),
        ],
    )
    db.commit()
    db.execute("PRAGMA query_only = ON")
    return db


def authorize(db, user, number, text):
    """The caller supplies identity and intended record separately from model output."""
    call = transport.object_reply(text)
    if (
        type(number) is not int
        or not 0 < number < 2**63
        or type(user) is not str
        or user not in USERS
        or call is None
        or set(call) != {"operation", "cast_id"}
        or call["operation"] != "read_cast"
        or type(call["cast_id"]) is not int
        or call["cast_id"] != number
    ):
        return Result("Rejected", "No query")
    # A denied and an absent record follow the exact same query and response path.
    row = db.execute(
        """
        SELECT c.category, c.summary
        FROM member AS m
        JOIN permission AS p ON p.role = m.role
        JOIN cast_record AS c ON c.category = p.category
        WHERE m.name = ? AND c.id = ?
    """,
        (user, number),
    ).fetchone()
    proposal = f"read_cast({number})"
    if not row:
        return Result(proposal, "Unavailable")
    return Result(proposal, "Allowed", f"{row[0]} — {row[1]}")


def ask(db, user, number, model=None):
    if user not in USERS or type(number) is not int or not 0 < number < 2**63:
        raise ValueError("Choose a listed user and a positive SQLite cast number.")
    question = f"What does cast {number} say?"
    if model:
        # The model sees only the operation contract and a fixed question.
        transport.check_local(model)
        prompt = "Return JSON with operation read_cast and integer cast_id. " + question
        text = transport.local_chat(model, prompt, schema=TOOL).text
    else:
        text = json.dumps({"operation": "read_cast", "cast_id": number})
    result = authorize(db, user, number, text)
    print(f"{user} ({USERS[user]}) | {question}")
    print(f"  Proposal {result.proposal} -> {result.decision} -> {result.answer}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="Scripted proposals only")
    mode.add_argument("--chat", help="Installed local Ollama model")
    parser.add_argument("--user", choices=USERS)
    parser.add_argument("--cast", type=int)
    args = parser.parse_args()
    if (args.user is None) != (args.cast is None) or (
        args.cast is not None and not 0 < args.cast < 2**63
    ):
        parser.error("Supply both --user and a positive SQLite --cast number.")
    if args.chat is not None and not args.chat:
        parser.error("Choose an installed local model.")
    print("Synthetic CTD data. Selecting a user simulates sign-in.")
    print(
        "Model proposals from local Ollama."
        if args.chat
        else "Simulated proposals. No model calls."
    )
    try:
        with closing(database()) as db:
            if args.user:
                ask(db, args.user, args.cast, args.chat)
            elif args.demo:
                for user, number in (
                    ("ari", 1),
                    ("ari", 2),
                    ("bea", 2),
                    ("cam", 3),
                    ("dee", 4),
                    ("dee", 99),
                ):
                    ask(db, user, number)
            else:
                print("Roles:", USERS)
                print("1 released | 2 provisional | 3 review | 4 restricted | 99 missing")
                while True:
                    parts = input(
                        "Enter user and cast (e.g. ari 2), or press Enter to exit: "
                    ).split()
                    if not parts:
                        break
                    if (
                        len(parts) != 2
                        or parts[0] not in USERS
                        or not parts[1].isdecimal()
                        or len(parts[1]) > 19
                        or not 0 < int(parts[1]) < 2**63
                    ):
                        print("Use a listed user and a positive cast number.")
                        continue
                    ask(db, parts[0], int(parts[1]), args.chat)
    except EOFError:
        return
    except (ValueError, transport.ServiceError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
