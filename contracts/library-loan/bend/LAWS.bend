import Base
import ./model.bend as Loan

# LOAN-01: reserve from every possible initial state.
law loan_01:
  {Loan.reserve(Loan.Available{}) == Loan.Held{} : Loan.State} &
  ({Loan.reserve(Loan.Held{}) == Loan.Held{} : Loan.State} &
   {Loan.reserve(Loan.CheckedOut{}) == Loan.CheckedOut{} : Loan.State})

# LOAN-02: checkout from every possible initial state.
law loan_02:
  {Loan.checkout(Loan.Available{}) == Loan.Available{} : Loan.State} &
  ({Loan.checkout(Loan.Held{}) == Loan.CheckedOut{} : Loan.State} &
   {Loan.checkout(Loan.CheckedOut{}) == Loan.CheckedOut{} : Loan.State})

# LOAN-03: return from every possible initial state.
law loan_03:
  {Loan.return_loan(Loan.Available{}) == Loan.Available{} : Loan.State} &
  ({Loan.return_loan(Loan.Held{}) == Loan.Held{} : Loan.State} &
   {Loan.return_loan(Loan.CheckedOut{}) == Loan.Available{} : Loan.State})
