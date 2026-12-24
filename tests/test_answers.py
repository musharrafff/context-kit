"""Finding records, dates, old data and project names. Everything here is fictional."""
from datetime import date, timedelta
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import access
import briefs
import home
import kit
import mcp_server
import stack
from test_access import Workspace
from test_guardrails import node

ago = lambda days: (date.today() - timedelta(days=days)).isoformat()
us = lambda day: f"{day[5:7]}/{day[8:]}/{day[2:4]}"


def said(ident, title, text, days, links=(), **more):
    return node(ident, "Source", title, f"# {title}\n\nImported from Slack, {ago(days)}\n\n{text}", links, **more)


def company():
    """A busy customer whose real problem sits in a ticket and two notes that never name the customer."""
    rows = [node("account-oak", "Account", "Oak Foods", "A customer."),
            node("item-41", "Issue", "Notifications arrive after the event", "Queue backs up under load.", status="In progress", ref="RLY-41", owner="Dev"),
            said("source-freeze", "releases", "RLY-41 misses the window. Nothing ships between 18 December and 4 January.", 3),
            said("source-claim", "Oak claim options", "Three ways to settle the spoiled delivery.", 9, ["account-oak"]),
            said("source-memo", "Price decision", "The sensor price moves to 44 dollars in April.", 20)]
    rows += [said(f"source-call{i}", f"Call {i}", "Oak Foods renewal call. Lee repeated that RLY-41 has to be fixed." if i < 7 else "Oak Foods renewal call.", 10 + i, ["account-oak"])
             for i in range(9)]
    return rows + [said(f"source-noise{i}", f"Standup {i}", "Office plants, lunch and parking.", 5) for i in range(30)]


class Graphs(unittest.TestCase):
    def graph(self, rows, **more):
        return dict(company="Team", nodes=rows, updated=date.today().isoformat() + "T08:00:00+00:00", home=dict(review_days=90)) | more

    def server(self, rows, **more):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        path = Path(root.name) / "graph.json"
        path.write_text(json.dumps(self.graph(rows, **more)), encoding="utf-8")
        return mcp_server.Server(path)


class FindingTests(Graphs):
    def test_start_work_hands_over_what_it_left_out(self):
        out = self.server(company()).call("start_work", dict(task="Prepare the Oak Foods renewal"))
        first = json.dumps({k: v for k, v in out.items() if k != "search_next"})
        self.assertNotIn("source-claim", first, "the packet is full of newer calls")
        self.assertTrue(1 <= len(out["search_next"]) <= 3)
        found = {r["id"] for s in out["search_next"] for r in s["finds"]}
        self.assertIn("source-claim", found)
        everything = first + json.dumps(out["search_next"])
        for ident in ("item-41", "source-freeze"):
            self.assertIn(ident, everything)
        self.assertLess(len(json.dumps(out["search_next"])), 3500)

    def test_every_suggested_search_works_when_an_agent_runs_it(self):
        server = self.server(company())
        for task in ("Prepare the Oak Foods renewal", "Is the sensor price going up in April", "What ships between December and January"):
            for step in server.call("start_work", dict(task=task))["search_next"]:
                got = [r["id"] for r in server.call("search", dict(query=step["query"], limit=50))["records"]]
                self.assertTrue(step["finds"])
                self.assertTrue({r["id"] for r in step["finds"]} <= set(got), step["query"])

    def test_other_wordings_find_each_record(self):
        """The free check. No model needed: each record has to show up near the top for words a person would use."""
        server = self.server(company())
        for query, ident in (("RLY-41", "item-41"), ("notifications event", "item-41"), ("oak claim", "source-claim"), ("price", "source-memo"), ("ships december", "source-freeze")):
            got = [r["id"] for r in server.call("search", dict(query=query))["records"]][:5]
            self.assertIn(ident, got, query)

    def test_agents_are_told_to_search_again(self):
        server = self.server(company())
        told = [server.handle(dict(id=1, method="initialize"))["result"]["instructions"], server.call("start_work", dict(task="Oak Foods"))["next"],
                server.call("search", dict(query="xylophone"))["empty"], kit.AGENT_RULE, home.AGENTS, home.RULE]
        for text in told:
            self.assertRegex(text, r"(?i)before you say")
        self.assertEqual(server.call("start_work", dict(task="xylophone quartet"))["search_next"], [])


