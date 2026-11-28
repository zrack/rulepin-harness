import Loan from "./compiled-model.mjs";

const constructors = new Map([
  ["AVAILABLE", "Available"], ["HELD", "Held"], ["CHECKED_OUT", "CheckedOut"],
]);
const wireStates = new Map([...constructors].map(([wire, tag]) => [tag, wire]));
const operations = new Map([
  ["reserve", Loan.reserve], ["checkout", Loan.checkout], ["return", Loan.return_loan],
]);

function exactObject(value, keys) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
}

function observe(scenario) {
  if (!exactObject(scenario, ["initial_state", "steps"])
      || !exactObject(scenario.initial_state, ["state"]) || !constructors.has(scenario.initial_state.state)
      || !Array.isArray(scenario.steps) || scenario.steps.length < 1 || scenario.steps.length > 10) {
    throw new Error("Expected a library state and a sequence of 1–10 steps");
  }
  let modelState = { $: constructors.get(scenario.initial_state.state) };
  return scenario.steps.map(step => {
    if (!exactObject(step, ["operation", "input"]) || !operations.has(step.operation)
        || !exactObject(step.input, [])) {
      throw new Error("Expected reserve, checkout or return with empty input");
    }
    modelState = operations.get(step.operation)(modelState);
    if (!exactObject(modelState, ["$"]) || !wireStates.has(modelState.$)) {
      throw new Error("Unrecognized library state from the compiled Bend model");
    }
    return { state: wireStates.get(modelState.$) };
  });
}

try {
  if (process.argv.length !== 3) throw new Error("Expected one JSON batch argument");
  const scenarios = JSON.parse(process.argv[2]);
  if (!Array.isArray(scenarios) || scenarios.length < 1 || scenarios.length > 8) {
    throw new Error("Expected between one and eight scenarios per bridge call");
  }
  process.stdout.write(JSON.stringify(scenarios.map(observe)) + "\n");
} catch (error) {
  process.stderr.write(error.message + "\n");
  process.exitCode = 2;
}
