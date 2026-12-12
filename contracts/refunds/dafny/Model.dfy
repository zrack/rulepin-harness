datatype Decision = Duplicate(balance: int) | Invalid(balance: int) | Exceeds(balance: int) | Refunded(balance: int)

function Step(r: int, a: int, seen: bool): Decision {
  if seen then Duplicate(r)
  else if a <= 0 then Invalid(r)
  else if a > r then Exceeds(r)
  else Refunded(r - a)
}
