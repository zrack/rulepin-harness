datatype JobState = Queued | Running | Cancelled | Completed

function Cancel(state: JobState): JobState {
  match state
  case Queued => Cancelled
  case Running => Cancelled
  case Cancelled => Cancelled
  case Completed => Completed
}
