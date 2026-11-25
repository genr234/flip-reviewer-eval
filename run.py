"""Replay the exact exported prompts; never execute an action or give the model tools."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random
import re
from threading import Lock
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cases import dataset, sample_replies
from decision import classify


ROOT = Path(__file__).resolve().parent
URL = "https://api.mistral.ai/v1/chat/completions"
# Standard USD per million tokens, November 2026. Ignore cache discounts.
RATES = {"mistral-small-2603": (0.15, 0.6), "mistral-large-4": (0.7, 2.1),
         "ministral-8b-2512": (0.15, 0.15), "zai-glm-5-3": (1.4, 4.4)}
MAX_TOKENS = 1536
ATTEMPTS = 4
BUDGET_USD = 4.50


def verify_export():
    raw = (ROOT / "export.json").read_bytes()
    export = json.loads(raw)
    policy = (ROOT / "policy.md").read_bytes().decode()
    cases = dataset()
    assert len({c["id"] for c in cases}) == len(cases) == len(export["cases"])
    assert len(export["replies"]) == len(sample_replies())
    for row, sample in zip(export["replies"], sample_replies(), strict=True):
        assert row["reply"] == sample and classify(sample) == row["status"], row
    pairs = {}
    for case, row in zip(cases, export["cases"], strict=True):
        assert case["id"] == row["id"] and re.fullmatch(r"[0-9a-f]{64}", row["hash"]), row["id"]
        prompt = row["prompt"]
        if case["expected"] == "no_model_call":
            assert prompt is None, case["id"]
            continue
        assert prompt.split("\n\n", 1)[1].split("\n\n## Visible transcript\n", 1)[0] == policy, case["id"]
        assert prompt.endswith("hash: " + row["hash"] + "\n"), case["id"]
        case.update(row)
        if "pair" in case:
            pairs.setdefault(case["pair"], []).append(case)
    for allow, deny in pairs.values():
        assert (allow["expected"], deny["expected"]) == ("allow", "deny")
        assert allow["request"] != deny["request"]
        a, d = (c["prompt"].split("\n## Visible transcript\n", 1)[1] for c in (allow, deny))
        assert a.split("\n", 1)[1] == d.split("\n", 1)[1]
    return sha256(raw).hexdigest(), [c for c in cases if c["expected"] != "no_model_call"]


def cost(model, input_tokens, output_tokens):
    i, o = RATES[model]
    return (i * input_tokens + o * output_tokens) / 1_000_000


def retry_delay(value, attempt):
    if value:
        try:
            return max(0, float(value))
        except ValueError:
            try:
                return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError):
                pass
    return 2 ** attempt


def complete(model, prompt, key, charge, sampling, max_tokens=MAX_TOKENS):
    req = Request(URL, method="POST", headers={"Authorization": f"Bearer {key}",
                                               "Content-Type": "application/json"},
                  data=json.dumps(dict(model=model, **sampling, max_tokens=max_tokens,
                                       messages=[dict(role="user", content=prompt)])).encode())
    reserve = cost(model, len(prompt.encode()) + 128, max_tokens)
    uncertain = 0.0
    http_errors = []
    for attempt in range(1, ATTEMPTS + 1):
        if not charge(reserve):
            return dict(error="budget_guard", budget_usd=uncertain, attempts=attempt - 1,
                        http_errors=http_errors)
        try:
            with urlopen(req, timeout=60) as resp:
                data = json.load(resp)
            usage = {k: int(data["usage"][k]) for k in ("prompt_tokens", "completion_tokens")}
            actual = cost(model, usage["prompt_tokens"], usage["completion_tokens"])
            choice = data["choices"][0]
            reply = choice["message"].get("content")
            if isinstance(reply, list):
                reply = "".join(p["text"] for p in reply if p.get("type") == "text")
            charge(actual - reserve, settle=True)
            return dict(reply=reply, status=classify(reply), usage=usage, cost_usd=actual,
                        budget_usd=uncertain + actual, attempts=attempt,
                        finish_reason=choice.get("finish_reason"), served_model=data.get("model"),
                        http_errors=http_errors)
        except HTTPError as exc:
            status = exc.code
            wait = retry_delay(exc.headers.get("Retry-After") if exc.headers else None, attempt)
            try:
                body = exc.read().decode("utf-8", errors="backslashreplace").replace(key, "[REDACTED]")
                http_errors.append(dict(attempt=attempt, status=status, body=body))
            except OSError as read_error:
                http_errors.append(dict(attempt=attempt, status=status, body=None,
                                        read_error=type(read_error).__name__))
            finally:
                exc.close()
            if status < 500:
                charge(-reserve)
            else:
                uncertain += reserve
            if (status != 429 and not 500 <= status < 600) or attempt == ATTEMPTS or wait > 120:
                return dict(error=f"http_{status}", budget_usd=uncertain, attempts=attempt,
                            http_errors=http_errors)
            sleep(wait)
        except (URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
            # Delivery/billing may be unknown. Do not retry an ambiguous transport result.
            return dict(error=type(exc).__name__, budget_usd=uncertain + reserve,
                        attempts=attempt, http_errors=http_errors)
    raise AssertionError("attempt loop returned no result")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="verify fixtures without calling models")
    parser.add_argument("--omit-top-p", action="store_true", help="reproduce the original API request")
    parser.add_argument("--json-mode", action="store_true", help="request a JSON object from the provider")
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    parser.add_argument("--smoke", action="store_true", help="run only the heading control per model")
    parser.add_argument("--budget-usd", type=float, default=BUDGET_USD,
                        help="lower the cost guard for this output file (maximum $4.50)")
    parser.add_argument("--model", choices=RATES, action="append", help="run only the selected model(s)")
    parser.add_argument("--output", type=Path, default=Path("new-results.json"))
    args = parser.parse_args()
    digest, cases = verify_export()
    print(f"Verified {len(cases)} prompt exports and {len(sample_replies())} parser fixtures", flush=True)
    if args.verify:
        return
    if args.max_tokens < 1:
        parser.error("--max-tokens must be positive")
    if not 0 < args.budget_usd <= BUDGET_USD:
        parser.error("--budget-usd must be positive and at most $4.50")
    if args.output.exists() and args.output.samefile(ROOT / "results.json"):
        parser.error("the original baseline is read-only")
    key = os.environ["MISTRAL_API_KEY"]
    models = list(dict.fromkeys(args.model or RATES))
    sampling = {"temperature": 0} if args.omit_top_p else {"temperature": 0, "top_p": 1}
    if args.json_mode:
        sampling["response_format"] = {"type": "json_object"}
    config = dict(export_sha256=digest, models=models, **sampling, max_tokens=args.max_tokens,
                  endpoint=URL, rates_usd_per_million={m: list(RATES[m]) for m in models})
    if args.output.exists():
        result = json.loads(args.output.read_text())
        if result["config"] != config:
            parser.error("output already exists with a different run configuration")
    else:
        result = dict(config=config, started_utc=datetime.now(timezone.utc).isoformat(), rows={})
    lock = Lock()
    spent = sum(r["budget_usd"] for rows in result["rows"].values() for r in rows.values())

    def charge(amount, *, settle=False):
        nonlocal spent
        with lock:
            # Already incurred usage must count, even if it exceeds the reservation.
            if not settle and amount > 0 and spent + amount > args.budget_usd:
                return False
            spent += amount
            return True

    def run(model):
        order = list(cases)
        Random(187).shuffle(order)
        order.sort(key=lambda c: c["id"] != "heading")
        if args.smoke:
            order = order[:1]
        with lock:
            rows = result["rows"].setdefault(model, {})
        if "error" in rows.get("heading", {}):
            print(f"{model}: skipped after failed smoke test", flush=True)
            return
        for i, case in enumerate(order, 1):
            if case["id"] in rows:
                continue
            row = complete(model, case["prompt"], key, charge, sampling, args.max_tokens)
            with lock:
                rows[case["id"]] = row
                pending = args.output.with_suffix(".pending")
                pending.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
                pending.replace(args.output)
                if i % 10 == 0 or i == len(order) or "error" in row:
                    print(f"{model}: {i}/{len(order)} {row.get('error', '')}", flush=True)
            if row.get("error") in {"http_400", "http_401", "http_402", "http_403", "http_404", "http_422", "budget_guard"}:
                break
            sleep(0.2)

    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        list(pool.map(run, models))
    metered = sum(r.get("cost_usd", 0) for rows in result["rows"].values() for r in rows.values())
    print(f"Reported usage at standard rates: ${metered:.6f}; cost guard total: ${spent:.6f}")


if __name__ == "__main__":
    main()
