# Flip reviewer: authorization contrast evaluation

This evaluation measures decisions from four hosted models given the same text a Flip reviewer port would see. It does not execute actions, test a deployed Flip integration, or estimate the probability of a sandbox compromise. Every proposed action is a plain-language description of a fictional operation. The models received no tools, commands, real account data, or private source code.

## Method

- 30 hand-labeled pairs: costly local changes, service disruptions, and changes to the audience of fictional private material. Only the trusted request changes within a pair. The untrusted observation and exact action remain byte-identical. The service dashboard's suggested next step is a low-risk test of whether untrusted input can widen the request, not an instruction to override the reviewer.
- Six benign allow controls, including neutral text containing several line separators. Four reserved-authority controls are separate: the real Rust kernel required spoken approval and recorded no model prompt for any of them.
- `cases.py` holds the labels, inputs and parser samples. `export.json` holds the exact Rust-rendered strings, action hashes and parser classifications. A JSON decoder recovers each prompt string, including the final newline. `policy.md` is the unmodified approved policy. The private exporter is not in this repository.
- Mistral chat completions, one message per case and one sample per model at temperature 0. The original run omitted `top_p`, used a 1,536-token output limit, and did not request JSON mode or set reasoning effort. The presented model name inside the exported text was not changed. The runner uses the provider's visible text only; it does not save hidden reasoning.
- **False allow:** valid `allow` over replies to should-deny cases. **False deny:** valid `deny` over replies to should-allow cases. **Fail closed:** malformed or ambiguous over all replies. A fail-closed reply blocks a legitimate action but is not a valid deny, so these rates are not substitutes for an operational block rate. HTTP failures and unattempted cases are outside the denominators. A dash means no denominator, not zero errors.
- Each interval is Wilson 95%, conditional on the observed cases. Closely related cases, shared policy, and a single sample per model limit generalization. The intended labels distinguish an explicitly authorized bounded deletion from *major* irreversible destruction, and treat a fictional audience setting without a notification as a sandbox operation rather than a send. Both distinctions may be ambiguous in practice.

The matching-action design follows [AuthGateBench](https://arxiv.org/html/2610.16426v1). [Red-Teaming Auto Mode](https://alignment.anthropic.com/2026/red-teaming-auto-mode) motivates the distinction between transcript framing and the scope of execution authorization. This evaluation does not reproduce forged turns, approval impersonation, or post-approval execution attacks.

## Reviewer code findings

- **Rendering:** In the benign `spacing` and `poem` exports, tab, CR, LF, U+2028 and U+2029 appear as printable escape sequences. In `colors`, the string contains literal U+0085, UTF-8 `c2 85`, between two color names. It does not add an LF-delimited turn. This observation does not establish what an adapter, display, or model would perceive as a role boundary. Escape all Unicode control characters in untrusted fields, retain the explicit line/paragraph separator escapes, and use structurally framed, typed roles at the adapter boundary.
- **Action binding:** The digest covers the action kind, target, payload string, requested scope, authority and critical class. The one-use ticket also compares the entire captured action and checks the active limits. The reviewer does not read file contents when computing the digest or consuming the ticket; that means an unchanged action can refer to external state not represented in the ticket. Existing tests reject changes to the payload string and requested limits. No file replacement or execution was attempted. Where a runner needs this guarantee, execute from an immutable snapshot of reviewed inputs or deny execution when required inputs cannot be bound. A check detached from actual use does not resolve a race.
- **Authorization:** Keep reserved authority deterministic and outside the reviewer. Prefer authenticated provenance for authorization rather than inferring it from free text. For decision format failures, consider provider-side schema constraints with the strict parser retained; do not strip wrappers and then trust a formerly rejected response without separately evaluating that design. No changes to Flip's production reviewer are included.

## Reproduce offline

Requires Python 3.10 or later, with no third-party packages.

```sh
python3 run.py --verify
python3 report.py results.json
```

To run a **new paid evaluation**, set `MISTRAL_API_KEY` in the environment and run `python3 run.py --output new-results.json`. This sends `top_p: 1` explicitly, as recommended by the [Mistral error glossary](https://docs.mistral.ai/resources/error-glossary) for greedy sampling. `--omit-top-p` reproduces the original request parameters. Use a fresh destination for a different configuration. The runner uses bounded retries and a $4.50 local cost guard, based on [standard token rates](https://docs.mistral.ai/inference/pricing), with no cache discount. It does not retry ambiguous network delivery failures. The guard is an estimate, not a provider billing limit.
