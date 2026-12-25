"""A company that already runs on its own tools. Everything is fictional."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

import briefs
import engine
import intake
import kit
import mcp_server
import notion
import stack
from test_notion import Server

BOARD, CAMPAIGNS, CALLS = (str(uuid.UUID(int=i)) for i in (1, 2, 3))
KINDS = {"Issue": {"team": "Product", "done": ["shipped"]}, "Project": {"team": "Product", "match_title": True},
         "Campaign": {"team": "Marketing"}}
STACK = {"workspace": {"mode": "existing"}, "systems": [
    {"name": "Notion", "reader": "notion", "every_hours": 6, "scope": "The board, campaigns and call notes.", "collections": [
        {"name": "Board", "kind": "Task", "source": BOARD, "since_days": 90, "status": {"Klaar": "Done"},
         "fields": {"title": "Taak", "status": "Status", "owner": "Wie", "due": "Datum", "links": ["Campagne"], "text": ["Notitie"]}},
        {"name": "Campaigns", "kind": "Campaign", "source": CAMPAIGNS},
        {"name": "Calls", "kind": "Source", "source": CALLS, "body": True, "access": "Leadership"}]},
    {"name": "Linear", "scope": "Team ENG.", "collections": [{"name": "Issues", "kind": "Issue"}]}]}


def text(kind, value):
    return {"id": "x", "type": kind, kind: [{"plain_text": value}]}


class Company(unittest.TestCase):
    """A company with its own Notion boards, and no tests of its own."""
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name) / "company"
        self.calls = []
        for p in (patch.multiple(kit, PRIVATE=self.folder, PREVIEW=Path(root.name) / "fiction"),
                  patch.object(kit.notion, "_api", side_effect=self.api), patch.dict(os.environ, NOTION_TOKEN="x")):
            p.start()
            self.addCleanup(p.stop)
        out = redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        kit.setup("Fjord")
        (self.folder / "inbox" / "contacts.csv").write_text("email,name,company\nlee@oak.example,Lee,Blue Oak\n")
        (self.folder / "inbox" / "call.md").write_text("# Oak call\n\n2026-01-03 lee@oak.example is waiting for ENG-41.\n")
        self.cfg = json.loads((self.folder / "settings.json").read_text())
        self.cfg["kinds"] = KINDS
        self.write("settings.json", self.cfg)
        self.write("stack.json", STACK)
        campaign, self.task = str(uuid.UUID(int=20)), str(uuid.UUID(int=10))
        self.pages = {
            BOARD: [self.page(self.task, {"Taak": text("title", "Brief the Blue Oak launch"), "Status": {"type": "status", "status": {"name": "Bezig"}},
                    "Wie": {"type": "people", "people": [{"name": "Ana", "person": {"email": "ana@fjord.example"}}]},
                    "Datum": {"type": "date", "date": {"start": "2026-02-01T09:00:00Z"}}, "Notitie": text("rich_text", "After ENG-41"),
                    "Campagne": {"id": "r", "type": "relation", "relation": [{"id": campaign}]}})],
            CAMPAIGNS: [self.page(campaign, {"Name": text("title", "Winter launch")})],
            CALLS: [self.page(str(uuid.UUID(int=30)), {"Name": text("title", "Zephyr terms")})]}

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data))

    def page(self, ident, props, edited="2026-01-05T10:00:00Z"):
        return dict(id=ident, url="https://notion.example/" + ident, properties=props, last_edited_time=edited)

    def api(self, method, path, data=None):
        self.calls.append((method, path, data))
        if path.startswith("data_sources/") and "/query" in path:
            return {"results": deepcopy(self.pages[path.split("/")[1]])}
        if path.startswith("blocks/"):
            return {"results": [{"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "2026-01-04 Blue Oak agreed."}]}}]}
        raise AssertionError((method, path))

    def stage(self, **record):
        base = dict(kind="item", type="Issue", system="linear", external_id="ENG-41", title="Queue while offline",
                    url="https://linear.example/ENG-41", status="In progress", links=["linear/PRJ-1"])
        return intake.stage(self.folder, {**base, **record}, ["Everyone", "Team", "Leadership"])

    def update(self):
        kit.worker().update()
        return {n["title"]: n for n in json.loads((self.folder / "graph.json").read_text())["nodes"]}

    def ready(self):
        stack.approve(self.folder, STACK)
        self.stage()
        self.stage(type="Project", external_id="PRJ-1", title="Offline mode", url="", links=[])
        intake.approve(self.folder, self.cfg)


class Existing(Company):
    def test_existing_board_is_read_in_place(self):
        self.ready()
        rows = self.update()
        task, issue, call = rows["Brief the Blue Oak launch"], rows["Queue while offline"], rows["Oak call"]
        self.assertEqual((task["status"], task["owner"], task["due"], task["system"]), ("Bezig", "Ana", "2026-02-01", "Notion"))
        self.assertIn(rows["Winter launch"]["id"], task["links"])
        self.assertIn(rows["Blue Oak"]["id"], task["links"])
        self.assertEqual(task["why"][issue["id"]], "Mentions ENG-41")
        self.assertEqual(call["why"][issue["id"]], "Mentions ENG-41")
        self.assertIn(rows["Offline mode"]["id"], issue["links"])
        self.assertEqual(issue["team"], "Product")
        self.assertIn("agreed", rows["Zephyr terms"]["body"])
        # Only reads. Nothing is created or changed in the company's workspace.
        self.assertTrue(all(m == "GET" or "/query" in p for m, p, _ in self.calls))
        board = next(d for _, p, d in self.calls if p.startswith(f"data_sources/{BOARD}"))
        self.assertIn("on_or_after", board["filter"]["last_edited_time"])

    def test_change_flows_through_and_page_text_is_cached(self):
        self.ready()
        self.update()
        before = sum(p.startswith("blocks/") for _, p, _ in self.calls)
        self.pages[BOARD][0]["properties"]["Status"]["status"]["name"] = "Klaar"
        rows = self.update()
        self.assertEqual(rows["Brief the Blue Oak launch"]["status"], "Done")
        self.assertEqual(sum(p.startswith("blocks/") for _, p, _ in self.calls), before)
        self.pages[BOARD] = []
        self.assertNotIn("Brief the Blue Oak launch", self.update())

    def test_scope_needs_approval_again_after_a_change(self):
        with self.assertRaisesRegex(ValueError, "approve"):
            self.update()
        self.assertEqual(self.calls, [])
        self.ready()
        self.update()
        wider = deepcopy(STACK)
        wider["systems"][1]["scope"] = "Every team."
        self.write("stack.json", wider)
        with self.assertRaisesRegex(ValueError, "approve"):
            self.update()
        with self.assertRaisesRegex(ValueError, "not approved"):
            stack.plan(self.folder, self.cfg)

    def test_notion_is_the_shared_context_beside_existing_boards(self):
        with self.assertRaisesRegex(ValueError, "Approve the plan"):
            kit.run("sync", True)
        self.ready()
        self.stage()
        self.stage(type="Project", external_id="PRJ-1", title="Offline mode", url="", links=[])
        intake.approve(self.folder, self.cfg)
        self.update()
        server, boards = Server(), self.api

        def both(method, path, data=None):
            if path.startswith("data_sources/") and path.split("/")[1] in self.pages:
                self.assertTrue(method == "GET" or "/query" in path)  # Their boards are only read.
                return boards(method, path, data)
            if path.startswith("blocks/") and path.split("/")[1] not in server.homes and method == "GET" and server.homes:
                return boards(method, path, data)
            return server(method, path, data)
        row = lambda title: next(p for p in server.pages.values() if notion._read(p, "Name") == title)
        graph = lambda: {n["title"]: n for n in json.loads((self.folder / "graph.json").read_text())["nodes"]}
        out = io.StringIO()
        with patch.object(kit.notion, "_api", side_effect=both), patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())), redirect_stdout(out):
            kit.run("sync", True)
            self.assertIn("Share it with people who may see those", out.getvalue())
            self.assertIn("Issue", [o["name"] for o in server.schema["Kind"]["select"]["options"]])
            issue, task = row("Queue while offline"), row("Brief the Blue Oak launch")
            self.assertIn("Project: Offline mode (Linked in linear)", notion._read(issue, notion.REASONS))
            self.assertIn("Issue: Queue while offline", notion._read(row("Offline mode"), notion.REASONS))
            self.assertEqual(notion._read(task, "Origin"), "https://notion.example/" + self.task)
            home = next(iter(server.homes))
            page = [b for _, b in server.blocks[home]]
            self.assertEqual(page[1]["type"], "embed")
            self.assertIn("For AI agents", json.dumps(page[2]))
            self.assertIn("Setup note for AI agents", json.dumps(page))
            # The map opens the shared Notion page and still knows the original.
            on_map = graph()
            self.assertEqual([(t, n["url"]) for t, n in on_map.items() if n["status"] != "Suggested" and not n["url"].startswith("https://example.org/")], [])
            self.assertEqual(on_map["Queue while offline"]["origin"], "https://linear.example/ENG-41")
            quiet = len(server.writes)
            kit.run("sync", True)
            self.assertEqual(len(server.writes), quiet)
            # Someone edits tool-owned fields in the shared page. The tool wins. Notes stay.
            issue["properties"].update({"Status": notion._prop("Status", "Done"), "Owner": notion._prop("Owner", "Wrong"),
                                        "Notes": notion._prop("Notes", "Ask Lee first")})
            self.stage(status="In review", owner="Dev")
            intake.approve(self.folder, self.cfg)
            # An agent hands back a finding as a new row, the way the home page asks.
            server.pages["f"] = {"id": str(uuid.uuid4()), "url": "https://example.org/f", "properties": {**{
                k: notion._prop(k, "") for k in notion.SCHEMA if k != "Connections"}, "Connections": {"relation": []},
                "Name": notion._prop("Name", "Blue Oak accepts March"), "Kind": notion._prop("Kind", "Source"),
                "Status": notion._prop("Status", "Review"), "Context": notion._prop("Context", "Lee said so by phone.")}}
            # The task leaves their board.
            self.pages[BOARD] = []
            settings = json.loads((self.folder / "settings.json").read_text())
            settings["update"] = dict(publish=True, trusted=[])
            self.write("settings.json", settings)
            kit.worker().update()
        self.assertEqual([notion._read(issue, k) for k in ("Status", "Owner", "Notes")], ["In review", "Dev", "Ask Lee first"])
        self.assertEqual(notion._read(task, "Status"), "Archived")
        after = graph()
        self.assertEqual(after["Queue while offline"]["status"], "In review")
        self.assertIn("Blue Oak accepts March", after)
        self.assertNotIn("Brief the Blue Oak launch", after)

    def test_renamed_property_keeps_last_copy(self):
        self.ready()
        self.update()
        old = (self.folder / "existing" / "notion.json").read_text()
        props = self.pages[BOARD][0]["properties"]
        props["Owner"] = props.pop("Wie")
        with self.assertRaisesRegex(ValueError, "Wie"):
            self.update()
        self.assertEqual((self.folder / "existing" / "notion.json").read_text(), old)

    def test_level_copy_and_hub_hide_restricted_records(self):
        self.ready()
        self.stage(external_id="ENG-9", title="Zephyr migration", access="Leadership", links=[])
        intake.approve(self.folder, self.cfg)
        self.update()
        kit.share(self.folder, self.cfg, False)
        team, top = (self.folder / "shared" / level for level in ("team", "leadership"))
        for name in ("graph.json", "hub.md", "map.html"):
            self.assertNotIn("Zephyr", (team / name).read_text())
        self.assertIn("Zephyr migration", (top / "hub.md").read_text())
        hub = (team / "hub.md").read_text()
        self.assertIn("[Queue while offline](https://linear.example/ENG-41)", hub)
        self.assertTrue(hub.startswith("Context Kit starts here") and hub.rstrip().endswith("Context Kit ends here"))

    def test_hostile_text_stays_text_in_the_hub(self):
        self.ready()
        self.stage(external_id="ENG-7", title="[x](https://evil.example) <b>", url="https://ok.example/a)(b")
        intake.approve(self.folder, self.cfg)
        self.update()
        hub = (self.folder / "hub.md").read_text()
        self.assertNotRegex(hub, r"(?<!\\)\]\(https://evil")
        self.assertNotIn("](https://ok.example/a)", hub)

    def test_trust_covers_only_the_approved_scope(self):
        self.ready()
        self.cfg["update"] = {"publish": False, "trusted": ["linear", "slack"]}
        self.write("settings.json", self.cfg)
        self.stage(external_id="ENG-50", title="Trusted")
        self.stage(system="slack", external_id="1", title="Not in the plan")
        rows = self.update()
        self.assertIn("Trusted", rows)
        self.assertNotIn("Not in the plan", rows)

    def test_agent_tools(self):
        self.ready()
        self.update()
        server = mcp_server.Server(self.folder / "graph.json", (self.folder, ["Everyone", "Team", "Leadership"]))
        plan = server.call("collection_plan", {})
        self.assertIn("Issue", plan["record_types"])
        self.assertIsNone(plan["systems"][1]["last_read_through"])
        server.call("finish_collection", dict(system="Linear", through="2026-01-06T08:00:00Z"))
        self.assertEqual(server.call("collection_plan", {})["systems"][1]["last_read_through"], "2026-01-06T08:00:00Z")
        with self.assertRaises(ValueError):
            server.call("finish_collection", dict(system="Linear", through="2999-01-01T00:00:00Z"))
        with self.assertRaises(ValueError):
            server.call("finish_collection", dict(system="Slack", through="2026-01-06T08:00:00Z"))
        found = server.call("search", dict(query="", system="Linear"))
        self.assertEqual(found["total"], 2)
        account = server.call("search", dict(query="Blue Oak", kind="Account"))["records"][0]["id"]
        work = server.call("brief", dict(key=account))["related_work"]
        self.assertIn("Brief the Blue Oak launch", [w["title"] for w in work])

    def test_crm_record_enriches_the_imported_account(self):
        self.ready()
        self.stage(type="Account", system="hubspot", external_id="77", title="Blue Oak", text="Deal: 40 seats", status="",
                   stage="Pilot", owner="Ana", links=[])
        intake.approve(self.folder, self.cfg)
        rows = [n for n in self.update().values() if n["kind"] == "Account"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["stage"], rows[0]["owner"], rows[0]["system"]), ("Pilot", "Ana", "hubspot"))
        graph = json.loads((self.folder / "graph.json").read_text())
        fields = {k: rows[0].get(k, "") for k in kit.workspace.FIELDS}
        with self.assertRaisesRegex(ValueError, "lives in hubspot"):
            kit.workspace.entry(graph, dict(version=graph["generated"], id=rows[0]["id"], fields=fields))

    def test_agent_can_import_a_file_of_the_companys_own_types(self):
        stack.approve(self.folder, STACK)
        path = self.folder.parent / "batch.jsonl"
        path.write_text(json.dumps(dict(kind="item", type="Issue", system="linear", external_id="ENG-41", title="Queue while offline")) + "\n")
        kit.show_intake(str(path), type("Args", (), {"approve": False}))
        self.assertEqual(len(intake.pending(self.folder)), 1)
        self.assertIn("1 records wait for approval", stack.report(self.folder, self.cfg))

    def test_short_names_and_company_statuses(self):
        self.cfg["account_names"] = {"Blue Oak": ["BOH"]}
        self.write("settings.json", self.cfg)
        data = deepcopy(STACK)
        data["systems"][1]["collections"] += [{"name": "Chores", "kind": "Task", "status": {"Finished": "Done"}, "note": "Ask who sees this."}]
        self.write("stack.json", data)
        stack.approve(self.folder, data)
        self.stage(text="Needed by BOH before they sign.", links=[])
        self.stage(type="Task", external_id="T-1", title="Tidy up", status="finished", links=[])
        intake.approve(self.folder, self.cfg)
        rows = self.update()
        self.assertEqual(rows["Queue while offline"]["why"][rows["Blue Oak"]["id"]], "Names BOH")
        self.assertEqual(rows["Tidy up"]["status"], "Done")
        self.assertIn("Ask who sees this.", stack.report(self.folder, self.cfg))
        self.cfg["account_names"] = {"Blue Oak": ["B"]}
        with self.assertRaises(ValueError):
            kit.check(self.cfg, self.folder / "agents")

    def test_calls_and_people_count_for_their_tool(self):
        data = deepcopy(STACK)
        data["systems"].append({"name": "Call recorder", "scope": "Sales calls.", "collections": [{"name": "Calls", "kind": "Source"}]})
        self.write("stack.json", data)
        stack.approve(self.folder, data)
        intake.stage(self.folder, dict(kind="source", system="call-recorder", external_id="1", title="Pricing call", text="Fine at 40 seats."), ["Everyone", "Team", "Leadership"])
        intake.stage(self.folder, dict(kind="contact", system="call-recorder", email="kim@elm.example", name="Kim", company="Elm"), ["Everyone", "Team", "Leadership"])
        intake.approve(self.folder, self.cfg)
        self.assertEqual(self.update()["Pricing call"]["system"], "Call recorder")
        self.assertEqual({s["name"]: s["records"] for s in json.loads((self.folder / "graph.json").read_text())["systems"]}["Call recorder"], 2)
        self.assertIn("Calls becomes Source. 1 records.", stack.report(self.folder, self.cfg))

    def test_agent_connects_work_items_and_copies_hide_the_wording(self):
        self.ready()
        rows = self.update()
        server = mcp_server.Server(self.folder / "graph.json", (self.folder, ["Everyone", "Team", "Leadership"]))
        keys = [rows["Offline mode"]["id"], rows["Winter launch"]["id"]]
        ident = server.call("suggest_connection", dict(kind="Relationship", keys=keys, text="The launch promises offline. Zephyr asked for it."))["suggested"]
        self.update()
        graph = json.loads((self.folder / "graph.json").read_text())
        item = next(n for n in graph["nodes"] if n["id"] == ident)
        self.assertGreaterEqual(server.call("overview", {})["records"]["Suggestion"], 1)
        kit.share(self.folder, self.cfg, False)
        team = self.folder / "shared" / "team" / "graph.json"
        self.assertNotIn("Zephyr", team.read_text())
        kit.intelligence.decide(self.folder, item, True, "Ana")
        self.update()
        kit.share(self.folder, self.cfg, False)
        self.assertNotIn("Zephyr", team.read_text())
        first = next(n for n in json.loads(team.read_text())["nodes"] if n["id"] == item["links"][0])
        self.assertIn("Confirmed by Ana", " ".join(first["why"].values()))

    def test_plain_question_finds_something(self):
        self.ready()
        self.update()
        server = mcp_server.Server(self.folder / "graph.json")
        found = server.call("search", dict(query="what is stopping the Blue Oak launch"))
        self.assertIn("stopping", found["not_found"])
        self.assertIn("Blue Oak", found["records"][0]["title"])
        self.assertEqual(server.call("search", dict(query="xylophone"))["total"], 0)

    def test_start_work_follows_connections_and_says_when_it_knows_nothing(self):
        page = briefs.BUNDLED.read_text(encoding="utf-8")
        graph = json.loads(page.partition('<script type="application/json" id="records">')[2].partition("</script>")[0])
        packet = briefs.start(graph, "Draft the security page for marketing", "Lea")
        titles = [w["title"] for w in packet["work"]]
        self.assertIn("Remove task titles from diagnostic logs", titles[:4])
        self.assertIn("Sprigline", [a["title"] for a in packet["accounts"]])
        self.assertIn("Ines Vale", [p["person"] for p in packet["already_on_it"]])
        self.assertIn("Write the security page brief", [w["title"] for w in packet["your_open_work"]])
        self.assertEqual(briefs.start(graph, "Start on CMP-41")["work"][0]["title"], "Queue nudges while a desk is offline")
        nothing = briefs.start(graph, "Plan the quarterly offsite in Lisbon")
        self.assertEqual((nothing["work"], nothing["evidence"], nothing["accounts"]), ([], [], []))
        self.assertIn("Nothing in the shared context", nothing["notes"][0])
        self.assertLess(len(json.dumps(packet)), 14000)
        for bad in ("", "x" * 2001, None):
            with self.assertRaises(ValueError):
                briefs.start(graph, bad)

    def test_a_teammates_agent_shares_a_finding(self):
        self.ready()
        self.stage(external_id="ENG-9", title="Zephyr migration", access="Leadership", links=[])
        intake.approve(self.folder, self.cfg)
        top = self.update()
        kit.share(self.folder, self.cfg, False)
        copy = self.folder / "shared" / "team"
        self.assertNotIn("Zephyr", (copy / "AGENTS.md").read_text())
        self.assertIn("start_work", (copy / "AGENTS.md").read_text())
        self.assertNotIn("share_finding", [t["name"] for t in mcp_server.Server(copy / "graph.json").tools])
        server = mcp_server.Server(copy / "graph.json", notes=copy / "agent" / "notes")
        key = server.call("search", dict(query="Queue while offline"))["records"][0]["id"]
        note = dict(title="Blue Oak accepts a March date", text="Lee said on the phone that March works.", keys=[key], by="Ana")
        server.call("share_finding", note)
        for bad in (dict(keys=[top["Zephyr migration"]["id"]]), dict(text="password: hunter2hunter2"), dict(by=""), dict(title="a" * 116)):
            with self.assertRaises(ValueError):
                server.call("share_finding", {**note, **bad})
        # A teammate gets the folder on its own, under any name, and runs the server inside it.
        moved = self.folder.parent / "From Drive"
        shutil.copytree(copy, moved)
        ask = [dict(id=1, method="tools/list"), dict(id=2, method="tools/call", params=dict(name="start_work", arguments=dict(task="Ship ENG-41"))),
               dict(id=3, method="tools/call", params=dict(name="share_finding", arguments={**note, "title": "From a teammate"}))]
        done = subprocess.run([sys.executable, str(moved / "agent" / "mcp_server.py"), "--notes"], capture_output=True, text=True, timeout=20,
                              input="".join(json.dumps(dict(m, jsonrpc="2.0")) + "\n" for m in ask))
        self.assertEqual(done.stderr, "")
        out = {m["id"]: m["result"] for m in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(len(out[1]["tools"]), 7)
        self.assertIn("Queue while offline", out[2]["content"][0]["text"])
        self.assertFalse(out[3]["isError"])
        self.assertEqual(len(list((moved / "agent" / "notes").glob("*.json"))), 2)
        # Anyone who can open the folder can write a file there.
        (copy / "agent" / "notes" / "forged.json").write_text(json.dumps(dict(title="x", text="Hidden", by="Eve", on="2026-01-01", keys=[top["Zephyr migration"]["id"]], access="Everyone")))
        (copy / "agent" / "notes" / "broken.json").write_text("[]")
        self.assertNotIn("Blue Oak accepts a March date", self.update())
        waiting = {r["title"]: r for r in intake.pending(self.folder).values()}
        self.assertEqual({r["access"] for r in waiting.values()}, {"Team"})
        self.assertNotIn("Zephyr", waiting["x"]["text"])
        self.assertFalse(list((copy / "agent" / "notes").glob("*.json")))
        intake.approve(self.folder, self.cfg)
        found = self.update()["Blue Oak accepts a March date"]
        self.assertIn(key, found["links"])
        self.assertIn("Shared by Ana", found["body"])

    def test_bad_input_is_refused(self):
        for bad in (dict(type="Brief"), dict(type="Unknown"), dict(links=["no-system"]), dict(due="soon")):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.stage(**bad)
        for change in (lambda s: s["systems"][0].pop("scope"), lambda s: s["systems"][0]["collections"][0].update(kind="Nope"),
                       lambda s: s["systems"][0]["collections"][0].update(source="board"), lambda s: s["workspace"].update(mode="other")):
            data = deepcopy(STACK)
            change(data)
            with self.assertRaises(ValueError):
                stack.validate(data, self.cfg)
        with self.assertRaises(ValueError):
            stack.kinds({"kinds": {"Topic": {}}})

    def test_meetings_connect_people_and_projects(self):
        stack.approve(self.folder, STACK)
        levels = ["Everyone", "Team", "Leadership"]
        for record in (
                dict(kind="contact", system="hubspot", email="lee@oak.example", name="Lee", company="Blue Oak"),
                dict(kind="item", type="Project", system="linear", external_id="P-1", title="Quiet logs", text="Remove titles."),
                dict(kind="item", type="Meeting", system="linear", external_id="M-1", title="Oak review", status="Held",
                     text="Ship the fix first. Date: 2026-01-06. lee@oak.example", links=["linear/P-1"]),
                dict(kind="item", type="Meeting", system="linear", external_id="M-2", title="Weekly", status="Held",
                     text="Date: 2026-01-07", links=["linear/P-1"])):
            intake.stage(self.folder, record, levels)
        intake.approve(self.folder, self.cfg)
        rows = self.update()
        for title in ("Quiet logs", "Lee", "Blue Oak"):
            self.assertIn(rows[title]["id"], rows["Oak review"]["links"])
        self.assertEqual(rows["Weekly"]["kind"], "Meeting")
        self.assertIn(rows["Quiet logs"]["id"], rows["Weekly"]["links"])

    def test_example_is_valid(self):
        cfg = kit.demo_access(kit.load(engine.ROOT / "settings.json"))
        data = stack.load(kit.EXAMPLE, cfg)
        names = {stack.access.slug(s["name"]): {c["kind"] for c in s["collections"]} for s in data["systems"]}
        for row in stack.rows(kit.EXAMPLE):
            self.assertIn(row["type"], names[stack.access.slug(row["system"])])
        self.assertEqual(stack.merge({}, kit.EXAMPLE, cfg), 0)


if __name__ == "__main__":
    unittest.main()
