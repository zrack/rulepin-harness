import Model

namespace Circulation

theorem loan_01 : step .reserve .available = .held ∧ step .reserve .held = .held ∧ step .reserve .checkedOut = .checkedOut := ⟨rfl, rfl, rfl⟩

theorem loan_02 : step .checkout .available = .available ∧ step .checkout .held = .checkedOut ∧ step .checkout .checkedOut = .checkedOut := ⟨rfl, rfl, rfl⟩

theorem loan_03 : step .returnItem .available = .available ∧ step .returnItem .held = .held ∧ step .returnItem .checkedOut = .available := ⟨rfl, rfl, rfl⟩

end Circulation