class DateTests(Graphs):
    def test_evidence_carries_its_date_and_the_original(self):
        rows = [node("account-oak", "Account", "Oak Foods"),
                dict(said("source-a", "Older", "Oak Foods paused.", 40, ["account-oak"]), url="https://chat.example/C1/p1"),
                dict(said("source-b", "Newer", "Oak Foods signed.", 4, ["account-oak"]), url="https://notion.example/copy", origin="https://chat.example/C1/p2")]
        server = self.server(rows)
        brief = server.call("brief", dict(key="account-oak"))
        self.assertEqual([(e["id"], e["date"], e["link"]) for e in brief["evidence"]],
                         [("source-b", ago(4), "https://chat.example/C1/p2"), ("source-a", ago(40), "https://chat.example/C1/p1")])
        self.assertEqual({e["date"] for e in server.call("start_work", dict(task="Oak Foods"))["evidence"]}, {ago(4), ago(40)})
        self.assertEqual(server.call("record", dict(key="source-a"))["date"], ago(40))
        self.assertEqual(server.call("search", dict(query="paused"))["records"][0]["link"], "https://chat.example/C1/p1")
        self.assertNotIn("OLD DATA", json.dumps(brief))

    def test_link_never_carries_a_secret_or_another_kind_of_address(self):
        key = "Qz7rT1xLw9PbV3nK"
        self.assertNotIn(key, briefs.source_link(dict(url=f"https://x.example/a?token={key}")))
        for bad in ("javascript:alert(1)", "file:///Us" "ers/lee/x", "https://x.example/a b", "https://x.example/" + "a" * 600, None):
            self.assertEqual(briefs.source_link(dict(url=bad)), "")

    def test_old_record_gets_a_bare_bold_warning(self):
        line = lambda row: briefs.dates(row, self.graph([])).get("warning")
        old = said("source-a", "Old", "Text", 200)
        self.assertEqual(line(old), f"**OLD DATA - Last Updated {us(ago(200))}**")
        self.assertEqual(line(dict(old, verified_by="Lee", verified_on=ago(120), review_state="Expired")), f"**OLD DATA - Last Verified {us(ago(120))}**")
        self.assertIsNone(line(dict(old, verified_by="Lee", verified_on=ago(5), review_state="Checked")))
        self.assertIsNotNone(line(dict(old, verified_by="Lee", verified_on=ago(5), review_state="Disputed")))
        self.assertIsNone(line(said("source-a", "New", "Renewed. The last one ended 2019-01-01.", 3)))
        task = node("item-1", "Task", "Tidy up", f"Date: {ago(300)}")
        self.assertIsNone(line(task), "an issue may have been opened long ago and still be current")
        self.assertEqual(line(dict(task, modified=ago(100))), f"**OLD DATA - Last Modified {us(ago(100))}**")
        self.assertIsNone(line(node("source-b", "Source", "No date", "Nothing says when.")))

    def test_old_snapshot_and_silent_tool_are_called_out(self):
        systems = [dict(name="CRM", through=ago(30) + "T01:00:00+00:00", every_hours=24), dict(name="Chat", through=ago(1) + "T01:00:00+00:00", every_hours=24),
                   dict(name="Finance", through=ago(30) + "T01:00:00+00:00", every_hours=24 * 30), dict(name="New", through="", every_hours=24)]
        server = self.server(company(), systems=systems)
        for name, args in (("start_work", dict(task="Oak Foods")), ("search", dict(query="oak")), ("overview", {}), ("brief", dict(key="account-oak")), ("record", dict(key="item-41"))):
            self.assertEqual(server.call(name, args)["warnings"], [f"**OLD DATA - CRM - Last Updated {us(ago(30))}**"], name)
        late = self.graph(company(), updated=ago(12) + "T08:00:00+00:00")
        self.assertEqual(briefs.stale(late), [f"**OLD DATA - Last Updated {us(ago(12))}**"])
        self.assertEqual(briefs.stale(dict(late, demo=True)), [], "the example does not grow old")

    def test_page_shows_its_date_and_silent_tools_in_bold(self):
        p = home.plan([], {"company": "Team"}, systems=[dict(name="CRM", through=ago(30), every_hours=24)])
        blocks = [b["paragraph"]["rich_text"] for b in home.blocks(p, lambda t: None) if b["type"] == "paragraph" and b["paragraph"]["rich_text"]]
        text = {r["text"]["content"]: r.get("annotations", {}) for b in blocks for r in b}
        self.assertIn(f"Last updated {us(date.today().isoformat())}.", text)
        self.assertEqual(text[f"OLD DATA - CRM - Last Updated {us(ago(30))}"], {"bold": True})
        self.assertIn("OLD DATA - Last Updated MM/DD/YY", home.AGENTS)

    def test_map_and_workspace_count_the_days_themselves(self):
        for name in ("map", "workspace"):
            page = (kit.ROOT / "ui" / (name + ".html")).read_text(encoding="utf-8")
            self.assertIn("'OLD DATA - '", page)
            self.assertIn("oldRecord(n)", page)


