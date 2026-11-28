datatype CopyState = Available | Held | CheckedOut
datatype Action = Reserve | Checkout | ReturnCopy

function Step(state: CopyState, op: Action): CopyState {
  match op
  case Reserve => if state == Available then Held else state
  case Checkout => if state == Held then CheckedOut else state
  case ReturnCopy => if state == CheckedOut then Available else state
}
