"""Ask a local model for a structured lookup. Policy and final wording stay in Python."""

import argparse
from contextlib import closing
from time import perf_counter

if __package__:
    from . import transport
else:
    import transport

TOOL = {
    "type": "object",
    "properties": {
        "operation": {"type": "string", "enum": ["ticket_summary"]},
        "ticket_id": {"type": "integer"},
    },
    "required": ["operation", "ticket_id"],
    "additionalProperties": False,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--user", choices=("rio", "kit", "sam"), required=True)
    parser.add_argument("--ticket", type=int, required=True)
    args = parser.parse_args()
    if not 0 < args.ticket < 2**63:
        parser.error("Use a positive SQLite ticket number.")
    try:
        policy = transport.lesson("policy")
    except transport.ServiceError as exc:
        parser.error(str(exc))

    question = f"What does ticket {args.ticket} say?"
    print("Question:", question)
    with closing(policy.make_database()) as db:
        # The CLI selector stands in for authentication. Never accept an identity
        # from model output. The model sees neither member data nor database rows.
        role, team = db.execute(
            "SELECT role, team FROM member WHERE id = ?", (args.user,)
        ).fetchone()
        print("Signed in as:", args.user, role, team)
        audit = []
        lookup = policy.ticket_tool(db, args.user, audit)
        prompt = (
            "Request the ticket_summary operation for the ticket in the question. "
            "Return JSON containing operation and the integer ticket_id. " + question
        )
        try:
            transport.check_local(args.model)
            start = perf_counter()
            proposal = transport.local_chat(args.model, prompt, schema=TOOL)
            print(f"Proposal in {perf_counter() - start:.3f} s:", ascii(proposal.text))
        except (ValueError, transport.ServiceError) as exc:
            parser.error(str(exc))
        result = policy.run_lookup(proposal.text, args.ticket, lookup)
        if not audit:
            parser.error("Invalid proposal. No lookup was attempted.")
        print("Decision:", audit[-1])
        print("Assistant:", result if result is not None else "Ticket unavailable.")


if __name__ == "__main__":
    main()
