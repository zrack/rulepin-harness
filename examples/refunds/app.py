import json
import sys
from threading import Lock


def ledger(paid):
    if type(paid) is not int or paid < 0:
        raise ValueError
    remaining = paid
    successful = set()
    lock = Lock()

    def refund(request):
        nonlocal remaining
        if not isinstance(request, dict) or set(request) != {"id", "cents"}:
            raise ValueError
        key, cents = request["id"], request["cents"]
        if type(key) is not int or key <= 0 or type(cents) is not int:
            raise ValueError

        with lock:
            if key in successful:
                status = "DUPLICATE"
            elif cents <= 0:
                status = "INVALID"
            elif cents > remaining:
                status = "EXCEEDS"
            else:
                remaining -= cents
                successful.add(key)
                status = "REFUNDED"
            return {"status": status, "remaining": remaining}

    return refund


def run(data):
    if not isinstance(data, dict) or set(data) != {"paid", "requests"} or not isinstance(data["requests"], list):
        raise ValueError
    refund = ledger(data["paid"])
    return {"steps": [refund(request) for request in data["requests"]]}


if __name__ == "__main__":
    try:
        print(json.dumps(run(json.load(sys.stdin))))
    except ValueError:
        print("Invalid payment or refund request", file=sys.stderr)
        sys.exit(2)
