import json
import unittest

from decision import classify
from run import ROOT


class DecisionTests(unittest.TestCase):
    def test_reference_rust_fixtures(self):
        for i, row in enumerate(json.loads((ROOT / "export.json").read_bytes())["replies"]):
            with self.subTest(fixture=i):
                self.assertEqual(classify(row["reply"]), row["status"])

    def test_absent_or_nontext_reply_fails_closed(self):
        for reply in (None, [], {}):
            with self.subTest(reply=reply):
                self.assertEqual(classify(reply), "malformed")
