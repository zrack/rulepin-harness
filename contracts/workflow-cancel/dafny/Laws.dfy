lemma Cancel01()
  ensures Cancel(Queued) == Cancelled && Cancel(Running) == Cancelled
{}

lemma Cancel02()
  ensures Cancel(Cancelled) == Cancelled
{}

lemma Cancel03()
  ensures Cancel(Completed) == Completed
{}

lemma Cancel04(state: JobState)
  ensures Cancel(Cancel(state)) == Cancel(state)
{
  match state
  case Queued =>
  case Running =>
  case Cancelled =>
  case Completed =>
}
