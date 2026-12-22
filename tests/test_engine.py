from pathlib import Path
import json
import tempfile
from unittest import TestCase
from unittest.mock import patch
import kit
from engine import ROOT, build, ingest, key
from test_notion import Server
import os
import uuid


class KitTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.live = self.base/'private'
        ctx = patch.multiple(kit, PRIVATE=self.live, PREVIEW=self.base/"preview")
        ctx.start()
        self.addCleanup(ctx.stop)
        kit.setup("Team")
        self.inbox=self.live/"inbox"
        self.cfg=kit.load(self.live/"settings.json")

    def test_demo(self):
        kit.run("demo")
        demo=kit.load(kit.PREVIEW/"graph.json")
        self.assertEqual(len(demo["nodes"]),60)
        ids={n["id"] for n in demo["nodes"]}
        for n in demo["nodes"]:
            self.assertTrue(set(n["links"])<=ids)
        self.assertFalse((self.live/"graph.json").exists())

    def test_alias_dedup_and_drift(self):
        (self.inbox/"contacts.csv").write_text("First Name;Last Name;Email Address;Account Name\nAda;Ray;ada@team.example;Team\nAda;Ray;ADA@team.example;Team\n;;;Team\n")
        (self.inbox/"call.txt").write_text("ada@team.example. Asked about privacy. </script><img src=x>")
        kit.run("run")
        data=kit.load(self.live/"graph.json")
        self.assertFalse(data["demo"])
        contacts=[n for n in data["nodes"] if n["kind"]=="Contact"]
        self.assertEqual(len(contacts),1)
        self.assertEqual(contacts[0]["title"],"Ada Ray")
        source=next(n for n in data["nodes"] if n["kind"]=="Source")
        self.assertIn(contacts[0]["id"],source["links"])
        self.assertIn("row 4",(self.live/"report.md").read_text())
        self.assertNotIn("</script><img",(self.live/"map.html").read_text())
        with self.assertRaises(ValueError):
            kit.run("sync",True)
        (self.inbox/"call.txt").unlink()
        kit.run("run")
        self.assertFalse((self.live/"vault"/(source["id"]+".md")).exists())

    def test_config(self):
        (self.inbox/"doc.md").write_text("Custom phrase")
        self.cfg.update(enabled_agents=["sales"],topics={"Field work":["custom phrase"]})
        (self.live/"settings.json").write_text(json.dumps(self.cfg))
        (self.live/"agents"/"sales.md").write_text("My customized instructions")
        kit.run("run")
        self.assertIn("My customized",(self.live/"runbook.md").read_text())
        data=kit.load(self.live/"graph.json")
        self.assertEqual([n["kind"] for n in data["nodes"]],["Source","Topic","Brief"])

    def test_rerun_and_notes(self):
        source=self.inbox/"call.md"
        source.write_text("Buyer request")
        server=Server()
        with patch.object(kit.notion,"_api",side_effect=server),patch.dict(os.environ,NOTION_PARENT_ID=str(uuid.uuid4())):
            kit.run("sync",True)
            server.writes.clear()
            kit.run("sync",True)
            self.assertEqual(server.writes,[])
            page=next(iter(server.pages.values()))
            page["properties"]["Notes"]=kit.notion._prop("Notes","Privacy question")
            kit.run("pull")
            self.assertEqual(server.writes,[])
            nodes=kit.load(self.live/"graph.json")["nodes"]
            self.assertTrue(any(n["title"]=="Privacy and retention" for n in nodes))
            self.assertEqual(nodes[0]["body"].count("Privacy question"),1)
            kit.run("sync",True)
            self.assertEqual(kit.load(self.live/"graph.json")["nodes"][0]["body"].count("Privacy question"),1)

    def test_name_guard(self):
        with self.assertRaises(ValueError):
            kit.setup("Another")

    def test_link_reasons(self):
        (self.inbox/"contacts.csv").write_text("email,company\nada@team.example,Acme Corp\n")
        (self.inbox/"call.txt").write_text("ada@team.example discussed pricing with Acme Corp")
        kit.run("run")
        data = kit.load(self.live/"graph.json")
        source = next(n for n in data["nodes"] if n["kind"] == "Source")
        ids = {n["title"]: n["id"] for n in data["nodes"]}
        self.assertEqual(source["why"][ids["Acme Corp"]], "Mentions ada@team.example, a contact at Acme Corp")
        topic = next(n for n in data["nodes"] if n["title"] == "Pricing and budget")
        self.assertEqual(topic["why"][source["id"]], 'Mentions "pricing"')
        plan = data["home"]
        self.assertEqual(plan["sales"][0]["title"], "Acme Corp")
        self.assertIn("Acme Corp", (self.live/"home.md").read_text())
        self.assertIn("[[" + ids["Acme Corp"], (self.live/"vault"/"Home.md").read_text())

    def test_tune_and_crm(self):
        (self.inbox/"sources"/"deals.csv").write_text("Record ID,Subject,Summary\nabc,Trial,Data residency\n")
        with patch("builtins.input",side_effect=["1","45","","","","n","","","Residency","data residency",""]):
            kit.tune()
        kit.run("run")
        data=kit.load(self.live/"graph.json")
        self.assertTrue(any(n["title"]=="Residency" for n in data["nodes"]))
        self.assertFalse(any(n["id"]=="audit" for n in data["nodes"]))
        self.assertEqual(kit.load(self.live/"settings.previous.json"),self.cfg)

    def test_guided_setup_previews_before_any_upload(self):
        (self.inbox/"contacts.csv").write_text("email,company\nada@team.example,Acme Corp\n")
        (self.inbox/"call.md").write_text("# Acme call\n2026-12-01 ada@team.example approved a pilot.")
        server=Server()
        answers=["", "y", "n", "https://www.notion.so/Team-" + uuid.uuid4().hex, "yes"]
        with patch("builtins.input",side_effect=answers),patch.object(kit.webbrowser,"open"),\
             patch.object(kit,"getpass",return_value="ntn_test"),patch.object(kit.notion,"_api",side_effect=server),\
             patch.dict(os.environ,{},clear=False):
            os.environ.pop("NOTION_PARENT_ID",None);os.environ.pop("NOTION_TOKEN",None)
            self.assertTrue(kit.wizard())
            self.assertEqual(server.writes,[])
            self.assertTrue((self.live/"home.md").exists())
            kit.run("sync",True)
        state=kit.load(self.live/"notion.json")
        self.assertTrue(state["home"])
        self.assertEqual(1,len(server.homes))

    def test_guided_setup_can_stay_local(self):
        (self.inbox/"call.md").write_text("Notes")
        with patch("builtins.input",side_effect=["", "c", ""]),patch.object(kit.webbrowser,"open"),\
             patch.object(kit.notion,"_api",side_effect=AssertionError):
            self.assertFalse(kit.wizard())
        self.assertTrue((self.live/"map.html").exists())

    def test_doctor_gives_plain_fixes(self):
        checks=dict((m,ok) for ok,m in kit.doctor())
        self.assertIn("The inbox is empty. Add contacts.csv and call notes to private/inbox.",checks)
        (self.inbox/"notes.pdf").write_bytes(b"%PDF")
        self.assertTrue(any("need attention" in m and not ok for ok,m in kit.doctor()))

    def test_map_style_setting(self):
        cfg=kit.load(self.live/"settings.json")
        cfg["map_style"]="flow";kit.check(cfg,self.live/"agents")
        cfg["map_style"]="galaxy"
        with self.assertRaisesRegex(ValueError,"map_style"):
            kit.check(cfg,self.live/"agents")
