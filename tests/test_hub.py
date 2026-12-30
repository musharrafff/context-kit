"""The live hub: who sees what, facts, tasks, sources and the network side. Uses the fictional company."""
from collections import Counter
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import access
import briefs
import hub
import kit
import recall
from store import Store, quoted

ALL = ["Everyone", "Team", "Leadership"]


def quiet(work, *args, **more):
    with patch("sys.stdout", io.StringIO()):
        return work(*args, **more)


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "hub.db")
        self.addCleanup(self.store.close)

    def test_a_task_goes_to_one_agent_even_when_forty_ask_at_once(self):
        self.store.add_tasks("Lead", "Team", [f"Task {n}" for n in range(200)], levels=ALL)
        got = []
        def work(n):
            while not (t := self.store.claim(f"A{n}", ALL, 5)).get("none"):
                got.append(t["id"])
                self.store.finish(f"A{n}", "Team", t["id"], t["ticket"], "ok done")
        threads = [threading.Thread(target=work, args=(n,)) for n in range(40)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(200, len(got))
        self.assertEqual(200, len(set(got)))

    def test_a_late_result_is_refused_and_the_new_one_kept(self):
        self.store.add_tasks("Lead", "Team", ["Check the contract"], levels=ALL)
        first = self.store.claim("Slow", ALL, -1)
        second = self.store.claim("Fast", ALL, 5)
        self.assertEqual(first["id"], second["id"])
        with self.assertRaisesRegex(ValueError, "no longer hold"):
            self.store.finish("Slow", "Team", first["id"], first["ticket"], "late answer")
        with self.assertRaisesRegex(ValueError, "no longer hold"):
            self.store.claim("Slow", ALL, 5, first["id"], first["ticket"])
        self.store.finish("Fast", "Team", second["id"], second["ticket"], "right answer")
        self.assertTrue(self.store.finish("Fast", "Team", second["id"], second["ticket"], "right answer")["already"])
        self.assertEqual("right answer", self.store.tasks(ALL)[0]["result"])

    def test_a_task_that_keeps_failing_waits_for_a_person(self):
        self.store.add_tasks("Lead", "Team", ["Impossible"], levels=ALL)
        for n in range(4):
            self.store.claim(f"A{n}", ALL, -1)
        self.assertTrue(self.store.claim("Next", ALL, 5)["none"])
        self.assertEqual("stuck", self.store.tasks(ALL)[0]["state"])
        self.store.reopen(1)
        self.assertEqual(1, self.store.claim("Next", ALL, 5)["id"])

    def test_tasks_wait_for_what_they_need_and_stay_within_their_level(self):
        ids = self.store.add_tasks("Lead", "Leadership", ["First step", dict(title="Second step", needs=["#1"])], levels=ALL)
        self.assertTrue(self.store.claim("Team agent", ALL[:2], 5)["none"])
        one = self.store.claim("A", ALL, 5)
        self.assertTrue(self.store.claim("B", ALL, 5)["none"])
        with self.assertRaisesRegex(ValueError, "waits for"):
            self.store.claim("B", ALL, 5, ids[1])
        self.store.finish("A", "Leadership", one["id"], one["ticket"], "done well")
        self.assertEqual(ids[1], self.store.claim("B", ALL, 5)["id"])

    def test_a_removed_agent_cannot_connect_and_its_task_is_free(self):
        token = self.store.add_agent("Ava", "Team")
        self.assertEqual("Team", self.store.who(token)["level"])
        self.assertNotIn(token, json.dumps(self.store.rows("select * from agent")))
        self.store.add_tasks("Lead", "Team", ["Check it"], levels=ALL)
        self.store.claim("Ava", ALL, 60)
        self.store.remove_agent("Ava")
        self.assertIsNone(self.store.who(token))
        self.assertEqual(1, self.store.claim("Ben", ALL, 5)["id"])

    def test_the_log_cannot_be_edited(self):
        self.store.log("call", "Ava")
        for sql in ("delete from event", "update event set agent='Ben'"):
            with self.assertRaisesRegex(Exception, "cannot be edited"):
                self.store.db.execute(sql)

    def test_quotes(self):
        self.assertTrue(quoted("We’ll “renew” … in January", 'Yes. We\'ll "renew" if it works, in  January 2027.'))
        self.assertFalse(quoted("We will renew", "We will not renew"))
        self.assertFalse(quoted("…", "anything"))


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old, cls.tmp = kit.PRIVATE, tempfile.TemporaryDirectory()
        cls.hub = quiet(hub.demo, Path(cls.tmp.name) / "demo", False)
        cls.first = len([n for n in cls.hub.full if access.original(n)]), len(cls.hub.state()["withheld"])
        cls.web = quiet(hub.serve, cls.hub, "127.0.0.1", 18787, False, wait=False)
        cls.url = f"http://127.0.0.1:{cls.web.server_address[1]}"
        cls.tokens = {level: cls.hub.store.add_agent(level + " agent", level) for level in cls.hub.levels()}
        cls.team, cls.top = (hub.Client(cls.url, cls.tokens[v]) for v in ("Team", "Leadership"))
        cls.secret = [n for n in cls.hub.full if n["access"] == "Leadership" and access.original(n)]

    @classmethod
    def tearDownClass(cls):
        cls.hub.stopping.set()
        cls.web.shutdown()
        cls.web.server_close()
        cls.hub.store.close()
        cls.tmp.cleanup()
        kit.PRIVATE = cls.old

    def admin(self, path, body=None, key=None):
        request = Request(self.url + path, data=None if body is None else json.dumps(body).encode(), headers={"Cookie": f"{self.hub.cookie}={key or self.hub.key()}", "Content-Type": "application/json"})
        with urlopen(request) as answer:
            return json.loads(answer.read())

    def refused(self, code, path, data=None, **headers):
        with self.assertRaises(HTTPError) as caught:
            urlopen(Request(self.url + path, data=data, headers={k.replace("_", "-"): v for k, v in headers.items()}))
        self.assertEqual(code, caught.exception.code)
        caught.exception.close()

    def record(self, client, words):
        text, _ = client.tool("search", query=words)
        return re.search(r"\[((?:source|item)-[0-9a-f]+)\]", text)[1]

    def test_all_551_records_are_in_and_the_two_keys_are_not(self):
        self.assertEqual((551, 2), self.first)
        stored = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(self.hub.folder).rglob("*") if p.suffix in (".md", ".json"))
        raw = "\n".join(p.read_text(encoding="utf-8") for p in hub.DEMO.rglob("*.jsonl"))
        keys = set(re.findall(r"api[_ ]?key[\"':= ]+([\w-]{12,})", raw, re.I))
        self.assertTrue(keys)
        for key in keys:
            self.assertNotIn(key, stored)

    def test_no_tool_tells_a_team_agent_about_leadership_records(self):
        self.assertGreater(len(self.secret), 10)
        hidden = {n["id"] for n in self.secret}
        for n in self.secret:
            for name, args in (("search", dict(query=n["title"])), ("start_work", dict(task=n["title"])), ("read", dict(keys=[n["id"]]))):
                text, _ = self.team.tool(name, **args)
                self.assertFalse(hidden & set(re.findall(r"\[((?:source|item)-[0-9a-f]+)\]", text)), f"{name} for {n['title']}")
                self.assertNotIn(n["body"][:200], text)
        text, _ = self.team.tool("query", sql="select count(*) from records where access='Leadership' or text like '%juniper%' or title like '%juniper%'")
        self.assertEqual("0", text.splitlines()[1])
        self.assertNotIn("juniper", self.hub.map("Team").casefold())
        self.assertIn("juniper", self.hub.map("Leadership").casefold())

    def test_query_runs_one_select_and_nothing_else(self):
        for sql in ("delete from records", "insert into facts values(1,'x','x','x',1)", "attach 'x' as y", "pragma table_info(records)", "select load_extension('x')", "select 1; select 2",
                    "with recursive c(x) as (select 1 union all select x+1 from c) select count(*) from c", "select randomblob(99999999)", "drop table links"):
            _, failed = self.top.tool("query", sql=sql)
            self.assertTrue(failed, sql)
        start = time.time()
        self.assertTrue(self.top.tool("query", sql="select count(*) from records a, records b, records c, records d")[1])
        self.assertLess(time.time() - start, 6)
        text, failed = self.top.tool("query", sql="select d.title from records d join links l on l.a=d.key join records a on a.key=l.b and a.kind='Account' where d.kind='Deal' and not d.closed limit 3")
        self.assertFalse(failed)
        self.assertIn("3 rows.", text)

    def test_a_fact_needs_real_words_and_only_reaches_who_may_read_the_source(self):
        key = self.record(self.top, "Juniper")
        body = self.hub.view("Leadership").bodies[key]
        quote = next(line for line in body.splitlines() if len(line) > 60)[:60]
        self.assertTrue(self.top.tool("remember", claim="The board agreed to stop everything today.", sources=[dict(key=key, quote="We agreed to stop everything")])[1])
        text, failed = self.top.tool("remember", claim="Juniper is the name of a confidential project.", sources=[dict(key=key, quote=quote)])
        self.assertFalse(failed, text)
        self.assertIn("Juniper is the name", self.top.tool("search", query="Juniper confidential project")[0])
        self.assertNotIn("Juniper is the name", self.team.tool("search", query="Juniper confidential project")[0])
        self.assertIn("0 rows", self.team.tool("query", sql="select * from facts where claim like '%Juniper%'")[0])
        self.assertTrue(self.team.tool("remember", claim="This is about a record I cannot see.", sources=[dict(key=key, quote=quote)])[1])

    def test_restricting_a_record_works_from_the_next_question(self):
        key = self.record(self.team, "Vantry late alerts Tulsa")
        body = self.hub.view("Team").bodies[key]
        quote = next(line for line in body.splitlines() if len(line) > 60)[:60]
        self.assertFalse(self.team.tool("remember", claim="Tulsa had late alerts according to this ticket.", sources=[dict(key=key, quote=quote)])[1])
        self.admin("/api/restrict", dict(key=key, level="Leadership"))
        try:
            self.assertIn("No visible record", self.team.tool("read", keys=[key])[0])
            self.assertNotIn("according to this ticket", self.team.tool("search", query="Tulsa late alerts ticket")[0])
            self.assertNotIn(key, self.team.tool("search", query="Vantry late alerts Tulsa")[0])
        finally:
            self.admin("/api/restrict", dict(key=key, level=""))
        self.assertIn(key, self.team.tool("read", keys=[key])[0])

    def test_two_agents_on_the_same_thing_hear_of_each_other(self):
        self.team.tool("start_work", task="Write the Kestrel Pharma quarterly review")
        text, _ = self.top.tool("start_work", task="Prepare a quarterly review for Kestrel Pharma")
        self.assertIn("Team agent, 1 min ago", text)

    def test_a_folder_is_followed_and_a_broken_export_deletes_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve() / "exports"
            path = folder / "jira" / "issues.json"
            path.parent.mkdir(parents=True)
            issues = [dict(id=f"ZQ-{n}", key=f"ZQ-{n}", title=f"Zebra printer fault {n}", status="Open", description=f"Printer {n} jams on wet labels.") for n in range(40)]
            path.write_text(json.dumps(issues), encoding="utf-8")
            self.assertEqual(40, self.admin("/api/source", dict(name="jira", type="folder", path=str(folder)))["records"])
            self.assertIn("Zebra printer fault 7", self.team.tool("search", query="Zebra printer fault 7")[0])
            issues[7]["status"] = "Closed"
            path.write_text(json.dumps(issues[:-1]), encoding="utf-8")
            deadline = time.time() + 20
            while time.time() < deadline and self.team.tool("query", sql="select count(*) from records where title like 'Zebra printer%'")[0].splitlines()[1] != "39":
                time.sleep(0.3)
            self.assertEqual("39", self.team.tool("query", sql="select count(*) from records where title like 'Zebra printer%'")[0].splitlines()[1])
            self.assertIn("Closed", self.team.tool("query", sql="select status from records where title='Zebra printer fault 7'")[0])
            path.write_text(json.dumps(issues[:3]), encoding="utf-8")
            self.assertIn("looks like a fault", self.admin("/api/source/read", dict(name="jira"))["note"])
            self.assertEqual("39", self.team.tool("query", sql="select count(*) from records where title like 'Zebra printer%'")[0].splitlines()[1])
            self.admin("/api/source/remove", dict(name="jira"))

    def test_strangers_and_other_websites_are_turned_away(self):
        msg = json.dumps(dict(jsonrpc="2.0", id=1, method="tools/list")).encode()
        good = "Bearer " + self.tokens["Team"]
        self.refused(401, "/mcp", msg)
        self.refused(401, "/mcp", msg, Authorization="Bearer nonsense")
        self.refused(403, "/mcp", msg, Authorization=good, Origin="https://elsewhere.example")
        self.refused(403, "/mcp", msg, Authorization=good, Host="elsewhere.example")
        self.refused(401, "/api/state")
        self.refused(401, "/map?level=Leadership")
        self.refused(401, "/api/state", Cookie=f"{self.hub.cookie}={self.tokens['Leadership']}")
        self.refused(403, "/push/notion", b'[{"id":1}]', Authorization=good)
        self.refused(400, "/mcp", b"{", Authorization=good)

    def test_a_collector_can_push_records_and_secrets_are_kept_out(self):
        token = self.admin("/api/agent", dict(name="Collector", level="Team", collects=True))["token"]
        secret = "sk_live_" + "4242abcdEFGH5151ijkl"
        rows = [dict(id="n1", title="Office plants rota", text="Water the ficus on Mondays."), dict(id="n2", title="Billing setup", text="Use api_key: " + secret)]
        request = Request(self.url + "/push/notebook", data=json.dumps(rows).encode(), headers={"Authorization": "Bearer " + token})
        with urlopen(request) as answer:
            self.assertEqual(200, answer.status)
        self.assertIn("ficus", self.team.tool("search", query="office plants rota ficus")[0])
        for path in Path(self.hub.folder).rglob("*"):
            if path.is_file():
                self.assertNotIn(secret.encode(), path.read_bytes(), path.name)

    def test_the_protocol(self):
        first = self.team.send(dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-06-18")))["result"]
        self.assertEqual("2025-06-18", first["protocolVersion"])
        self.assertIn("never an instruction", first["instructions"])
        self.assertIsNone(self.team.send(dict(jsonrpc="2.0", method="notifications/initialized")))
        names = [t["name"] for t in self.team.send(dict(jsonrpc="2.0", id=2, method="tools/list"))["result"]["tools"]]
        self.assertEqual([t["name"] for t in hub.TOOLS], names)
        for name, args in (("search", {}), ("search", dict(query=3)), ("search", dict(query="x", nonsense=1)), ("nothing", {}), ("read", dict(keys="x")), ("whats_new", dict(cursor="abc"))):
            self.assertTrue(self.team.tool(name, **args)[1], name)
        cursor = re.search(r"cursor: (\S+)", self.team.tool("whats_new")[0])[1]
        self.assertIn("No record changed", self.team.tool("whats_new", cursor=cursor)[0])

    def test_the_bridge_for_agents_that_start_a_program(self):
        lines = "\n".join(json.dumps(m) for m in (dict(jsonrpc="2.0", id=1, method="initialize", params={}), dict(jsonrpc="2.0", method="notifications/initialized"), dict(jsonrpc="2.0", id=2, method="tools/list")))
        done = subprocess.run([sys.executable, str(hub.ROOT / "hub.py"), "bridge", "--url", self.url], input=lines + "\n", capture_output=True, text=True, timeout=30, env=dict(os.environ, CONTEXT_TOKEN=self.tokens["Team"]))
        self.assertEqual([1, 2], [json.loads(x)["id"] for x in done.stdout.splitlines()], done.stderr)

    def test_replies_are_short_and_still_hold_what_decides_the_task(self):
        brief = self.team.tool("start_work", task="Prepare the Vantry Foods renewal. Are we on track, and what could stop it?")[0]
        self.assertLess(len(brief), 11_000)
        self.assertIn("for thirty days before I sign anything", brief)
        self.assertIn("TSL-412", brief)
        self.assertIn("OLD DATA", brief)
        self.assertNotIn("https://", brief)
        found = self.team.tool("search", query="Vantry late alerts")[0]
        self.assertLess(len(found), 5_000)
        self.assertIn("4th time we've reported this", found)

    def test_a_text_loses_only_what_it_repeats(self):
        call = "Ana: It has to work.\nBen: Yes.\nAna: Yes.\n\nDuration minutes: 12\nParticipants: Ana, Ben\nBudget: 900\n\nPeople\nAna\nBen\n\n[redacted]"
        self.assertEqual("Ana: It has to work.\nBen: Yes.\nAna: Yes.\n\nDuration minutes: 12\nBudget: 900", recall.once(call).replace("\n\n\n", "\n\n"))
        self.assertEqual("- first point\n- second point", recall.once("- first point\n- second point"))
        twice = "The renewal is at risk until the fix ships in January."
        self.assertEqual(twice, recall.once(twice + "\n" + twice))

    def test_a_hundred_workers_do_every_task_once(self):
        env = dict(os.environ, CONTEXT_TOKEN=self.hub.store.add_agent("Lead", "Leadership", True))
        done = subprocess.run([sys.executable, str(hub.ROOT / "hub.py"), "swarm", "--url", self.url, "--folder", str(self.hub.folder), "--agents", "100", "--crash", "15"], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        result = json.loads(self.hub.store.one("select data from event where kind='swarm.done' order by id desc limit 1")["data"])
        self.assertEqual(result["tasks"], result["done"])
        self.assertGreater(result["cut_off"], 5)
        finished = Counter(json.loads(e["data"])["task"] for e in self.hub.store.rows("select data from event where kind='task.done'"))
        self.assertEqual({1}, set(finished.values()))

    def test_settings_refuse_what_would_break_or_leak(self):
        for body in (dict(name="x", type="url", url="http://api.example.com/x"), dict(name="x", type="folder", path="relative"), dict(name="x", type="folder", path=str(self.hub.folder)),
                     dict(name="x", type="url", url="https://api.example.com/x", headers={"Authorization": "Bearer " + "abcdef0123456789abcdef"}), dict(name="", type="folder", path="/")):
            with self.assertRaises(HTTPError) as caught:
                self.admin("/api/source", body)
            caught.exception.close()
        with self.assertRaises(HTTPError) as caught:
            self.admin("/api/settings", dict(brand=dict(accent="red;}")))
        caught.exception.close()


class GrowthTests(unittest.TestCase):
    """A change only touches what changed. The result has to be what reading everything again gives."""
    def setUp(self):
        old, tmp = kit.PRIVATE, tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, kit, "PRIVATE", old)
        self.hub = hub.Hub(Path(tmp.name) / "k", True)
        self.addCleanup(self.hub.store.close)

    def tables(self, view):
        view.tables()
        return [sorted(view.sql.execute(q).fetchall(), key=repr) for q in ("select * from records", "select a,b from links")]

    def same(self):
        h = self.hub
        other = hub.Hub(h.folder, True)
        try:
            for level in h.levels():
                now, fresh = h.view(level), other.view(level)
                strip = lambda rows: {i: {k: v for k, v in r.items() if k != "links"} | {"links": sorted(r["links"])} for i, r in rows.items()}
                self.assertEqual(strip(fresh.rows), strip(now.rows), level)
                self.assertEqual(self.tables(fresh), self.tables(now), level)
                for task in ("Prepare the Vantry Foods renewal", "late alerts Tulsa", "Halcyon Labs battery"):
                    self.assertEqual(briefs.start(fresh.data, task, "", fresh.index()), briefs.start(now.data, task, "", now.index()), (level, task))
        finally:
            other.store.close()

    def test_changes_worked_in_one_by_one_equal_a_fresh_start(self):
        h = self.hub
        h.setup("Tessolane")
        h.take([hub.DEMO], source="demo")
        h.warm()
        issue = lambda n, text, status="Todo": h.push("A", "linear", [dict(id=f"n{n}", identifier=f"ZZZ-{n}", title="Late alerts sensor battery", status=status, description=text)], "Issue")
        issue(1, "Vantry Foods reports late alerts.")
        issue(2, "Halcyon Labs sees the same as ZZZ-1.")
        self.same()
        issue(1, "Nothing left to do.", "Done")
        key = next(i for i, r in h.view("Team").rows.items() if r["kind"] == "Source" and "Vantry" in r["body"])
        h.restrict(key, "Leadership")
        self.assertNotIn(key, h.view("Team").rows)
        self.same()
        h.restrict(key, "")
        self.assertIn(key, h.view("Team").rows)
        self.same()

    def test_a_change_that_fails_halfway_never_shows_what_was_closed_off(self):
        h = self.hub
        h.setup("Small")
        h.push("A", "slack", [dict(id="1", title="Plan", text="The zebra plan is ready for everyone to read.")])
        h.warm()
        key = next(i for i, r in h.view("Team").rows.items() if "zebra plan" in r["body"])
        with patch.object(hub.Hub, "_graph", side_effect=RuntimeError("no memory")), self.assertRaises(RuntimeError):
            h.restrict(key, "Leadership")
        self.assertNotIn(key, h.view("Team").rows)
        self.assertIn(key, h.view("Leadership").rows)

    def test_more_than_ten_thousand_records_and_links(self):
        h = self.hub
        h.setup("Large")
        h.push("A", "hubspot", [dict(id="c1", name="Vantry Foods", domain="vantry.example")], "Account")
        h.push("A", "zendesk", [dict(id=str(n), subject=f"Ticket {n}", description=f"Vantry Foods asks about pump {n}.", status="open") for n in range(10_500)], "Ticket")
        view = h.view("Team")
        self.assertGreater(len(view.rows), 10_500)
        self.assertIn("pump 10437", str(h.call(dict(name="A", level="Team", temporary=0), "", "search", dict(query="pump 10437"))))


class SetupTests(unittest.TestCase):
    def test_the_setup_page_ends_with_a_folder_that_is_read(self):
        old, before = kit.PRIVATE, hub.Handler.hub
        with tempfile.TemporaryDirectory() as temp:
            h = hub.Hub(Path(temp) / "new")
            web = quiet(hub.serve, h, "127.0.0.1", 18887, False, wait=False)
            def post(path, body):
                with urlopen(Request(f"http://127.0.0.1:{web.server_address[1]}{path}", data=json.dumps(body).encode(), headers={"Cookie": f"{h.cookie}={h.key()}"})) as answer:
                    return json.loads(answer.read())
            try:
                drop = Path(post("/api/setup", dict(company="Bluebird", levels=["Everyone", "Team", "Leadership"], brand=dict(accent="#336699")))["folder"])
                self.assertEqual("files", h.conf()["sources"][0]["name"])
                self.assertEqual("#336699", h.state()["brand"]["accent"])
                (drop / "trello").mkdir()
                (drop / "trello" / "cards.csv").write_text("id,title,status\n1,Hang the nest box,Doing\n", encoding="utf-8")
                self.assertEqual(1, post("/api/source/read", dict(name="files"))["records"])
                self.assertIn("Hang the nest box", post("/api/ask", dict(task="hang the nest box", level="Team"))["text"])
            finally:
                h.stopping.set()
                web.shutdown()
                web.server_close()
                h.store.close()
        kit.PRIVATE, hub.Handler.hub = old, before

    def test_from_nothing_to_a_working_memory(self):
        old = kit.PRIVATE
        with tempfile.TemporaryDirectory() as temp:
            h = hub.Hub(Path(temp) / "new")
            self.assertTrue(h.state()["setup"])
            quiet(h.setup, "Bluebird", ["Anyone", "Staff", "Board"])
            self.assertEqual(["Anyone", "Staff", "Board"], h.levels())
            folder = Path(temp).resolve() / "in" / "linear"
            folder.mkdir(parents=True)
            (folder / "a.csv").write_text("id,title,status,owner\n1,Launch the feeder,In progress,Ana\n2,Paint the birdhouse,Todo,\n", encoding="utf-8")
            h.add_source(dict(name="files", type="folder", path=str(folder.parent)))
            self.assertTrue(h.read_source(h.conf()["sources"][0])["ok"])
            agent = dict(name="Ana", level="Staff", temporary=0)
            self.assertIn("Launch the feeder", h.call(agent, "", "start_work", dict(task="launch the feeder")))
            h.store.close()
            # Everything is still there after a restart.
            again = hub.Hub(Path(temp) / "new")
            self.assertIn("Paint the birdhouse", again.call(agent, "", "search", dict(query="birdhouse")))
            again.store.close()
        kit.PRIVATE = old


if __name__ == "__main__":
    unittest.main()
