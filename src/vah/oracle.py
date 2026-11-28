"""Independent conventional reference for the four-state workflow.cancel contract."""


class PythonOracle:
    def __init__(self, initial_state: dict):
        if not isinstance(initial_state, dict) or set(initial_state) != {"state"}:
            raise ValueError("oracle requires a single declared initial state")
        state = initial_state["state"]
        if state not in ("QUEUED", "RUNNING", "CANCELLED", "COMPLETED"):
            raise ValueError("oracle received an unknown initial state")
        self._state = state

    def step(self, operation: str, payload: dict) -> dict[str, str]:
        if operation != "cancel" or payload != {}:
            raise ValueError("oracle supports only cancel with an empty input object")
        if self._state in ("QUEUED", "RUNNING"):
            self._state = "CANCELLED"
        return {"state": self._state}
