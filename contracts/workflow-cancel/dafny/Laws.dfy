lemma Cancel01()
  ensures Cancel(Queued) == Canceled && Cancel(Running) == Canceled
{}

lemma Cancel02()
  ensures Cancel(Canceled) == Canceled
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
  case Canceled =>
  case Completed =>
}
