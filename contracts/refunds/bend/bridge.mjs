import Refund from "./model.mjs";

const batch = JSON.parse(process.argv[2]);
const rows = batch.map(([remaining, cents, seen]) => {
  // The verified model uses U32. Nonpositive requests share the invalid-amount branch.
  const result = Refund.step(remaining, Math.max(0, cents), seen);
  return [result.$.toUpperCase(), result.balance];
});
process.stdout.write(JSON.stringify(rows));
