# Security policy

Report suspected vulnerabilities privately to the maintainer. Use the repository's private vulnerability reporting feature if it is available.

Use synthetic data for public reproductions. Saved runs can contain exact inputs and responses. Check artifacts before sharing them and keep credentials, personal data and proprietary material out of public issues. The [operator guide](docs/onboarding/ENGINE_MATRIX.md#cli-exits-and-evidence-redaction) describes what the built-in redaction mode retains.

## External applications

Register only trusted scripts. A fresh process, restricted imports and I/O guardrails cannot isolate hostile code. Use a disposable account or environment with no secrets. Never let a candidate revision register itself in an operator-owned registry. Keep the registry outside the candidate repository, restrict writes to the reviewer and use a trusted harness installation. A local operator can change both pins in successive steps. Local registration provides no remote attestation or second-person guarantee.

Normal verification can display the first differing values. Evidence and refund comparisons contain full inputs and outputs. Use synthetic cases and keep the run folder private. For summary-only external checks choose `rulepin verify --redact` before running. That mode disables replay. [Execution details](ARCHITECTURE.md#enroll-a-rule-in-your-own-application)
