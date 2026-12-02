datatype JobState = Queued | Running | Canceled | Completed

function Cancel(state: JobState): JobState {
  if state == Queued || state == Running then Canceled else state
}
