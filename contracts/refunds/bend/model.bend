import Base

type Decision is Data:
  Duplicate{balance: U32}
  Invalid{balance: U32}
  Exceeds{balance: U32}
  Refunded{balance: U32}

def decide(left: U32, amount: U32, seen: Bool, zero: Bool, over: Bool) -> Decision:
  match seen:
    case True{}:
      Duplicate{left}
    case False{}:
      match zero:
        case True{}:
          Invalid{left}
        case False{}:
          match over:
            case True{}:
              Exceeds{left}
            case False{}:
              Refunded{U32.sub(left, amount)}

def step(+left: U32, +amount: U32, seen: Bool) -> Decision:
  decide(left, amount, seen, U32.is_zero(amount), U32.is_gt(amount, left))
