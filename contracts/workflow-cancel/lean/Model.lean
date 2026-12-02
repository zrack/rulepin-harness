namespace Workflow

inductive State where
  | queued
  | running
  | canceled
  | completed

def cancel : State → State
  | .queued => .canceled
  | .running => .canceled
  | .canceled => .canceled
  | .completed => .completed

end Workflow
