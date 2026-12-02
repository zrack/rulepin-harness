import Base

type State is Data:
  Queued{}
  Running{}
  Canceled{}
  Completed{}

def cancel(state: State) -> State:
  match state:
    case Queued{}:
      Canceled{}
    case Running{}:
      Canceled{}
    case Canceled{}:
      Canceled{}
    case Completed{}:
      Completed{}
