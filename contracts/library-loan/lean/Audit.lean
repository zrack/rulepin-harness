import Laws

open Circulation

example : step .reserve .available = .held ∧ step .reserve .held = .held ∧ step .reserve .checkedOut = .checkedOut := loan_01
example : step .checkout .available = .available ∧ step .checkout .held = .checkedOut ∧ step .checkout .checkedOut = .checkedOut := loan_02
example : step .returnItem .available = .available ∧ step .returnItem .held = .held ∧ step .returnItem .checkedOut = .available := loan_03

#print axioms Circulation.loan_01
#print axioms Circulation.loan_02
#print axioms Circulation.loan_03
