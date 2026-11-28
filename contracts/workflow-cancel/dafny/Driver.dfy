method Main(args: seq<string>) {
  if |args| == 0 { return; }
  for i := 1 to |args| {
    var token := args[i];
    if |token| < 2 || token[0] !in "QRXD" {
      print "INVALID\n";
      return;
    }
    var state := if token[0] == 'Q' then Queued
                 else if token[0] == 'R' then Running
                 else if token[0] == 'X' then Cancelled
                 else Completed;
    for j := 1 to |token| {
      if token[j] != '+' {
        print "INVALID\n";
        return;
      }
      state := Cancel(state);
      print if state == Queued then "Q" else if state == Running then "R"
            else if state == Cancelled then "X" else "D";
    }
    print "\n";
  }
}
