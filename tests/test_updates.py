import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import uuid

import intelligence
import kit
import updates
import workspace
from test_notion import Server


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/"private"
        location=patch.multiple(kit,PRIVATE=self.folder,PREVIEW=Path(tmp.name)/"preview")
        location.start()
        self.addCleanup(location.stop)
        env=patch.dict(os.environ,CONTEXT_KIT_MODEL="",NOTION_PARENT_ID=str(uuid.uuid4()))
        env.start()
        self.addCleanup(env.stop)
        kit.setup("Test")
        self.file=self.folder/"inbox"/"trial.md"
        self.file.write_text("Sample Labs asked about pricing")
        (self.folder/"inbox"/"contacts.csv").write_text("email,company\nada@labs.example,Sample Labs\n")
        self.worker=kit.worker()

    def graph(self):
        return kit.load(self.folder/"graph.json")

    def test_distinct_clocks_and_restart(self):
        with patch("time.time",return_value=1800000000) as clock:
            self.worker.tick()
            first=self.graph()
            self.assertEqual(first["updated"],first["reviewed"])
            self.assertTrue(any(n["status"]=="Suggested" for n in first["nodes"]))
            clock.return_value+=5*3600
            kit.worker().tick()
            self.assertEqual(self.graph(),first)
            self.file.write_text("Sample Labs approved a trial")
            clock.return_value+=3600
            kit.worker().tick()
            second=self.graph()
            self.assertNotEqual(second["updated"],first["updated"])
            self.assertFalse(any(n["status"]=="Suggested" for n in second["nodes"]))
            self.assertEqual(second["reviewed"],first["reviewed"])
            clock.return_value+=3600
            self.worker.tick("refresh")
            clock.return_value+=17*3600
            kit.worker().tick()
            self.assertNotEqual(self.graph()["reviewed"],first["reviewed"])
            self.assertEqual(self.worker.status()["review"],clock.return_value)
            self.assertEqual(self.worker.status()["next"]["review"],clock.return_value+86400)

    def test_review_only_and_config(self):
        self.worker.tick()
        cfg=kit.load(self.folder/"settings.json")
        cfg.update(refresh_hours=12,review_hours=48)
        updates.store(self.folder/"settings.json",cfg)
        state=self.worker.status()
        self.assertEqual(state["next"]["refresh"],state["refresh"]+43200)
        before=self.graph()["updated"]
        with patch.object(kit.notion,"pull",side_effect=AssertionError):
            self.worker.tick("review")
        self.assertEqual(before,self.graph()["updated"])
        with self.assertRaises(ValueError):
            updates.intervals({"refresh_hours":0})

    def test_notion_read_only_and_outage(self):
        server=Server()
        with patch.object(kit.notion,"_api",side_effect=server):
            kit.run("sync",True)
            server.writes.clear()
            first=next(iter(server.pages.values()))
            first["properties"]["Notes"]=kit.notion._prop("Notes","Team correction")
            self.worker.tick()
            self.assertFalse(server.writes)
            self.assertIn("Team correction",json.dumps(self.graph()))
        before=self.graph()
        last=self.worker.status()["refresh"]
        with patch.object(kit.notion,"pull",side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.worker.tick("refresh")
            self.worker.tick()
        self.assertEqual(before,self.graph())
        self.assertEqual(self.worker.status()["refresh"],last)
        self.assertIn("refresh_retry",self.worker.status())

    def test_review_citations(self):
        self.worker.tick()
        rows=[r for r in self.graph()["nodes"] if r["kind"]=="Source"]
        result=[{"kind":"Knowledge gap","ids":[rows[0]["id"]],"text":"Confirm term."},
                {"kind":"Knowledge gap","ids":["invented"],"text":"Invalid"}]
        with patch.dict(os.environ,CONTEXT_KIT_MODEL="local-test"),patch.object(intelligence,"ask",return_value=result):
            self.worker.tick("review")
        body=[n["body"] for n in self.graph()["nodes"] if n["status"]=="Suggested"]
        self.assertIn("AI draft\n\nConfirm term.",body)
        self.assertNotIn("AI draft\n\nInvalid",body)
        report=updates.read(self.folder/"review.json")
        self.assertEqual(report["model_seen"],{r["id"]:intelligence.digest(r) for r in rows})

    def test_ignored_sources_never_reach_model(self):
        rows=[kit.node("Source","skip","Internal","Unrelated",status="Ignored"),
              kit.node("Source","keep","Public","Pricing")]
        with patch.dict(os.environ,CONTEXT_KIT_MODEL="local-test"),patch.object(intelligence,"ask",return_value=[]) as ask:
            result=intelligence.review(rows,self.folder,{})
        self.assertEqual(list(ask.call_args.args[1]),["keep"])
        self.assertEqual(list(result["model_seen"]),["keep"])

    def test_overlap(self):
        with updates.exclusive(self.folder):
            with self.assertRaises(RuntimeError):
                self.worker.tick()

    def test_http(self):
        self.worker.tick()
        server=updates.make_server(self.worker)
        t=threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        try:
            with urlopen(server.url) as response:
                self.assertIn(b'id="refresh"',response.read())
            for bad in [Request(server.origin+"/graph.json"),Request(server.url+"refresh",data=b""),
                        Request(server.url+"refresh",data=b"",headers={"Origin":"https://example.org","X-Context-Kit":"1"})]:
                with self.assertRaises(HTTPError) as caught:
                    urlopen(bad)
                caught.exception.close()
            req=Request(server.url+"refresh",data=b"",headers={"Origin":server.origin,"X-Context-Kit":"1"})
            with urlopen(req) as response:
                state=json.load(response)
            self.assertEqual(state["version"],self.graph()["generated"])
            with urlopen(server.url+"workspace.html") as response:
                self.assertIn(b"Team workspace",response.read())
            graph=self.graph()
            key=next(n["id"] for n in graph["nodes"] if n["kind"]=="Account")
            body=json.dumps(dict(version=graph["generated"],id=key,
                                 fields=dict.fromkeys(workspace.FIELDS,"")|{"owner":"Lee"})).encode()
            def edit(origin=server.origin):
                return Request(server.url+"assignment",data=body,headers={
                    "Origin":origin,"X-Context-Kit":"1","Content-Type":"application/json"})
            with self.assertRaises(HTTPError) as error:
                urlopen(edit("https://example.org"))
            self.assertEqual(error.exception.code,403)
            error.exception.close()
            self.assertFalse((self.folder/"assignments.json").exists())
            with urlopen(edit()) as response:
                self.assertTrue(json.load(response)["saved"])
            self.assertEqual(next(n for n in self.graph()["nodes"] if n["id"]==key)["owner"],"Lee")
            with self.assertRaises(HTTPError) as error:
                urlopen(edit())
            self.assertEqual(error.exception.code,409)
            error.exception.close()
        finally:
            server.shutdown()
            t.join()
            server.server_close()

    def test_demo_read_only_bridge(self):
        w=kit.worker(True)
        updates.store(w.folder/"notion.json",{"source":"fixture","ready":True})
        row=dict(id="notion-abc",title="Pilot discussion",body="Kilnpost discussed integration",
                 native=True,links=[],kind="Source",url="https://example.org/note",status="Review",
                 origin="",notes="Updated in Notion",overrides=["body","links"])
        with patch.object(kit.notion,"pull",return_value=[row]),patch.object(kit.notion,"sync",side_effect=AssertionError):
            w.tick()
        records=kit.load(w.folder/"graph.json")["nodes"]
        record=next(n for n in records if n["id"]==row["id"])
        self.assertIn("Updated in Notion",record["body"])
        self.assertIn(next(n["id"] for n in records if n["title"]=="Kilnpost"),record["links"])

    def test_delayed_refresh_recovery(self):
        with patch("time.time",return_value=1800000000) as clock:
            self.worker.tick()
            first=self.graph()
            clock.return_value+=86400
            with patch.dict(self.worker.jobs,refresh=unittest.mock.Mock(side_effect=TimeoutError)):
                with self.assertRaises(TimeoutError):
                    self.worker.tick()
            clock.return_value+=60
            self.worker.tick()
            self.assertEqual(first,self.graph())
            clock.return_value+=850
            self.worker.tick()
            self.assertNotEqual(self.graph()["reviewed"],first["reviewed"])
            self.assertNotIn("refresh_error",self.worker.status())
