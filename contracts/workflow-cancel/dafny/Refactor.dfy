datatype JobState = Queued | Running | Cancelled | Completed

function Cancel(state: JobState): JobState {
  if state == Queued || state == Running then Cancelled else state
}
