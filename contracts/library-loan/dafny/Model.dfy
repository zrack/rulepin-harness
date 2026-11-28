datatype CopyState = Available | Held | CheckedOut
datatype Action = Reserve | Checkout | ReturnCopy

function Step(state: CopyState, op: Action): CopyState {
  match state
  case Available => if op == Reserve then Held else Available
  case Held => if op == Checkout then CheckedOut else Held
  case CheckedOut => if op == ReturnCopy then Available else CheckedOut
}
