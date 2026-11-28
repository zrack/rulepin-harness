namespace Circulation

inductive State where
  | available
  | held
  | checkedOut

inductive Op where
  | reserve
  | checkout
  | returnItem

def step : Op → State → State
  | .reserve => fun
    | .available => .held
    | .held => .held
    | .checkedOut => .checkedOut
  | .checkout => fun
    | .available => .available
    | .held => .checkedOut
    | .checkedOut => .checkedOut
  | .returnItem => fun
    | .available => .available
    | .held => .held
    | .checkedOut => .available

end Circulation
