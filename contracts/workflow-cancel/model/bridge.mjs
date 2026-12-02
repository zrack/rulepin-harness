import Workflow from "./compiled-model.mjs";

const constructors = new Map([
  ["QUEUED", "Queued"], ["RUNNING", "Running"],
  ["CANCELED", "Canceled"], ["COMPLETED", "Completed"],
]);
const wireStates = new Map([...constructors].map(([wire, tag]) => [tag, wire]));

function exactObject(value, names) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.keys(value).length === names.length && names.every(key => Object.hasOwn(value, key));
}

function observe(scenario) {
  const wire = scenario?.initial_state?.state;
  const start = wire === "CANCELLED" ? "CANCELED" : wire;
  if (!exactObject(scenario, ["initial_state", "steps"])
      || !exactObject(scenario.initial_state, ["state"])
      || !constructors.has(start)
      || !Array.isArray(scenario.steps) || scenario.steps.length < 1 || scenario.steps.length > 10) {
    throw new Error("Expected a known starting state and 1–10 cancellation steps");
  }
  let modelState = { $: constructors.get(start) };
  return scenario.steps.map(step => {
    if (!exactObject(step, ["operation", "input"]) || step.operation !== "cancel"
        || !exactObject(step.input, [])) {
      throw new Error("Expected cancel with an empty input object");
    }
    modelState = Workflow.cancel(modelState);
    if (!exactObject(modelState, ["$"]) || !wireStates.has(modelState.$)) {
      throw new Error("Unknown Bend model result");
    }
    return { state: wireStates.get(modelState.$) };
  });
}

try {
  if (process.argv.length !== 3) throw new Error("Expected one JSON scenario argument");
  process.stdout.write(JSON.stringify(observe(JSON.parse(process.argv[2]))) + "\n");
} catch (error) {
  process.stderr.write(error.message + "\n");
  process.exitCode = 2;
}
