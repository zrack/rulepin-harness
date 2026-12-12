namespace Refund

inductive Status where
  | duplicate
  | invalid
  | exceeds
  | refunded

def step (r a : Int) (seen : Bool) : Status × Int :=
  if seen then (.duplicate, r)
  else if a ≤ 0 then (.invalid, r)
  else if a > r then (.exceeds, r)
  else (.refunded, r - a)

end Refund
