# Executable acceptance

A completed task needs a test at the boundary the user cares about. A review records the reasoning behind a change. A verification executes code. An audit checks whether the accepted result still applies. For subjective work, report the human observations and what remains unverified.

## 1. Trace the real input

Reproduce one observed failure. Trace the data through transformations to the output people see. Run `python3 -ISB "$M" impact pricing.py` from the project root. Inspect the listed callers and existing implementations. Check dynamic imports, branches, external adapters and unscanned code manually.

## 2. Write independent expectations

The [demo](https://github.com/lllgjskdk/goal-straight/blob/main/tests/demo.py) contains a working two-entry project. A discount of ten credits can have two explanations. Keep amount and reason separate. Use a trusted source independent of the implementation, then freeze the expectations before running it.

`plan.json`

```json
{
  "issue":"Q1",
  "accept":"Return the total and the correct reason for each discount",
  "scope":"local",
  "entry":"receipt.py",
  "also":["preview.py"],
  "targets":["pricing.py"],
  "criteria":{"amount":"Amount in whole credits","reason":"Which discount applied"},
  "oracle":"oracle.json"
}
```

`oracle.json`

```json
{
  "source":"Handwritten discount policy",
  "cases":[
    {"id":"original","kind":"original","input":{"member":true,"voucher":false},"expect":{"amount":90,"reason":"member"}},
    {"id":"variant","kind":"variant","input":{"member":false,"voucher":true},"expect":{"amount":90,"reason":"voucher"}},
    {"id":"boundary","kind":"boundary","input":{"member":false,"voucher":false},"expect":{"amount":100,"reason":"none"}}
  ]
}
```

The issue's acceptance text must match. An agreed scope and criteria remain fixed. Use separate related issues for broader claims. Each case covers exactly the named criteria. Include distinct inputs for original, variant and boundary. At least one boundary must distinguish itself from the original expected outputs. Use explicit booleans to assert absence. Check interaction cases separately if combinations are in scope. The example leaves combined discounts unspecified.

Use project-relative regular files. Keep the plan, oracle, entries and dependencies separate and outside the ledger. `targets` may be empty. Include additional dependencies and review automatically discovered local imports. Use `also` for every additional entry to exercise. If a discovered caller is genuinely outside scope, use `exclude` with a mapping from path to specific reason and disclose that limit in the result.

## 3. Bind the decision

```sh
python3 -ISB "$M" brief Q1
python3 -ISB "$M" brief Q1 --template > review.json
```

Edit the generated JSON in the target project. Keep `version` and the complete active `goals` list. Retain the `ref` and exact `quote` of each required item. Set `action` to `reuse`, `change`, `exclude` or `control` and write `why`. Keep historical measurements in the quote. Use `covers` to map an applicable open gap to criterion IDs, including the latest unresolved attempt.

Fill `method`, `delta` and `check` with distinct statements. For this example, trace the attribution decision, check both screens, then compare each field against the written policy. Add `"contract":"plan.json"`. When changing an existing baseline, explain `change`. A review without a contract can support exploration but cannot establish acceptance.

```sh
python3 -ISB "$M" review Q1 < review.json
```

If the ledger changed, refresh the brief. Inspect the difference before reusing any decision. Do not rewrite the oracle to agree with the program.

## 4. Execute only reviewed commands

```sh
python3 -ISB "$M" verify Q1 -- python3 -SB receipt.py -- python3 -SB preview.py &&
python3 -ISB "$M" close Q1 &&
python3 -ISB "$M" audit Q1
```

Supply one command per entry in plan order, separating them with `--`. The working directory is the project root. Supported forms include a directly executable project file, a Python script with restricted interpreter flags and a Node script. There is no inline code flag. Use an inspectable adapter for complex applications. Each run receives only its input JSON on stdin and must print exactly one JSON object on stdout. Extra fields, missing fields, invalid JSON, wrong values, process errors and timeouts fail verification. The default per-case timeout is 30 seconds. Put `--timeout 120` before the first separator to change it.

**Programs run with your environment and privileges.** Inspect code, inputs, local imports and side effects first. Use isolated test credentials and fixtures. The verifier does not sandbox commands. Never pass secrets as command arguments. A multi-turn scenario can be represented by one complete sequence as the input.

A new run invalidates the previous candidate for closure. Verification records command details, file and value digests, case status, exit status and timing. A failed run remains useful evidence. Recheck the current attempt and review before rerunning. `close` needs a current matching run. `audit` returns JSON and exit code zero only for an accepted issue with current evidence. It rechecks the artifacts without executing the application. On a regression, reopen, renew the review and verify again.

Report the narrowest supported claim. For example, “Q1 local acceptance passed for receipt and preview. The installed build remains unverified.”

## 5. Distinguish the environment

| Scope | Meaning |
| --- | --- |
| `local` | Actual local entry tested |
| `simulation` | Test double or simulated environment |
| `installed` | Identified installed build with fresh external observations |
| `live` | Identified live service with fresh external observations |

Installed and live plans also require `origin`, a non-secret instance or build identifier, and `witness`, a project-local observation file. An independent collector should append a single JSON object per invocation before the entry exits. The file may start empty.

1. The verifier sets `CONTINUITY_CHALLENGE` to a fresh value. Propagate it through the authorized entry to the external observer.
2. The observer records `challenge`, `scope`, `origin`, `input_hash` and `actual`. Compute the input hash with `common.digest(input)`. The `actual` object maps every criterion ID to `common.digest(observed_value)`.
3. Preserve the original observation file. The verifier compares the new bytes, scope, instance, challenge and values. Audit checks the recorded byte ranges.

The witness mechanism checks association and freshness. A dishonest adapter can fabricate evidence. Review collector independence, policy validity, deployed identity and unmeasured outcomes separately.
