"""Levels, verification history, agent intake and background updates. Everything is fictional."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import date
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

import access
import intake
import intelligence
import kit
import mcp_server
import schedule
import verify
from test_notion import Server

SECRET = "Zephyr"


class Workspace(unittest.TestCase):
    """A small fictional Notion with one Server per database."""
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name) / "company"
        self.bases, self.parents = [], {}
        self.side = Server()  # Holds the Requests boards, which belong to no level by themselves.
        for p in (patch.multiple(kit, PRIVATE=self.folder, PREVIEW=Path(root.name) / "fiction"),
                  patch.object(kit.notion, "_api", side_effect=self.api),
                  patch.dict(os.environ, CONTEXT_KIT_MODEL="")):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("NOTION_PARENT_ID", None)
        out = redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        kit.setup("Team")
        inbox = self.folder / "inbox"
        (inbox / "contacts.csv").write_text("email,name,company\nlee@oak.example,Lee,Blue Oak\nkai@fir.example,Kai,Red Fir\n")
        (inbox / "call.md").write_text("# Oak call\n\n2026-01-03 Blue Oak and lee@oak.example asked about pricing\n")
        (inbox / "Leadership").mkdir()
        (inbox / "Leadership" / "deal.md").write_text(f"# {SECRET} terms\n\n2026-01-04 Blue Oak approved {SECRET} pricing\n")
        (inbox / "faq.md").write_text("# FAQ\nAccess: everyone\n\nPricing is public\n")

    def api(self, method, endpoint, body=None):
        path = endpoint.partition("?")[0].split("/")
        def to(i, end):
            out = self.bases[i](method, end, body)
            return {"results": [p for p in out["results"] if not p.get("in_trash")]} if "query" in end else out
        ours = endpoint == "databases" and "Sync stamp" in body["initial_data_source"]["properties"]
        sent = body if isinstance(body, dict) else {}
        ident = sent.get("parent", {}).get("data_source_id") or sent.get("data_source_id") or path[-1 if len(path) < 2 else 1]
        if (endpoint == "databases" and not ours) or ident in self.side.boards:
            return self.side(method, endpoint, body)
        if endpoint == "databases":
            self.bases.append(Server())
            i = len(self.bases) - 1
            self.bases[i](method, endpoint, body)
            return {"id": f"db{i}", "url": f"https://example.org/db{i}", "data_sources": [{"id": f"source{i}"}]}
        if path[0] == "data_sources":
            i = int(path[1].removeprefix("source"))
            return to(i, endpoint.replace(path[1], "source", 1))
        if path[0] == "file_uploads":
            return to(0, endpoint)
        if endpoint == "views":
            return to(int(body["data_source_id"].removeprefix("source")), endpoint)
        if endpoint == "pages":
            parent = body["parent"]
            if parent["type"] == "data_source_id":
                i = int(parent["data_source_id"].removeprefix("source"))
                body = dict(body, parent=dict(parent, data_source_id="source"))
                return self.bases[i](method, endpoint, body)
            return to(len(self.bases) - 1, endpoint)
        for i, s in enumerate(self.bases):
            if path[1] in s.pages:
                if body and body.get("in_trash"):
                    s.pages[path[1]]["in_trash"] = True
                return to(i, endpoint)
            if path[1] in s.homes or any(x == path[1] for b in s.blocks.values() for x, _ in b):
                return to(i, endpoint)
        if path[0] == "pages":
            above = self.parents.get(path[1])
            return {"id": path[1], "parent": {"type": "page_id", "page_id": above} if above else {"type": "workspace"}}
        return {"results": []}

    def graph(self, level=None):
        return kit.load((self.folder / "shared" / access.slug(level) if level else self.folder) / "graph.json")

    def row(self, title, level=None):
        return next(n for n in self.graph(level)["nodes"] if n["title"] == title)

    def page(self, base, title):
        return next(p for p in self.bases[base].pages.values()
                    if kit.notion._read(p, "Name") == title and not p.get("in_trash"))


class AccessTests(Workspace):
    def test_copies_never_contain_or_count_restricted_evidence(self):
        kit.run("run")
        kit.share(self.folder, kit.load(self.folder / "settings.json"), False)
        self.assertEqual(self.row("Zephyr terms")["access"], "Leadership")
        for level in ("Everyone", "Team"):
            for p in (self.folder / "shared" / access.slug(level)).rglob("*"):
                if p.is_file():
                    text = p.read_text(encoding="utf-8")
                    self.assertNotIn(SECRET, text, p)
                    self.assertNotIn(self.row("Zephyr terms")["id"], text, p)
                    self.assertNotIn(str(self.folder), text, p)
        self.assertIn("2 matching", self.row("Pricing and budget", "Team")["body"])
        self.assertIn("3 matching", self.row("Pricing and budget", "Leadership")["body"])
        self.assertEqual([n["title"] for n in self.graph("Everyone")["nodes"] if n["kind"] in access.EVIDENCE], ["FAQ"])
        self.assertNotIn("Access:", self.row("FAQ")["body"])

    def test_restricting_a_company_pulls_its_people_and_notes_out(self):
        cfg = kit.load(self.folder / "settings.json")
        cfg["access"]["rules"] = [dict(level="Leadership", kind="Account", match=["Blue Oak"])]
        kit.save(self.folder / "settings.json", json.dumps(cfg))
        kit.run("run")
        kit.share(self.folder, cfg, False)
        text = (self.folder / "shared/team/map.html").read_text(encoding="utf-8")
        for word in ("Blue Oak", "lee@oak.example", "Oak call"):
            self.assertNotIn(word, text)
        self.assertIn("Red Fir", text)

    def test_refresh_updates_existing_copies(self):
        kit.run("run")
        kit.share(self.folder, kit.load(self.folder / "settings.json"), False)
        (self.folder / "inbox" / "call.md").rename(self.folder / "inbox" / "Leadership" / "call.md")
        kit.run("run")
        self.assertFalse([n for n in json.loads((self.folder / "shared/team/graph.json").read_text())["nodes"] if "Oak call" in n["title"] + n["body"]])

    def test_unknown_level_is_reported_and_locked_down(self):
        (self.folder / "inbox" / "odd.md").write_text("Access: Partners\n\nOdd note\n")
        kit.run("run")
        self.assertIn("Partners", self.graph()["issues"][0])
        self.assertEqual(self.row("odd")["access"], "Leadership")

    def test_settings_are_checked(self):
        for bad in (dict(levels=[]), dict(levels=["A", "a"]), dict(default="Nobody"), dict(rules=[dict(level="Team")]),
                    dict(rules=[dict(level="X", kind="Source")]), dict(extra=1)):
            with self.assertRaises(ValueError):
                access.options({"access": bad})

    def test_people_and_checklist(self):
        cfg = kit.load(self.folder / "settings.json")
        access.grant(self.folder, cfg, "kim@team.example", "team")
        access.grant(self.folder, cfg, "Kim@team.example", "Leadership")
        self.assertEqual(access.people(self.folder), {"kim@team.example": "Leadership"})
        self.assertIn("People: kim@team.example", access.checklist(self.folder, cfg, []))
        access.grant(self.folder, cfg, "kim@team.example", None)
        with self.assertRaises(ValueError):
            access.grant(self.folder, cfg, "kim@team.example", "Owner")
        self.assertEqual(len((self.folder / "access-log.jsonl").read_text().splitlines()), 3)

    def connect(self):
        with patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())):
            kit.run("sync", True)
        kit.run("sync", True, level="Team", level_parent=str(uuid.uuid4()))

    def test_level_database_mirrors_both_ways(self):
        self.connect()
        team = self.bases[1]
        self.assertNotIn(SECRET, json.dumps(list(team.pages.values())) + json.dumps(list(team.blocks.values())))
        # Each page shows its own map, and the Team one holds nothing restricted.
        shown = [[self.bases[0].files[b["embed"]["file_upload"]["id"]] for blocks in s.blocks.values() for _, b in blocks
                  if b["type"] == "embed"] for s in self.bases]
        self.assertEqual([1, 1], [len(s) for s in shown])
        self.assertIn(SECRET, shown[0][0])
        self.assertNotIn(SECRET, shown[1][0])
        # Nor does any other file people at that level receive, after notes in the full page name it too.
        self.page(0, "Oak call")["properties"]["Notes"] = {"rich_text": kit.notion._text(SECRET + " is next")}
        kit.run("sync", True)
        copy = self.folder / "shared" / "team"
        self.assertEqual([], [p.name for p in copy.rglob("*") if p.is_file() and SECRET in p.read_text()])
        self.assertNotIn(SECRET, json.dumps(list(self.bases[1].pages.values())))
        self.assertFalse([1 for s in self.bases[1].blocks.values() for _, b in s if b["type"] == "embed"
                          and SECRET in self.bases[0].files[b["embed"]["file_upload"]["id"]]])
        self.assertIn("Oak call", shown[1][0])
        self.assertIn(self.page(1, "Oak call")["url"], shown[1][0])
        self.assertNotIn(str(self.folder), shown[0][0])
        set_text = lambda page, col, v: page["properties"].update({col: {"rich_text": kit.notion._text(v)}})
        set_text(self.page(1, "Oak call"), "Owner", "Sam")
        set_text(self.page(0, "Blue Oak"), "Owner", "Robin")
        own = {"id": str(uuid.uuid4()), "url": "https://example.org/n", "properties": deepcopy(self.page(1, "FAQ")["properties"])}
        for col, v in (("Name", {"title": kit.notion._text("Fresh note")}), ("Key", {"rich_text": []}),
                       ("Sync stamp", {"rich_text": []}), ("Access", {"select": None})):
            own["properties"][col] = v
        team.pages[own["id"]] = own
        for s in self.bases:
            s.writes.clear()
        kit.run("pull")
        self.assertFalse(self.bases[0].writes + team.writes)
        self.assertEqual(self.row("Oak call")["owner"], "Sam")
        self.assertEqual(self.row("Fresh note")["access"], "Team")
        kit.run("sync", True)
        read = lambda base, title: kit.notion._read(self.page(base, title), "Owner")
        self.assertEqual(read(0, "Oak call"), "Sam")
        self.assertEqual(read(1, "Blue Oak"), "Robin")
        for s in self.bases:
            s.writes.clear()
        kit.run("sync", True)
        self.assertFalse(self.bases[0].writes + team.writes)

    def test_requests_board_sits_beside_the_level_it_serves(self):
        kit.setup("Team")
        settings = kit.load(self.folder / "settings.json")
        settings["factories"]["level"] = "Team"
        kit.save(self.folder / "settings.json", json.dumps(settings))
        self.connect()
        parent = kit.load(self.folder / "notion-levels" / "team" / "notion.json")["parent"]
        self.assertEqual([b["parent"] for b in self.side.boards.values()], [parent, parent])
        self.assertNotIn(SECRET, json.dumps([self.side.boards, self.side.rows]))
        # Agents are pointed at the Team records only.
        text = json.dumps(self.side.rows)
        self.assertIn("https://example.org/db1", text)
        self.assertNotIn("https://example.org/db0", text)
        shown = [json.dumps(list(s.blocks.values())) for s in self.bases]
        self.assertEqual(["Ask for a job" in s for s in shown], [False, True])

    def test_newly_restricted_record_leaves_the_level_database(self):
        self.connect()
        page = self.page(1, "Oak call")
        self.page(0, "Oak call")["properties"]["Access"] = {"select": {"name": "Leadership"}}
        kit.run("sync", True)
        self.assertTrue(page["in_trash"])
        self.assertEqual(kit.notion._read(page, "Context"), "")
        self.assertFalse([n for n in json.loads((self.folder / "shared/team/graph.json").read_text())["nodes"] if "Oak call" in n["title"] + n["body"]])

    def test_nested_pages_and_missing_main_are_refused(self):
        kit.run("run")
        with self.assertRaisesRegex(ValueError, "full workspace first"):
            kit.run("sync", True, level="Team", level_parent=str(uuid.uuid4()))
        main, team = str(uuid.uuid4()), str(uuid.uuid4())
        with patch.dict(os.environ, NOTION_PARENT_ID=main):
            kit.run("sync", True)
        self.parents[main] = team
        for page in (main, team):
            with self.assertRaisesRegex(ValueError, "separate"):
                kit.run("sync", True, level="Team", level_parent=page)
        self.assertEqual(len(self.bases), 1)


class VerificationTests(Workspace):
    def check(self, **values):
        graph = self.graph()
        kit.worker().actions["check"](dict(id=self.row("Oak call")["id"], version=graph["generated"], **values))

    def test_history_states_and_tampering(self):
        kit.run("run")
        self.assertEqual(verify.read(self.folder), [])
        self.check(result="Verified", by="Kim", note="Read the recording")
        kit.run("run")
        n = self.row("Oak call")
        self.assertEqual((n["review_state"], n["verified_by"], len(n["history"])), ("Checked", "Kim", 1))
        self.check(result="Disputed", by="Lee", note="Wrong month")
        kit.run("run")
        self.assertEqual(self.row("Oak call")["review_state"], "Disputed")
        self.check(result="Verified", by="Lee")
        path = self.folder / "inbox" / "call.md"
        path.write_text(path.read_text() + "They also asked about privacy\n")
        kit.run("run")
        self.assertEqual(self.row("Oak call")["review_state"], "Changed")
        self.assertEqual([e["result"] for e in self.row("Oak call")["history"]], ["Verified", "Disputed", "Verified"])
        self.assertIsNone(verify.intact(verify.read(self.folder)))
        log = self.folder / verify.LOG
        log.write_text(log.read_text().replace("Wrong month", "Right month"))
        self.assertEqual(verify.intact(verify.read(self.folder)), 2)

    def test_rejects_unnamed_or_unexplained_checks(self):
        kit.run("run")
        for bad in (dict(result="Verified", by=" "), dict(result="Disputed", by="Kim"), dict(result="True", by="Kim")):
            with self.assertRaises(ValueError):
                self.check(**bad)
        self.assertEqual(verify.read(self.folder), [])

    def test_notion_checks_are_logged_and_history_is_written_back(self):
        with patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())):
            kit.run("sync", True)
        page = self.page(0, "Oak call")
        page["properties"].update({"Verified by": {"rich_text": kit.notion._text("Kim")}, "Verified on": {"date": {"start": "2026-01-05"}}})
        kit.run("pull")
        self.assertEqual([(e["by"], e["source"]) for e in verify.read(self.folder)], [("Kim", "Notion + inbox")])
        self.check(result="Verified", by="Lee", note="Second look")
        kit.run("sync", True)
        self.assertEqual(kit.notion._read(page, "Verified by"), "Lee")
        self.assertIn("2026-01-05 Verified by Kim", kit.notion._read(page, kit.notion.HISTORY))
        page["properties"].update({"Verified by": {"rich_text": kit.notion._text("Ana")}, "Verified on": {"date": {"start": date.today().isoformat()}}})
        kit.run("pull")
        self.assertEqual(self.row("Oak call")["verified_by"], "Ana")
        self.bases[0].writes.clear()
        kit.run("sync", True)
        kit.run("sync", True)
        self.assertEqual(kit.notion._read(page, "Verified by"), "Ana")
        self.assertEqual(len(verify.read(self.folder)), 3)


class AgentTests(Workspace):
    def record(self, **values):
        return dict(kind="source", system="Slack", external_id="C1/9", title="Fir thread", text="Red Fir needs an SDK",
                    date="2026-01-06") | values

    def test_intake_waits_for_approval_and_updates_in_place(self):
        levels = access.DEFAULTS["levels"]
        kit.run("run")
        for bad in (dict(text="api_key: abc"), dict(date="6 Jan"), dict(system="../x\n"), dict(access="Boss"), dict(extra="1")):
            with self.assertRaises(ValueError):
                intake.stage(self.folder, self.record(**bad), levels)
        intake.stage(self.folder, self.record(), levels)
        kit.run("run")
        self.assertNotIn("Fir thread", str(self.graph()))
        cfg = kit.load(self.folder / "settings.json")
        intake.stage(self.folder, dict(kind="contact", system="hubspot", email="kai@fir.example", name="Other"), levels)
        self.assertEqual(intake.approve(self.folder, cfg), (1, ["kai@fir.example"]))
        kit.run("run")
        first = self.row("Fir thread")
        self.assertTrue(first["links"])
        intake.stage(self.folder, self.record(text="Red Fir chose us", access="leadership"), levels)
        intake.approve(self.folder, cfg)
        kit.run("run")
        self.assertEqual((self.row("Fir thread")["id"], self.row("Fir thread")["access"]), (first["id"], "Leadership"))

    def test_only_trusted_tools_skip_approval_on_refresh(self):
        cfg = kit.load(self.folder / "settings.json")
        cfg["update"]["trusted"] = ["slack"]
        kit.save(self.folder / "settings.json", json.dumps(cfg))
        for system in ("Slack", "Drive"):
            intake.stage(self.folder, self.record(system=system, title=system + " item"), cfg["access"]["levels"])
        kit.worker().update()
        text = str(self.graph())
        self.assertIn("Slack item", text)
        self.assertNotIn("Drive item", text)

    def test_suggested_connection_is_confirmed_by_a_person(self):
        kit.run("run")
        a, b = self.row("Oak call")["id"], self.row("Red Fir")["id"]
        rows = self.graph()["nodes"]
        with self.assertRaises(ValueError):
            intelligence.propose(self.folder, rows, "Relationship", "These two look related", [a, "missing"], "bot")
        ident = intelligence.propose(self.folder, rows, "Relationship", "Both teams budget per unit. Ask Kai.", [a, b], "Scout")
        kit.run("run")
        found = next(n for n in self.graph()["nodes"] if n["id"] == ident)
        self.assertIn("Suggested by Scout", found["body"])
        self.assertNotIn(b, self.row("Oak call")["links"])
        kit.worker().actions["suggestion"](dict(id=ident, version=self.graph()["generated"], accept=True, by="Kim"))
        kit.run("run")
        self.assertIn("Confirmed by Kim", self.row("Oak call")["why"][b])
        self.assertNotIn(ident, str(self.graph()))
        with self.assertRaisesRegex(ValueError, "already decided"):
            intelligence.propose(self.folder, rows, "Relationship", "Both teams budget per unit.", [b, a], "Scout")

    def test_mcp_session(self):
        kit.run("run")
        kit.share(self.folder, kit.load(self.folder / "settings.json"), False)
        ask = [dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18")), dict(method="notifications/initialized"),
               dict(id=2, method="tools/list"), dict(id=3, method="tools/call", params=dict(name="search", arguments=dict(query="pricing"))),
               dict(id=4, method="tools/call", params=dict(name="record", arguments=dict(key=self.row("Zephyr terms")["id"]))),
               dict(id=5, method="tools/call", params=dict(name="stage_record", arguments={})),
               dict(id=6, method="tools/call", params=dict(name="overview"))]
        bundle = self.folder / "shared" / "team"
        done = subprocess.run([sys.executable, str(bundle / "agent" / "mcp_server.py")], capture_output=True, text=True, timeout=20,
                              input="".join(json.dumps(dict(m, jsonrpc="2.0")) + "\n" for m in ask))
        self.assertEqual(done.stderr, "")
        out = {m["id"]: m["result"] for m in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(set(out), {1, 2, 3, 4, 5, 6})
        self.assertEqual(len(out[2]["tools"]), 6)
        self.assertNotIn(SECRET, done.stdout)
        self.assertTrue(out[4]["isError"] and out[5]["isError"])
        self.assertEqual(json.loads(out[6]["content"][0]["text"])["audience"], "Team")

    def test_mcp_intake_is_opt_in(self):
        kit.run("run")
        server = mcp_server.Server(self.folder / "graph.json", (self.folder, access.DEFAULTS["levels"]))
        self.assertEqual(server.call("stage_record", dict(record=self.record()))["waiting"], 1)
        self.assertIn("suggested", server.call("suggest_connection", dict(
            kind="Knowledge gap", keys=[self.row("Red Fir")["id"]], text="No call notes yet. Ask Kai for one.")))


class ScheduleTests(Workspace):
    def test_job_definitions(self):
        root = Path("/tmp/a folder's kit")
        job = plistlib.loads(schedule.plist(root))
        self.assertEqual(job["ProgramArguments"][1:], [str(root / "kit.py"), "tick"])
        self.assertEqual(job["StartInterval"], 3600)
        self.assertNotEqual(schedule.label(root), schedule.label())
        calls = []
        def fake(args, text=None, check=True):
            calls.append(text)
            return subprocess.CompletedProcess(args, 0, "1 2 3 4 5 keep me\n", "")
        with patch.object(schedule, "call", side_effect=fake):
            schedule._cron(root, True)
        self.assertIn("keep me\n17 * * * * cd ", calls[-1])

    def test_auto_saves_choices_and_only_publishes_when_told(self):
        args = argparse.Namespace(publish=False, trust="Slack, HubSpot")
        with patch.object(schedule, "install") as install, patch.object(schedule, "remove"), patch.object(schedule, "forget"):
            kit.auto("on", args)
            install.assert_called_once_with()
            self.assertEqual(kit.load(self.folder / "settings.json")["update"], {"publish": False, "trusted": ["Slack", "HubSpot"]})
            with patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())):
                kit.run("sync", True)
            self.bases[0].writes.clear()
            (self.folder / "inbox" / "new.md").write_text("Red Fir signed")
            kit.worker().update()
            self.assertFalse(self.bases[0].writes)
            with patch.object(schedule, "recall", return_value="saved"):
                kit.auto("on", argparse.Namespace(publish=True, trust=""))
            kit.worker().update()
            self.assertTrue(self.bases[0].writes)
            kit.auto("off", args)
            self.assertFalse(kit.load(self.folder / "settings.json")["update"]["publish"])

    def test_secret_never_reaches_arguments(self):
        seen = []
        token = "ntn" + "x" * 30
        def fake(args, text=None, check=True):
            seen.append(args)
            return subprocess.CompletedProcess(args, 0, token, "")
        with patch.object(schedule, "call", side_effect=fake):
            schedule.remember(token, self.folder.parent if not (self.folder.parent / "private").mkdir() else None)
        self.assertNotIn(token, str(seen))
        with self.assertRaises(ValueError):
            schedule.remember('x" -w other')


if __name__ == "__main__":
    unittest.main()
