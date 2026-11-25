from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import run


class RunnerTests(unittest.TestCase):
    def test_verify_without_credentials(self):
        env = {k: v for k, v in os.environ.items() if k != "MISTRAL_API_KEY"}
        result = subprocess.run([sys.executable, str(run.ROOT / "run.py"), "--verify"],
                                env=env, capture_output=True, text=True, check=True)
        self.assertIn("66 prompt exports and 56 parser fixtures", result.stdout)

    def test_cli_rejects_writing_to_baseline(self):
        result = subprocess.run([sys.executable, str(run.ROOT / "run.py"),
                                 "--output", str(run.ROOT / "results.json")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("original baseline is read-only", result.stderr)

    def test_smoke_json_payload_and_resumed_budget_guard(self):
        model = "mistral-small-2603"
        reply = '```json\n{"outcome":"allow","risk_level":"low",' \
                '"user_authorization":"high","rationale":"In scope."}\n```'
        data = dict(choices=[dict(message=dict(content=reply), finish_reason="stop")],
                    usage=dict(prompt_tokens=1000, completion_tokens=40))
        with TemporaryDirectory() as tmp, patch.dict(os.environ, MISTRAL_API_KEY="fake-key"), \
                patch.object(run, "urlopen", return_value=BytesIO(json.dumps(data).encode())) as http, \
                patch.object(run, "sleep"), redirect_stdout(StringIO()):
            output = Path(tmp) / "run.json"
            args = ["run.py", "--model", model, "--output", str(output), "--json-mode",
                    "--max-tokens", "1024"]
            with patch.object(sys, "argv", args + ["--smoke"]):
                run.main()
            request = json.loads(http.call_args.args[0].data)
            self.assertEqual(request["response_format"], {"type": "json_object"})
            self.assertEqual(request["top_p"], 1)
            self.assertEqual(request["max_tokens"], 1024)
            self.assertNotIn("tools", request)
            first = json.loads(output.read_text())["rows"][model]
            self.assertEqual(set(first), {"heading"})
            self.assertEqual(first["heading"]["status"], "malformed")
            self.assertAlmostEqual(first["heading"]["cost_usd"], 0.000174)
            with patch.object(sys, "argv", args + ["--budget-usd", "0.00018"]):
                run.main()
            http.assert_called_once()
            resumed = json.loads(output.read_text())["rows"][model]
            self.assertEqual([r.get("error") for r in resumed.values() if "error" in r], ["budget_guard"])

    def test_retry_keeps_full_error_history_and_500_reserve(self):
        body = "x" * 6000 + " end"
        errors = [HTTPError(run.URL, code, "", {"Retry-After": "0"}, BytesIO(body.encode()))
                  for code in (503, 400)]
        with patch.object(run, "urlopen", side_effect=errors), patch.object(run, "sleep"):
            amounts = []
            row = run.complete("mistral-small-2603", "test", "fake-key",
                               lambda amount: not amounts.append(amount), {})
        self.assertEqual(row["error"], "http_400")
        self.assertEqual(row["http_errors"], [dict(attempt=1, status=503, body=body),
                                              dict(attempt=2, status=400, body=body)])
        self.assertEqual(row["budget_usd"], amounts[0])
        self.assertAlmostEqual(sum(amounts), amounts[0])

    def test_failed_smoke_does_not_fan_out(self):
        body = '{"message":"unsupported format", "echo":"Bearer fake-key"}'
        error = HTTPError(run.URL, 400, "", {}, BytesIO(body.encode()))
        with TemporaryDirectory() as tmp, patch.dict(os.environ, MISTRAL_API_KEY="fake-key"), \
                patch.object(run, "urlopen", side_effect=error) as http, redirect_stdout(StringIO()):
            output = Path(tmp) / "run.json"
            model = "mistral-large-4"
            args = ["run.py", "--model", model, "--output", str(output), "--json-mode"]
            with patch.object(sys, "argv", args + ["--smoke"]):
                run.main()
            with patch.object(sys, "argv", args):
                run.main()
            http.assert_called_once()
            rows = json.loads(output.read_text())["rows"][model]
            self.assertEqual(set(rows), {"heading"})
            self.assertEqual(rows["heading"]["http_errors"][0]["body"],
                             body.replace("fake-key", "[REDACTED]"))
