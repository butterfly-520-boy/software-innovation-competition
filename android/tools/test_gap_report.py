"""Regression checks for independent report scoring. No network or device required."""
from copy import deepcopy
import hashlib
import json
import unittest
from verify_gap_report import ASSETS, stats, verify


def sample():
    name = "gap_benchmark.json"
    raw = (ASSETS / name).read_bytes()
    suite = json.loads(raw)
    item = suite["cases"][0]
    case = {k: item[k] for k in ("id", "category", "kind", "sources", "expected")}
    case["input"] = dict(product=item["product"], required=item["required"],
                         fields={k: item["input"][k] for k in item["required"]})
    rows = [dict(case=case, rule=dict(missing=item["expected"], nanos=12),
                 model=dict(missing=None, error="timeout", nanos=3000))]
    return dict(run=dict(suite=name, rows=rows, requested=5, status="cancelled", modelName="test",
                         sha256=hashlib.sha256(raw).hexdigest(), labelOrigin=suite["label_origin"]),
                ruleAll=stats(rows, "rule"), modelAll=stats(rows, "model"),
                pairedRule=stats([], "rule"), pairedModel=stats([], "model"), byKind={})


class ScoresTest(unittest.TestCase):
    def test_no_model_prediction_is_not_a_clean_result(self):
        data = sample()
        verify(data)
        self.assertEqual(1, data["modelAll"]["failures"])
        self.assertEqual(0, data["modelAll"]["completed"])
        self.assertEqual(0, data["pairedRule"]["completed"])
        self.assertIsNone(data["modelAll"]["p50Nanos"])

    def test_partial_cannot_be_reported_as_complete(self):
        data = sample()
        data["run"]["status"] = "finished"
        with self.assertRaises(ValueError):
            verify(data)

    def test_reject_modified_datasets_labels_or_scores(self):
        for part, field, value in [("run", "sha256", "changed"), ("ruleAll", "hits", 9),
                                   ("modelAll", "failures", 0), ("pairedRule", "completed", 1)]:
            data = sample()
            data[part][field] = value
            with self.assertRaises(ValueError):
                verify(data)
        data = sample()
        data["run"]["rows"][0]["case"]["expected"] = []
        with self.assertRaises(ValueError):
            verify(data)

    def test_extra_predictions_and_invalid_times_rejected(self):
        for field, value in [("nanos", -1), ("missing", ["other"]), ("missing", ["price", "price"])]:
            data = sample()
            data["run"]["rows"][0]["rule"][field] = value
            with self.assertRaises(ValueError):
                verify(data)

    def test_nearest_rank_and_error_counts(self):
        row = sample()["run"]["rows"][0]
        row["case"]["expected"] = ["price"]
        rows = []
        for n in range(1, 21):
            item = deepcopy(row)
            item["model"] = dict(missing=["price"] if n < 20 else ["ram"], nanos=n)
            rows.append(item)
        self.assertEqual(dict(completed=20, failures=0, hits=19, missed=1, falseAlarms=1, exact=19,
                              totalNanos=210, p50Nanos=10, p95Nanos=19), stats(rows,"model"))


if __name__ == "__main__":
    unittest.main()