class MaskTests(unittest.TestCase):
    def test_ordinary_text_with_a_slash_or_dates_survives(self):
        for text in ("ARR is $286k/yr", "Support is 24/7 for P1/P2", "dd/mm/yyyy, min/max and TMS/WMS", "POST /v2/readings returns 503", "9/10 NPS", "$44/sensor/month",
                     "Moved from 2026-11-28 to 2026-11-29", "2026-11-28 2026-11-29 2026-12-01", "Plans for 2025 2026 2027", "gong-20261215-0394", "@dana agreed", "10@$44"):
            self.assertEqual(briefs.clean(text), text)

    def test_addresses_links_folders_and_numbers_stay_hidden(self):
        for text in ("lee@oak.example", "(lee@oak.example)", "lee@oak.example: hello", '"lee@oak.example","x"', "mailto:lee@oak.example", "https://oak.example/a?b=1", "www.oak.example/a",
                     "see /Us" "ers/oak/notes", "~/oak/notes", "C:\\Us" "ers\\oak", "C:/oak/x", "file:///oak", "+1 222 555 0100", "2025550100", "(202) 555-0100 ext", "2024 555 0100", "0049 30 1234 5678"):
            out = briefs.clean(text)
            self.assertIn("[redacted]", out, text)
            self.assertNotRegex(out, r"oak|555|1234")


class NameTests(Workspace):
    def cfg(self, **more):
        cfg = kit.load(self.folder / "settings.json")
        cfg["access"] = {**access.options(cfg), **more}
        return cfg

    def rows(self, *more):
        return [node("source-plan", "Source", "Project Juniper briefing", "We buy a smaller company.", access="Leadership"),
                node("source-chat", "Source", "platform", "Leave room in the schema for the juniper data."),
                node("item-7", "Issue", "Schema for Juniper", "Extra column."),
                node("source-other", "Source", "lunch", "The junipers outside need water."), *more]

    def levels(self, rows, cfg):
        return {n["id"]: n["access"] for n in access.resolve(rows, {}, cfg)}

    def test_name_from_a_restricted_document_is_hidden_everywhere(self):
        got = self.levels(self.rows(), self.cfg())
        self.assertEqual((got["source-chat"], got["item-7"], got["source-other"]), ("Leadership", "Leadership", "Team"))

    def test_open_projects_and_ordinary_words_are_left_alone(self):
        rows = self.rows(node("item-8", "Project", "Project Juniper", "Our garden."))
        self.assertEqual(self.levels(rows, self.cfg())["source-chat"], "Team")
        self.assertEqual(self.levels(self.rows(), self.cfg(open_names=["Juniper"]))["source-chat"], "Team")
        rows = [node("source-plan", "Source", "Project Timeline", "Project Management and Project Status.", access="Leadership"), node("source-chat", "Source", "x", "The timeline and status.")]
        self.assertEqual(self.levels(rows, self.cfg())["source-chat"], "Team")
        with self.assertRaises(ValueError):
            access.options(dict(access=dict(open_names="Juniper")))

    def test_a_common_word_is_reported_instead_of_hiding_half_the_company(self):
        rows = self.rows(*(node(f"source-j{i}", "Source", f"note {i}", "Water the juniper.") for i in range(15)))
        self.assertEqual(self.levels(rows, self.cfg())["source-j1"], "Team")
        self.assertRegex(access.checklist(self.folder, self.cfg(), rows), r"Juniper: Leadership\. NOT hidden, because 1\d wider records")

    def test_admin_sees_the_names_and_the_near_misses(self):
        rows = self.rows(*(node(f"source-b{i}", "Source", f"board {i}", "We met with Coldspring twice.", access="Leadership") for i in range(2)),
                         node("source-leak", "Source", "thread", "They said Coldspring uses another format."))
        access.resolve(rows, {}, self.cfg())
        text = access.checklist(self.folder, self.cfg(), rows)
        self.assertIn("- Juniper: Leadership", text)
        self.assertRegex(text, r"Nothing is hidden for these.*Coldspring")

    def test_departments_keep_the_name_with_whoever_introduced_it(self):
        cfg = self.cfg(departments=dict(HR={}, Legal={}))
        both = lambda: [node("source-hr", "Source", "Project Juniper people", "x", access="HR"), node("source-legal", "Source", "Project Juniper contract", "x", access="Legal"),
                node("source-chat", "Source", "x", "About juniper.")]
        self.assertEqual(self.levels(both()[1:], cfg)["source-chat"], "Legal")
        self.assertEqual(self.levels(both(), cfg)["source-chat"], access.ADMIN)

    def test_no_shared_copy_holds_the_name(self):
        lead = self.folder / "inbox" / "Leadership"
        lead.mkdir(parents=True, exist_ok=True)
        (lead / "plan.md").write_text(f"# Project Juniper briefing\n\n{ago(2)} We buy a smaller company.\n")
        (self.folder / "inbox" / "chat.md").write_text(f"# platform\n\n{ago(1)} Leave room for the juniper data.\n")
        kit.run("run")
        kit.share(self.folder, kit.load(self.folder / "settings.json"), False)
        for level, there in (("team", False), ("everyone", False), ("leadership", True)):
            text = "".join(p.read_text(encoding="utf-8") for p in (self.folder / "shared" / level).rglob("*") if p.is_file() and p.suffix in (".json", ".html", ".md"))
            self.assertEqual("juniper" in text.casefold(), there, level)


if __name__ == "__main__":
    unittest.main()
