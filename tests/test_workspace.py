"""End-to-end checks on isolated workspaces. All people and evidence are fictional."""
from datetime import date, timedelta
import os
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

import briefs
import home
import kit
import workspace
from test_notion import Server


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name) / "company"
        paths = patch.multiple(kit, PRIVATE=self.folder, PREVIEW=Path(root.name) / "fiction")
        paths.start()
        self.addCleanup(paths.stop)
        kit.setup("Team")
        inbox = self.folder / "inbox"
        (inbox / "contacts.csv").write_text(
            "email,company,Account Owner,Account Stage,Contact Team\n"
            "lee@oak.example,Blue Oak,Robin,Pilot,Support\n")
        self.file = inbox / "sources" / "calls.csv"
        self.file.write_text("id,title,content,team,due,priority\n1,Trial,Blue Oak needs privacy,Ops,2032-01-01,High\n")

    def graph(self):
        return kit.load(self.folder / "graph.json")

    def row(self, kind):
        return next(n for n in self.graph()["nodes"] if n["kind"] == kind)

    def request(self):
        return dict(id=self.row("Source")["id"], version=self.graph()["generated"],
                    fields=dict.fromkeys(workspace.FIELDS, "") | dict(
                        verified_by="Kim", verified_on=date.today().isoformat(),
                        team="Support", owner="Sam", next_step="Check scope"))

    def test_csv_and_generated_surfaces(self):
        kit.run("run")
        self.assertEqual(self.row("Account")["owner"], "Robin")
        self.assertEqual(self.row("Account")["stage"], "Pilot")
        self.assertEqual(self.row("Contact")["team"], "Support")
        self.assertEqual(self.row("Source")["priority"], "High")
        self.assertEqual(self.row("Source")["due"], "2032-01-01")
        self.assertNotIn("2032",self.row("Source")["body"])
        self.assertEqual(self.graph()["home"]["timeline"], [])
        for file in ("workspace.html","map.html","vault/Workspace.html","vault/Context Map.html"):
            text = (self.folder / file).read_text(encoding="utf-8")
            self.assertIn("Blue Oak", text)
            self.assertNotIn("__DATA__", text)
        self.assertIn("Open team workspace", (self.folder / "vault/.obsidian/plugins/context-kit/main.js").read_text())

    def test_local_check_survives_refresh_but_not_changed_source(self):
        kit.run("run")
        worker = kit.worker()
        req = self.request()
        refreshed = self.graph()["updated"]
        worker.edit(req)
        self.assertEqual(self.graph()["updated"], refreshed)
        with self.assertRaisesRegex(ValueError,"Reload"):
            worker.edit(req)
        worker.tick("refresh")
        self.assertEqual(self.row("Source")["review_state"], "Checked")
        self.file.write_text(self.file.read_text().replace("needs privacy","needs privacy and a pilot"))
        worker.tick("refresh")
        self.assertEqual(self.row("Source")["owner"], "Sam")
        self.assertEqual(self.row("Source")["review_state"], "Changed")
        self.assertEqual(self.graph()["home"]["checked"], 0)

    def test_first_sync_seeds_assignments_then_respects_empty_remote(self):
        kit.run("run")
        kit.worker().edit(self.request())
        server = Server()
        with patch.object(kit.notion,"_api",side_effect=server), patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())):
            kit.run("sync",True,approved=kit.approval_state())
            page = next(p for p in server.pages.values() if kit.notion._read(p,"Name")=="Trial")
            self.assertEqual(kit.notion._read(page,"Owner"),"Sam")
            page["properties"]["Owner"] = {"rich_text":[]}
            page["properties"]["Team"] = {"select":{"name":"Marketing"}}
            page["properties"]["Notes"] = {"rich_text":kit.notion._text("Internal opinion")}
            server.writes.clear()
            kit.run("pull")
            self.assertFalse(server.writes)
            self.assertEqual(self.row("Source")["owner"], "")
            self.assertEqual(self.row("Source")["team"], "Marketing")
            packet = briefs.packet(self.graph(),self.row("Account")["id"])
            self.assertNotIn("Internal opinion",str(packet))
            self.assertEqual(packet["evidence"][0]["check"],"Checked")
            with self.assertRaisesRegex(ValueError,"connected"):
                kit.worker().edit(self.request())

    def test_approval_and_invalid_source_abort_before_writes(self):
        kit.run("run")
        stamp = kit.approval_state()
        self.file.write_text(self.file.read_text().replace("2032-01-01","2032-19-10"))
        with patch.object(kit.notion,"_api",side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError,"changed after preview"):
                kit.run("sync",True,approved=stamp)
            kit.run("run")
            self.assertIn("calls.csv row 2",self.graph()["issues"][0])
            with self.assertRaisesRegex(ValueError,"import warnings"):
                kit.run("sync",True)

    def test_invalid_assignment_and_routing(self):
        kit.run("run")
        req = self.request()
        for patch_fields in (dict(verified_by=""),dict(due="bad"),dict(stage="two,three"),
                             dict(verified_on="9999-12-31"),dict(status="Done")):
            with self.assertRaises(ValueError):
                kit.worker().edit(dict(req,fields=req["fields"]|patch_fields))
        with self.assertRaises(ValueError):
            workspace.options(dict(review_days=12,workspace={"routing":{"Account":"Unknown"}}))
        self.assertFalse((self.folder/"assignments.json").exists())

    def test_home_order_expiry_dates_and_decision_scope(self):
        tasks = [kit.node("Task",str(i),str(i),"do") | {"due":due,"priority":priority}
                 for i,(due,priority) in enumerate([("","High"),("2026-01-01","Low"),("2026-01-01","High")])]
        tasks.append(kit.node("Task","closed","Closed","do",status="Done"))
        rows = [kit.node("Account",i,i,"") for i in ("a","b")]
        rows += [kit.node("Brief","sales-a","A",""),kit.node("Source","memo","Decision",
                 "2020-01-01 approved playbook\n9999-01-01 planned\n2020-02-31 impossible",["a","b"])]
        p = home.plan(tasks+rows,{})
        self.assertEqual([n["id"] for n in p["today"]],["2","1","0"])
        self.assertEqual([d["date"] for d in p["timeline"]],["2020-01-01"])
        self.assertFalse(p["sales"][0]["decision"])
        old = (date.today()-timedelta(days=31)).isoformat()
        self.assertEqual(workspace.review_state(dict(verified_by="Kim",verified_on=old),30),"Expired")

    def test_blank_start_opens_offline_demo(self):
        with patch.object(kit,"PRIVATE",self.folder/"new"),patch("builtins.input",return_value=""), \
             patch.object(kit.webbrowser,"open") as browser,patch.object(kit,"worker",side_effect=AssertionError):
            self.assertFalse(kit.wizard())
            browser.assert_called_once_with((kit.ROOT/"MakeHuman workspace.html").as_uri())


    def test_custom_teams_seed_columns_views_and_home_once(self):
        cfg = kit.load(self.folder / "settings.json")
        cfg["workspace"].update(teams=["Customer research","Ops"],routing={"Account":"Customer research"})
        kit.save(self.folder / "settings.json",json.dumps(cfg))
        server = Server()
        with patch.object(kit.notion,"_api",side_effect=server), patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())):
            kit.run("sync",True)
            state=kit.load(self.folder/"notion.json")
            self.assertIn("view_team-Customer research",state)
            self.assertEqual(self.row("Account")["team"],"Customer research")
            self.assertEqual(server.schema["Team"]["select"]["options"][0]["name"],"Customer research")
            self.assertTrue(any(v["name"]=="Customer research" for v in server.views))
            self.assertIn(kit.notion.view_url(state,"team-Customer research"),str(server.blocks))
            server.writes.clear()
            kit.run("sync",True)
            self.assertFalse(server.writes)

    def test_local_task_can_close_and_reopen(self):
        kit.run("run")
        worker = kit.worker()
        task = self.row("Task")
        for status in ("Done","In progress"):
            worker.edit(dict(self.request(),id=task["id"],task_status=status))
            worker.tick("refresh")
            self.assertEqual(self.row("Task")["status"],status)
            self.assertEqual(self.graph()["home"]["tasks"],int(status!="Done"))
        with self.assertRaisesRegex(ValueError,"Only tasks"):
            worker.edit(dict(self.request(),task_status="Done"))
