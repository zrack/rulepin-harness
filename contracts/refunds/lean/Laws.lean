import Model

namespace Refund

theorem duplicate (r a : Int) : step r a true = (.duplicate, r) := rfl

theorem invalid (r a : Int) (h : a ≤ 0) : step r a false = (.invalid, r) := by
  rw [step, ite_eq_right Bool.false_ne_true, ite_eq_left h]

theorem exceeds (r a : Int) (p : ¬a ≤ 0) (h : a > r) : step r a false = (.exceeds, r) := by
  rw [step, ite_eq_right Bool.false_ne_true, ite_eq_right p, ite_eq_left h]

theorem refunded (r a : Int) (p : ¬a ≤ 0) (h : ¬a > r) : step r a false = (.refunded, r - a) := by
  rw [step, ite_eq_right Bool.false_ne_true, ite_eq_right p, ite_eq_right h]

end Refund
