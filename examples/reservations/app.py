"""Reserve and release two seats, preserving a snapshot after each action."""

import json
import sys


def run(data):
    if not isinstance(data, dict) or set(data) != {"actions"} or not isinstance(data["actions"], list):
        raise ValueError
    seats = {"A": None, "B": None}
    steps = []
    for action in data["actions"]:
        if not isinstance(action, dict) or set(action) != {"op", "seat", "user"}:
            raise ValueError
        op, seat, user = action["op"], action["seat"], action["user"]
        if op not in ("reserve", "release") or seat not in ("A", "B") or not isinstance(user, str) or not user.strip():
            raise ValueError

        owner = seats[seat]
        if op == "reserve":
            if owner is None:
                seats[seat] = user
                status = "RESERVED"
            else:
                status = "ALREADY_HELD" if owner == user else "TAKEN"
        elif owner is None:
            status = "ALREADY_FREE"
        elif owner != user:
            status = "NOT_OWNER"
        else:
            seats[seat] = None
            status = "RELEASED"
        steps.append({"status": status, "seats": seats.copy()})
    return {"steps": steps}


if __name__ == "__main__":
    try:
        print(json.dumps(run(json.load(sys.stdin))))
    except ValueError:
        print("Invalid reservation action", file=sys.stderr)
        sys.exit(2)
