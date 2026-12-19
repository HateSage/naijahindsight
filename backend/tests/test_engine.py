"""Real tests for the NaijaHindsight engine (stdlib unittest).

Run from the repo root:
    python3 -m unittest discover -s backend/tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from naijahindsight.engine import (Catalog, Memory, blast_radius,
                                   investigate, parse_incident)

INCIDENT = ("Orders table show NULL values in customer_id since 3:00 AM. "
            "Customer care is receiving complaints from Lagos and "
            "Port Harcourt customers.")


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()

    def test_parses_asset_symptom_column_time_regions(self):
        inc = parse_incident(INCIDENT, self.catalog)
        self.assertEqual(inc.asset_id, "orders")
        self.assertTrue(inc.resolved)
        self.assertEqual(inc.symptom, "nulls")
        self.assertEqual(inc.column, "customer_id")
        self.assertEqual(inc.since, "3:00 AM WAT")
        self.assertEqual(inc.regions, ["Lagos", "Port Harcourt"])

    def test_longest_alias_wins(self):
        inc = parse_incident("raw orders feed is stale", self.catalog)
        self.assertEqual(inc.asset_id, "raw_orders")
        self.assertEqual(inc.symptom, "stale")

    def test_unknown_asset_falls_back_unresolved(self):
        inc = parse_incident("something broke somewhere", self.catalog)
        self.assertFalse(inc.resolved)
        self.assertEqual(inc.asset_id, "orders")


class LineageTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()

    def test_upstream_walk(self):
        up = {a.id: h for a, h in self.catalog.walk("orders", "upstream")}
        self.assertEqual(up["stg_orders"], 1)
        self.assertEqual(up["raw_customers"], 2)
        self.assertEqual(up["raw_orders"], 2)

    def test_downstream_walk_and_hop_limit(self):
        down = {a.id for a, _ in self.catalog.walk("raw_orders", "downstream",
                                                   max_hops=1)}
        self.assertEqual(down, {"stg_orders"})
        down3 = {a.id for a, _ in self.catalog.walk("orders", "downstream")}
        self.assertIn("cbn_report", down3)
        self.assertIn("fraud_model", down3)


class BlastRadiusTests(unittest.TestCase):
    def test_formula_and_ranking(self):
        entries, total = blast_radius(Catalog(), "orders")
        by_id = {e["asset_id"]: e for e in entries}
        # report: type 3.0 x criticality 5 x owner 1.2 / 1 hop = 18.0
        self.assertEqual(by_id["cbn_report"]["score"], 18.0)
        # dashboard: 2.0 x 5 x 1.2 = 12.0 ; view: 1.5 x 4 x 1.2 = 7.2
        self.assertEqual(by_id["payments_dashboard"]["score"], 12.0)
        self.assertEqual(by_id["customer_care_view"]["score"], 7.2)
        self.assertEqual(entries[0]["asset_id"], "cbn_report")
        self.assertAlmostEqual(total, sum(e["score"] for e in entries))

    def test_leaf_asset_has_zero_blast(self):
        entries, total = blast_radius(Catalog(), "cbn_report")
        self.assertEqual(entries, [])
        self.assertEqual(total, 0.0)


class InvestigateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.memory = Memory(Path(self.tmp.name) / "memory.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_run_approved_writes_postmortem(self):
        res = investigate(INCIDENT, self.memory, approve=lambda a: True)
        self.assertTrue(res.approved)
        self.assertEqual(len(res.phases), 9)
        self.assertTrue(res.committed)
        self.assertIn("raw_customers", res.hypotheses[0]["hypothesis"])
        saved = self.memory.load()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["id"], res.postmortem_id)
        self.assertEqual(saved[0]["symptom"], "nulls")

    def test_approval_gate_blocks_commit(self):
        res = investigate(INCIDENT, self.memory, approve=lambda a: False)
        self.assertFalse(res.approved)
        self.assertEqual(res.committed, [])
        gate = [p for p in res.phases if p["phase"] == "Human gate"][0]
        self.assertIn("REJECTED", gate["detail"])

    def test_second_run_recalls_first(self):
        first = investigate(INCIDENT, self.memory, approve=lambda a: True)
        self.assertEqual(first.recalled, [])
        second = investigate(
            "Orders table again show NULL values in customer_id since "
            "4:15 AM, Abuja customers complaining",
            self.memory, approve=lambda a: True)
        self.assertEqual(len(second.recalled), 1)
        self.assertEqual(second.recalled[0]["id"], first.postmortem_id)
        recall_phase = [p for p in second.phases
                        if p["phase"] == "Recall"][0]
        self.assertIn(first.postmortem_id, recall_phase["detail"])
        # Memory boosts the previously-seen root cause.
        self.assertGreater(second.hypotheses[0]["score"],
                           first.hypotheses[0]["score"])
        self.assertIn("Seen before", second.hypotheses[0]["evidence"])

    def test_unrelated_incident_does_not_recall(self):
        investigate(INCIDENT, self.memory, approve=lambda a: True)
        other = investigate("Ops monitor dashboard is stale",
                            self.memory, approve=lambda a: True)
        self.assertEqual(other.recalled, [])

    def test_corrupt_memory_file_is_tolerated(self):
        Path(self.memory.path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.memory.path).write_text("{not json")
        self.assertEqual(self.memory.load(), [])


if __name__ == "__main__":
    unittest.main()
