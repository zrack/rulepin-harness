import Base
import ./model.bend as Workflow

# CANCEL-01: unfinished jobs become cancelled.
law cancel_01:
  {Workflow.cancel(Workflow.Queued{}) == Workflow.Cancelled{} : Workflow.State} &
  {Workflow.cancel(Workflow.Running{}) == Workflow.Cancelled{} : Workflow.State}

# CANCEL-02: cancellation preserves a cancelled job.
law cancel_02:
  {Workflow.cancel(Workflow.Cancelled{}) == Workflow.Cancelled{} : Workflow.State}

# CANCEL-03: cancellation preserves a completed job.
law cancel_03:
  {Workflow.cancel(Workflow.Completed{}) == Workflow.Completed{} : Workflow.State}

# CANCEL-04: cancellation is idempotent over the entire state type.
law cancel_04:
  for +state: Workflow.State
  {Workflow.cancel(Workflow.cancel(state)) == Workflow.cancel(state) : Workflow.State}
