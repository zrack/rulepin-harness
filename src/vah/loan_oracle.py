"""Conventional circulation oracle, implemented independently of the golden table and server."""

_NEXT = {("AVAILABLE", "reserve"): "HELD", ("HELD", "checkout"): "CHECKED_OUT",
         ("CHECKED_OUT", "return"): "AVAILABLE"}


def python_batch(cases):
    batch = []
    for case in cases:
        state = case["initial_state"]["state"]
        if state not in ("AVAILABLE", "HELD", "CHECKED_OUT"):
            raise ValueError("unsupported loan oracle state")
        trace = []
        for step in case["steps"]:
            operation = step["operation"]
            if operation not in ("reserve", "checkout", "return") or step["input"] != {}:
                raise ValueError("unsupported loan operation or input")
            state = _NEXT.get((state, operation), state)
            trace.append({"state": state})
        batch.append(trace)
    return batch
