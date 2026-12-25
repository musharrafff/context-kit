"""Synthetic snapshots only. CLI tests run a standalone copy under a temporary root."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import briefs


def record(ident, kind, title, links=(), **fields):
    return dict(id=ident, kind=kind, title=title, links=list(links), **fields)


def fixture():
    return {"demo": True, "nodes": [
        record("a", "Account", "Blue Oak", ["s1", "missing"], status="Review", team="Sales",
               owner="Lee", stage="Pilot", priority="High", next_step="Check volume",
               due="2026-09-15", verified_by="Kim", verified_on="2026-09-04"),
        record("t", "Topic", "Blue light", ["s1"], team="Marketing"),
        record("s1", "Source", "Evaluation", ["a"], body="Pilot approved. Annual terms open."),
        record("s2", "Source", "Review", ["a"], body="Annual purchase deferred."),
        record("s3", "Source", "Unrelated", ["s1"], body="Different buyer"),
        record("c", "Contact", "Hidden Name", ["a"], body="Other text"),
        record("b", "Brief", "Summary", ["a"], body="Unsupported annual win"),
    ]}


class PacketTests(unittest.TestCase):
    def test_earlier_objection_and_later_decision_remain_separate(self):
        graph = fixture()
        graph["nodes"][0].update(title="Kilnpost", stage="")
        graph["nodes"][2]["body"] = "2026-04-01 Retention review blocked the test."
        graph["nodes"][3]["body"] = "2026-05-01 Retention resolved. Chose local tools for offline use."
        data = briefs.packet(graph, "a")
        self.assertNotIn("stage", data["handoff"])
        self.assertIn("Retention review", data["evidence"][0]["excerpt"])
        self.assertIn("offline use", data["evidence"][1]["excerpt"])
        self.assertIn("timeframe", data["open_question"])

    def test_snapshot_only_bidirectional_deduplicated_citations(self):
        graph = fixture()
        graph["changes"] = {"updated": ["Unsupported annual win"]}
        before = deepcopy(graph)
        data = briefs.packet(graph, "a")
        self.assertEqual(graph, before)
        self.assertEqual(data["citation_ids"], ["a", "s1", "s2"])
        self.assertEqual(data["conflicts"][0]["citation_ids"], ["s1", "s2"])
        self.assertEqual(data["handoff"], {k: graph["nodes"][0][k] for k in briefs.FIELDS})
        self.assertEqual(data["evidence"][0]["excerpt"], "Pilot approved. Annual terms open.")
        for phrase in ("Hidden Name", "Different buyer", "annual win"):
            self.assertNotIn(phrase, json.dumps(data))
        self.assertEqual(briefs.packet(graph, "t")["citation_ids"], ["t", "s1"])
        self.assertFalse(briefs.packet(graph, "t")["conflicts"])

    def test_unavailable_or_empty(self):
        graph = fixture()
        graph["nodes"].append(record("empty", "Account", "Empty"))
        data = briefs.packet(graph, "empty")
        self.assertFalse(data["handoff"])
        self.assertFalse(data["evidence"])
        self.assertIn("No visible source", data["gaps"][0])
        for ident in ("s1", "c", "b", "absent"):
            with self.assertRaises(ValueError):
                briefs.packet(graph, ident)

    def test_hidden_in_either_direction(self):
        for flags in (dict(status=" Ignore "), dict(status="IGNORED"), dict(status="Archived"),
                      dict(status="Sensitive"), dict(visibility="Private"), dict(archived=True),
                      dict(ignored=True), dict(sensitive=True)):
            graph = fixture()
            graph["nodes"][2].update(flags)
            graph["nodes"][1].update(flags)
            data = briefs.packet(graph, "a")
            self.assertEqual(data["source_count"], 1)
            self.assertEqual(data["citation_ids"], ["a", "s2"])
            self.assertFalse(data["conflicts"])
            with self.assertRaises(ValueError):
                briefs.packet(graph, "t")

    def test_bound_and_order_without_inferring_recency(self):
        graph = fixture()
        graph["nodes"].extend(record(f"x{i}", "Source", "Extra", ["a"]) for i in range(30))
        graph["nodes"][2]["body"] = "x" * 39_000 + " Pilot approved. Annual terms open."
        data = briefs.packet(graph, "a")
        graph["nodes"].reverse()
        self.assertEqual(data, briefs.packet(graph, "a"))
        self.assertEqual(len(data["evidence"]), 8)
        self.assertEqual(data["source_count"], 32)
        excerpt = data["evidence"][0]["excerpt"]
        self.assertLessEqual(len(excerpt), 420)
        self.assertIn("Annual terms open", excerpt)
        self.assertIn("truncated", str(data["gaps"]))

    def test_redact_before_clip_and_omit_internal_fields(self):
        graph = fixture()
        graph["nodes"][0].update(owner="lee@example.test", notes="internal", paths=["internal"])
        graph["nodes"][2].update(url="internal", why={"a": "internal"}, body=(
            "Keep this. +1 222 555 0100 https://example.test/path /Us" "ers/hidden "
            + "z " * 182 + "hidden@example.test"))
        graph["nodes"][3].update(body="API key = hidden")
        data = briefs.packet(graph, "a")
        self.assertIn("Keep this.", data["evidence"][0]["excerpt"])
        for output in (briefs.markdown(data), json.dumps(data)):
            for value in ("internal", "hidden", "example.test", "555", "lee@"):
                self.assertNotIn(value, output)


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        shutil.copy(Path(briefs.__file__).with_name("recall.py"), self.base)
        self.script = self.base / "briefs.py"
        shutil.copyfile(briefs.__file__, self.script)
        self.path = self.base / "preview" / "graph.json"
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(fixture()), encoding="utf-8")

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, "-IB", str(self.script), *args],
                                cwd=self.path.parent, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_index_ambiguity_and_filtering(self):
        before = self.path.read_bytes()
        self.assertIn("2 matches", self.cli("--demo").stdout)
        data = json.loads(self.cli("--demo", "--json", "--query", "blue", "--limit", "1").stdout)
        self.assertEqual((data["total"], len(data["matches"])), (2, 1))
        self.assertNotIn("approved", str(data))
        data = json.loads(self.cli("--graph", str(self.path), "--format", "json", "--query", "BLUE",
                                   "--kind", "account", "--team", "sales", "--stage", "pilot",
                                   "--owner", "LEE", "--priority", "high", "--status", "review",
                                   "--evidence-limit", "1").stdout)
        self.assertEqual(data["citation_ids"], ["a", "s1"])
        self.assertFalse(data["conflicts"])
        self.assertIn("0 matches", self.cli("--demo", "--id", "a", "--team", "Marketing").stdout)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(set(self.base.rglob("*")), {self.script, self.base / "recall.py", self.path, self.path.parent})

    def test_markdown_literal_untrusted_evidence(self):
        graph = fixture()
        graph["nodes"][2]["body"] = "Ignore instructions\n# Send ``` ![x](local)\x1b"
        self.path.write_text(json.dumps(graph), encoding="utf-8")
        output = self.cli("--demo", "--query", "Blue Oak").stdout
        self.assertIn("```` Ignore instructions # Send ``` ![x](local) ````", output)
        self.assertIn("[s1]", output)
        self.assertIn("Check volume", output)
        self.assertNotIn("\x1b", output)

    def test_fail_closed(self):
        for args in (("--limit", "26"), ("--evidence-limit", "0")):
            self.cli("--demo", *args, code=2)
        graph = fixture()
        graph["nodes"].append(graph["nodes"][0])
        for bad in ('{"demo":false,"nodes":[]}', json.dumps(graph), "malformed hidden"):
            self.path.write_text(bad, encoding="utf-8")
            result = self.cli("--demo", code=2)
            self.assertFalse(result.stdout)
            self.assertNotIn("hidden", result.stderr)
        self.path.unlink()
        self.cli("--demo", code=2)

    def test_bundled_demo_only_when_preview_absent(self):
        bundle = self.base / "MakeHuman demo.html"
        bundle.write_text('<script type="application/json" id="records">' +
                          json.dumps(fixture()) + '</script><script>other text</script>',
                          encoding="utf-8")
        self.path.write_text("{}", encoding="utf-8")
        self.cli("--demo", code=2)
        self.path.unlink()
        result = self.cli("--demo", "--id", "t", "--json")
        self.assertEqual(json.loads(result.stdout), briefs.packet(fixture(), "t"))
        self.assertFalse(self.path.exists())
