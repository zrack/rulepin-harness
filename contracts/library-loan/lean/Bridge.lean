import Model

open Circulation

private def decodeState : String → Option State
  | "AVAILABLE" => some .available
  | "HELD" => some .held
  | "CHECKED_OUT" => some .checkedOut
  | _ => none

private def decodeOp : String → Option Op
  | "reserve" => some .reserve
  | "checkout" => some .checkout
  | "return" => some .returnItem
  | _ => none

private def encodeState : State → String
  | .available => "AVAILABLE"
  | .held => "HELD"
  | .checkedOut => "CHECKED_OUT"

def main : IO UInt32 := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let row ← input.getLine
    if row.isEmpty then break
    let start :: operations := row.trimAscii.toString.splitOn " " | return 2
    let some initial := decodeState start | return 2
    if operations.isEmpty || operations.length > 10 then return 2
    let mut state := initial
    let mut observations := #[]
    for name in operations do
      let some op := decodeOp name | return 2
      state := step op state
      observations := observations.push (encodeState state)
    output.putStrLn (String.intercalate " " observations.toList)
  return 0
