import Base
import ./model.bend as Workflow
import ./LAWS.bend as Laws

def Laws.cancel_01():
  ({==}, {==})

def Laws.cancel_02():
  {==}

def Laws.cancel_03():
  {==}

def Laws.cancel_04(state):
  match state:
    case Workflow.Queued{}:
      {==}
    case Workflow.Running{}:
      {==}
    case Workflow.Cancelled{}:
      {==}
    case Workflow.Completed{}:
      {==}
