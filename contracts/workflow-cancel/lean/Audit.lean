import Laws

open Workflow

example : cancel .queued = .cancelled ∧ cancel .running = .cancelled := cancel_01
example : cancel .cancelled = .cancelled := cancel_02
example : cancel .completed = .completed := cancel_03
example (s : State) : cancel (cancel s) = cancel s := cancel_04 s

#print axioms Workflow.cancel_01
#print axioms Workflow.cancel_02
#print axioms Workflow.cancel_03
#print axioms Workflow.cancel_04
