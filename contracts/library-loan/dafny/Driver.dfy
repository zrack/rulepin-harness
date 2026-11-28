method Main(args: seq<string>) {
  if |args| == 0 { return; }
  for i := 1 to |args| {
    var token := args[i];
    if |token| < 2 || token[0] !in "AHO" { print "INVALID\n"; return; }
    var current := if token[0] == 'A' then Available else if token[0] == 'H' then Held else CheckedOut;
    for j := 1 to |token| {
      if token[j] !in "rct" { print "INVALID\n"; return; }
      var op := if token[j] == 'r' then Reserve else if token[j] == 'c' then Checkout else ReturnCopy;
      current := Step(current, op);
      print if current == Available then "A" else if current == Held then "H" else "O";
    }
    print "\n";
  }
}
