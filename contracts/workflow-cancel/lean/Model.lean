namespace Workflow

inductive State where
  | queued
  | running
  | cancelled
  | completed

def cancel : State → State
  | .queued => .cancelled
  | .running => .cancelled
  | .cancelled => .cancelled
  | .completed => .completed

end Workflow
