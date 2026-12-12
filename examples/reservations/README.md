# Who can release a reserved seat?

Ana reserves seat A. Ben tries to release it. The system must reject Ben’s action and preserve Ana’s reservation. The same rule applies if a previous owner retries a release after somebody else has reserved the seat.

[The app](app.py) reads one JSON object from standard input and writes one JSON object to standard output. It needs only the Python standard library. For example, the `wrong-owner` input is

```json
{"actions":[{"op":"reserve","seat":"A","user":"Ana"},{"op":"release","seat":"A","user":"Ben"}]}
```

[The case pack](rulepin.json) records both seats after every action.

```json
{"steps":[{"status":"RESERVED","seats":{"A":"Ana","B":null}},{"status":"NOT_OWNER","seats":{"A":"Ana","B":null}}]}
```

## Decision rules

Both seats start free. Each action names one seat and one user. Users are synthetic labels. The example assumes the caller already knows who made the request.

| Action | Free seat | Held by this user | Held by someone else |
| --- | --- | --- | --- |
| Reserve | `RESERVED` | `ALREADY_HELD` | `TAKEN` |
| Release | `ALREADY_FREE` | `RELEASED` | `NOT_OWNER` |

Only `RESERVED` and `RELEASED` change ownership. The other seat stays untouched. The five cases cover 16 actions, including retries and a late release after a transfer.

## Introduce the defect

In a disposable copy of `app.py`, replace `elif owner != user:` with `elif owner is None:`. Keep the expected observations fixed. At step 2 of `wrong-owner`, Ben now gets `RELEASED` and seat A becomes free. Restore the owner comparison to repair the app.

If you followed the [first app guide](../../docs/onboarding/FIRST_APP.md), review the code change, then run `rulepin register app.py --replace --registry "$owner"` and `rulepin verify --registry "$owner"`. Copy the printed replay command before restoring the file. Repeat both commands after the repair and expect five passing cases. Leave `rulepin.json` unchanged throughout.
