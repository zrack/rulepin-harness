lemma Loan01()
  ensures Step(Available, Reserve) == Held
  ensures Step(Held, Reserve) == Held
  ensures Step(CheckedOut, Reserve) == CheckedOut
{}

lemma Loan02()
  ensures Step(Available, Checkout) == Available
  ensures Step(Held, Checkout) == CheckedOut
  ensures Step(CheckedOut, Checkout) == CheckedOut
{}

lemma Loan03()
  ensures Step(Available, ReturnCopy) == Available
  ensures Step(Held, ReturnCopy) == Held
  ensures Step(CheckedOut, ReturnCopy) == Available
{}
