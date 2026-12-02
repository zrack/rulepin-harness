import Laws

open Workflow

example : cancel .queued = .canceled ∧ cancel .running = .canceled := cancel_01
example : cancel .canceled = .canceled := cancel_02
example : cancel .completed = .completed := cancel_03
example (s : State) : cancel (cancel s) = cancel s := cancel_04 s

#print axioms Workflow.cancel_01
#print axioms Workflow.cancel_02
#print axioms Workflow.cancel_03
#print axioms Workflow.cancel_04
