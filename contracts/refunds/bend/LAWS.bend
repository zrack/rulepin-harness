import Base
import ./model.bend as Refund

law duplicate:
  for r: U32
  for a: U32
  for z: Bool
  for o: Bool
  {Refund.decide(r, a, True{}, z, o) == Refund.Duplicate{r} : Refund.Decision}

law invalid:
  for r: U32
  for a: U32
  for o: Bool
  {Refund.decide(r, a, False{}, True{}, o) == Refund.Invalid{r} : Refund.Decision}

law exceeds:
  for r: U32
  for a: U32
  {Refund.decide(r, a, False{}, False{}, True{}) == Refund.Exceeds{r} : Refund.Decision}

law refund:
  for r: U32
  for a: U32
  {Refund.decide(r, a, False{}, False{}, False{}) == Refund.Refunded{U32.sub(r, a)} : Refund.Decision}

law boundary:
  {Refund.step(10, 11, False{}) == Refund.Exceeds{10} : Refund.Decision} &
  {Refund.step(10, 10, False{}) == Refund.Refunded{0} : Refund.Decision}
