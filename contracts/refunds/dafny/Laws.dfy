lemma DuplicateFirst(r: int, a: int)
  ensures Step(r, a, true) == Duplicate(r)
{}

lemma RejectInvalid(r: int, a: int)
  requires a <= 0
  ensures Step(r, a, false) == Invalid(r)
{}

lemma RejectExcess(r: int, a: int)
  requires 0 < a && r < a
  ensures Step(r, a, false) == Exceeds(r)
{}

lemma RefundExactly(r: int, a: int)
  requires 0 < a <= r
  ensures Step(r, a, false) == Refunded(r - a)
  ensures 0 <= Step(r, a, false).balance < r
{}
