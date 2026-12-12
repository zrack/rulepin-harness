// One token encodes the seen bit, sign bit and two fixed-width seven-digit fields.
method Main(args: seq<string>) {
  if |args| == 0 { return; }
  for i := 1 to |args| {
    var t := args[i];
    if |t| != 16 || t[0] !in "01" || t[1] !in "01" { return; }
    var r := 0;
    var a := 0;
    for j := 2 to 9 {
      if t[j] !in "0123456789" || t[j + 7] !in "0123456789" { return; }
      r := r * 10 + (t[j] as int) - ('0' as int);
      a := a * 10 + (t[j + 7] as int) - ('0' as int);
    }
    var result := Step(r, if t[1] == '1' then -a else a, t[0] == '1');
    print if result.Duplicate? then "DUPLICATE" else if result.Invalid? then "INVALID"
          else if result.Exceeds? then "EXCEEDS" else "REFUNDED", " ", result.balance, "\n";
  }
}
