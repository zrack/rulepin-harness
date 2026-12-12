import Model

open Refund

def encode : Status → String
  | .duplicate => "DUPLICATE"
  | .invalid => "INVALID"
  | .exceeds => "EXCEEDS"
  | .refunded => "REFUNDED"

def main : IO UInt32 := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let row ← input.getLine
    if row.isEmpty then break
    let [r, a, seen] := row.trimAscii.toString.splitOn " " | return 2
    let some remaining := r.toNat? | return 2
    let some cents := a.toInt? | return 2
    unless seen == "0" || seen == "1" do return 2
    let (status, balance) := step remaining cents (seen == "1")
    output.putStrLn s!"{encode status} {balance}"
  return 0
