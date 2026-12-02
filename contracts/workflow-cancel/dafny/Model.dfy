datatype JobState = Queued | Running | Canceled | Completed

function Cancel(state: JobState): JobState {
  match state
  case Queued => Canceled
  case Running => Canceled
  case Canceled => Canceled
  case Completed => Completed
}
