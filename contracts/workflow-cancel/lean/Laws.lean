import Model

namespace Workflow

theorem cancel_01 : cancel .queued = .cancelled ∧ cancel .running = .cancelled :=
  ⟨rfl, rfl⟩

theorem cancel_02 : cancel .cancelled = .cancelled := rfl

theorem cancel_03 : cancel .completed = .completed := rfl

theorem cancel_04 (s : State) : cancel (cancel s) = cancel s := by
  cases s <;> rfl

end Workflow
