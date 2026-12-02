import Model

open Workflow

private def parseState : String → Option State
  | "QUEUED" => some .queued
  | "RUNNING" => some .running
  | "CANCELED" => some .canceled
  | "CANCELLED" => some .canceled
  | "COMPLETED" => some .completed
  | _ => none

private def wireState : State → String
  | .queued => "QUEUED"
  | .running => "RUNNING"
  | .canceled => "CANCELED"
  | .completed => "COMPLETED"

def main : IO UInt32 := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let row ← input.getLine
    if row.isEmpty then break
    let [start, count] := row.trimAscii.toString.splitOn " " | return 2
    let some initial := parseState start | return 2
    let some n := count.toNat? | return 2
    if n == 0 || n > 10 then return 2
    let mut state := initial
    let mut observations := #[]
    for _ in [:n] do
      state := cancel state
      observations := observations.push (wireState state)
    output.putStrLn (String.intercalate " " observations.toList)
  return 0
