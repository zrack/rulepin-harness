import Model

namespace Workflow

theorem cancel_01 : cancel .queued = .canceled ∧ cancel .running = .canceled :=
  ⟨rfl, rfl⟩

theorem cancel_02 : cancel .canceled = .canceled := rfl

theorem cancel_03 : cancel .completed = .completed := rfl

theorem cancel_04 (s : State) : cancel (cancel s) = cancel s := by
  cases s <;> rfl

end Workflow
