import Base

type State is Data:
  Available{}
  Held{}
  CheckedOut{}

def reserve(state: State) -> State:
  match state:
    case Available{}:
      Held{}
    case Held{}:
      Held{}
    case CheckedOut{}:
      CheckedOut{}

def checkout(state: State) -> State:
  match state:
    case Available{}:
      Available{}
    case Held{}:
      CheckedOut{}
    case CheckedOut{}:
      CheckedOut{}

def return_loan(state: State) -> State:
  match state:
    case Available{}:
      Available{}
    case Held{}:
      Held{}
    case CheckedOut{}:
      Available{}
