import Base

type State is Data:
  Queued{}
  Running{}
  Cancelled{}
  Completed{}

def cancel(state: State) -> State:
  match state:
    case Queued{}:
      Cancelled{}
    case Running{}:
      Cancelled{}
    case Cancelled{}:
      Cancelled{}
    case Completed{}:
      Completed{}
