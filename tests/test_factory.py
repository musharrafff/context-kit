"""The Requests board: created once, never overwritten, and only as wide as its page."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import factory
import home
import notion
from tests.test_notion import Server

ROOT = Path(factory.__file__).resolve().parent
CFG = {"factories": {"enabled": ["call-prep"], "level": ""}}


class FactoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.server = Server()
        for p in (patch.object(notion, "_api", side_effect=self.server),
                  patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4()), NOTION_TOKEN="token"), patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)
        self.pages = factory.load(ROOT / "factories", CFG)

    def sync(self, pages=None):
        nodes = [dict(id="a", title="Oak", kind="Account", body="Buyer", status="Open", links=[], url="")]
        page = lambda rows, changes, link: ("Home", home.blocks(home.plan(rows, {"company": "Company"}), link))
        notion.sync(nodes, self.folder, "Company", True, home=page,
                    extras=lambda state: factory.ensure(self.folder, state, "Company", self.pages if pages is None else pages))
        return json.dumps([b for _, b in next(iter(self.server.blocks.values()))])

    def test_ready_after_the_first_sync(self):
        text = self.sync()
        self.assertIn("Ask for a job", text)
        requests, jobs = self.server.board("Requests"), self.server.board("Job instructions")
        self.assertIn(requests["url"], text)
        self.assertEqual({requests["parent"], jobs["parent"]}, {notion._state(self.folder)["parent"]})
        self.assertEqual([o["name"] for o in requests["schema"]["Status"]["select"]["options"]], list(factory.STATUSES))
        self.assertEqual(requests["schema"]["Customer"]["relation"]["data_source_id"], "source")
        rows = self.server.rows[jobs["id"]]
        self.assertEqual([r["properties"]["Type"]["select"]["name"] for r in rows], ["Routine", "Instructions", "Test cases", "Template"])
        routine = json.dumps(rows[0]["children"])
        for url in (requests["url"], jobs["url"], "https://example.org/db"):
            self.assertIn(url, routine)
        self.assertNotIn("{", "".join(t["text"]["content"] for b in rows[0]["children"] for t in b[b["type"]]["rich_text"]))
        self.assertEqual(self.server.rows[requests["id"]], [])  # No made-up request in a real workspace.

    def test_requests_open_as_a_board_by_status(self):
        self.sync()
        self.sync()
        boards = [v for v in self.server.views if v["type"] == "board"]
        self.assertEqual(len(boards), 1)
        self.assertEqual(boards[0]["configuration"]["group_by"]["property_id"], "id-Status")

    def test_edits_and_removals_are_left_alone(self):
        self.sync()
        quiet = len(self.server.writes)
        jobs = self.server.rows[self.server.board("Job instructions")["id"]]
        jobs[1]["properties"]["Name"] = {"title": notion._text("Call prep, version 4")}
        del jobs[3]
        self.sync()
        self.assertEqual(len(self.server.writes), quiet)
        self.server.board("Requests")["in_trash"] = True
        self.assertNotIn("Ask for a job", self.sync())
        self.assertEqual(len(self.server.boards), 2)

    def test_interrupted_setup_continues_without_doubles(self):
        lost = []

        def drop(method, path, body):
            if method == "POST" and path == "pages" and body["parent"].get("data_source_id") in self.server.boards and not lost:
                # Notion saved the page, but the answer never arrived.
                lost.append(self.server.rows[body["parent"]["data_source_id"]].append(dict(deepcopy(body), id="late")))
                return True
        self.server.broken = drop
        self.assertNotIn("Ask for a job", self.sync())  # The records still arrived.
        self.assertEqual(len(self.server.pages), 1)
        self.assertIn("Ask for a job", self.sync())
        self.assertEqual(len(self.server.rows[self.server.board("Job instructions")["id"]]), 4)
        self.assertEqual(len(self.server.boards), 2)

    def test_a_new_job_joins_the_same_board(self):
        self.sync()
        mine = self.folder / "factories"
        mine.mkdir()
        for p in (ROOT / "factories").glob("*.md"):
            (mine / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        (mine / "campaign-brief.md").write_text("# Campaign brief\n\nOne page.\n\n## Steps\n\n1. Read.\n", encoding="utf-8")
        self.sync(factory.load(mine, {"factories": {"enabled": ["call-prep", "campaign-brief"]}}))
        self.assertEqual([o["name"] for o in self.server.board("Requests")["schema"]["Job"]["select"]["options"]], ["Call prep", "Campaign brief"])
        self.assertEqual(len(self.server.rows[self.server.board("Job instructions")["id"]]), 5)

    def test_off_without_the_setting(self):
        self.assertEqual(factory.load(ROOT / "factories", {}), [])
        self.assertNotIn("Ask for a job", self.sync([]))
        self.assertEqual(self.server.boards, {})

    def test_settings_and_files_are_checked(self):
        for bad in ({"enabled": "call-prep"}, {"enabled": ["../x"]}, {"enabled": ["run"]}, {"other": 1}, {"enabled": ["a", "a"]}):
            with self.assertRaises(ValueError):
                factory.options({"factories": bad})
        with self.assertRaisesRegex(ValueError, "Missing job page"):
            factory.load(ROOT / "factories", {"factories": {"enabled": ["nothing"]}})

    def test_the_routine_uses_the_boards_own_words(self):
        # An agent follows this text literally, so every status and column it names has to exist.
        text = (ROOT / "factories" / "run.md").read_text(encoding="utf-8")
        for word in (*factory.STATUSES, *factory.STAGES, "Picked up", "Agent note", "Feedback", "Instructions used"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
