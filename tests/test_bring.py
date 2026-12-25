"""Raw exports in, working context out. All companies and people here are invented."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bring
import briefs
import kit
import mcp_server
import recall


class Fresh(unittest.TestCase):
    """An empty company and a folder of exports. No mapping anywhere."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder, self.raw = self.base / "private", self.base / "exports"
        mocked = patch.multiple(kit, PRIVATE=self.folder)
        mocked.start()
        self.addCleanup(mocked.stop)

    def put(self, name, data):
        path = self.raw / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, "argv", ["kit.py", *map(str, args)]), contextlib.redirect_stdout(out):
            kit.main()
        return out.getvalue()

    def graph(self, level=""):
        path = self.folder / "shared" / level / "graph.json" if level else self.folder / "graph.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def record(self, title, level=""):
        return next(n for n in self.graph(level)["nodes"] if n["title"].startswith(title))

    def build(self):
        self.cli("init", "Fernway")
        shown = self.cli("add", self.raw)
        self.cli("add", "--approve")
        return shown


class ShapeTests(Fresh):
    def test_exports_become_records_without_a_mapping(self):
        self.put("hubspot/companies.json", {"results": [{"id": "9001001", "properties": {"name": "Blue Oak", "domain": "oak.example", "hubspot_owner": "ana.ruiz@fernway.example"}}]})
        self.put("hubspot/contacts.csv", "Email,First Name,Last Name,Job Title,Company ID\nlee@oak.example,Lee,Ash,CTO,9001001\n")
        self.put("hubspot/deals.json", [{"hs_object_id": "7001", "dealname": "Oak renewal", "dealstage": "negotiation", "amount": 41000, "closedate": "2027-02-01T00:00:00Z", "company_id": "9001001"}])
        self.put("linear/issues.json", {"data": {"issues": {"nodes": [{"id": "0b1c", "identifier": "ENG-41", "title": "Reports time out", "description": "Over 30 seconds", "state": {"name": "In Progress"},
                                                                       "assignee": {"displayName": "Dev Rao"}, "dueDate": "2027-01-20", "url": "https://linear.example/ENG-41", "labels": {"nodes": [{"name": "backend"}]}}]}}})
        self.put("slack/threads.json", [{"channel": "#oak", "ts": "1767700800.0001", "messages": [{"user": "ana.ruiz", "ts": "1767700800.0001", "text": "Blue Oak hit the timeout again"}, {"user": "dev", "text": "ENG-41 covers it"}]}])
        self.put("jira/export.json", {"issues": [{"key": "OPS-7", "fields": {"summary": "Rotate the certificates", "status": {"name": "To Do"}, "assignee": {"displayName": "Kim Vale"}, "duedate": "2027-01-09"}}]})
        self.put("github/pulls.json", [{"number": 12, "title": "Page the report query", "body": "Fixes ENG-41", "state": "closed", "merged_at": "2026-12-20T10:00:00Z", "html_url": "https://github.com/fernway/app/pull/12", "user": {"login": "devrao"}}])
        self.put("wiki/security.md", "# Security overview\n\nLogs are kept for 30 days.")
        shown = self.build()
        for part in ("companies.json: 1 records, treated as Account", "contacts.csv: 1 records, treated as Contact", "treated as Deal", "treated as Issue", "threads.json: 1 records, treated as Source"):
            self.assertIn(part, shown)
        issue, account = self.record("Reports time out"), self.record("Blue Oak")
        self.assertEqual((issue["ref"], issue["status"], issue["owner"], issue["due"], issue["url"]), ("ENG-41", "In Progress", "Dev Rao", "2027-01-20", "https://linear.example/ENG-41"))
        self.assertIn("Labels: backend", issue["body"])
        self.assertEqual(account["owner"], "Ana Ruiz")
        deal = self.record("Oak renewal")
        self.assertIn(account["id"], deal["links"])  # Through company_id, not through a name.
        self.assertIn("Amount: 41000", deal["body"])
        self.assertEqual(deal["due"], "2027-02-01")
        self.assertIn(account["id"], self.record("Lee Ash")["links"])
        thread = self.record("oak: Blue Oak hit the timeout")
        self.assertIn("ana.ruiz: Blue Oak hit the timeout again", thread["body"])
        self.assertTrue({issue["id"], account["id"]} <= set(thread["links"]))
        self.assertEqual((self.record("Rotate")["ref"], self.record("Rotate")["owner"], self.record("Rotate")["due"]), ("OPS-7", "Kim Vale", "2027-01-09"))
        pull = self.record("Page the report")
        self.assertEqual((pull["status"], pull["ref"]), ("Merged", "fernway/app#12"))
        self.assertIn(issue["id"], pull["links"])
        self.assertIn("30 days", self.record("Security overview")["body"])

    def test_github(self):
        url = "https://github.com/fernway/app"
        self.put("github/issues.json", [{"number": 5, "title": "Charts are blank", "body": "On Safari", "state": "OPEN", "author": {"login": "visitor"}, "assignees": [], "url": url + "/issues/5",
                                         "labels": [{"name": "bug"}], "comments": [{"author": {"login": "kim"}, "body": "Seen it too", "createdAt": "2026-12-01T10:00:00Z"}]}])
        self.put("github/prs-merged.json", [{"number": 9, "title": "Fix blank charts", "body": "Closes #5", "state": "MERGED", "mergedAt": "2026-12-02T10:00:00Z", "author": {"login": "dev"}, "url": url + "/pull/9"}])
        self.build()
        issue, pull = self.record("Charts are blank"), self.record("Fix blank")
        self.assertEqual((issue["kind"], issue["status"], issue.get("owner", "")), ("Issue", "OPEN", ""))
        self.assertIn("Author: visitor", issue["body"])
        self.assertIn("[2026-12-01] kim: Seen it too", issue["body"])
        self.assertEqual((pull["status"], pull["owner"], issue["id"] in pull["links"]), ("Merged", "dev", True))

    def test_hidden_comments_and_code_are_not_secrets(self):
        self.put("github/issues.json", [{"number": 5, "title": "Setup", "url": "https://github.com/fernway/app/issues/5", "body": "Visible <!-- state eyJzdGF0dXMiOiJvayIsInN1bW1hcnkiOjF9 -->\n"
                                         "new Client({ apiKey: process.env.API_KEY })\nBump the npm_and_yarn group with buffer@" + "6.0.3 and `@fernway/ai`. firstToken = firstTokenTime - startTime\npassword: hunter2horse"}])
        self.build()
        body = self.record("Setup")["body"]
        self.assertIn("apiKey: process.env.API_KEY", body)
        for part in ("npm_and_yarn", "buffer@" + "6.0.3", "`@fernway/ai`", "firstTokenTime - startTime"):
            self.assertIn(part, briefs.clean(body))
        self.assertNotIn("eyJz", body)
        self.assertNotIn("hunter2horse", body)

    def test_reading_again_before_a_yes_replaces_what_waits(self):
        self.put("tool/rows.json", [{"id": "a1", "title": "First", "body": "One"}, {"id": "a2", "title": "Second", "body": "Two"}])
        self.put("other/rows.json", [{"id": "b1", "title": "Elsewhere", "body": "Three"}])
        self.cli("init", "Fernway")
        self.cli("add", self.raw, "--level", "Leadership")
        self.put("tool/rows.json", [{"id": "a1", "title": "First", "body": "One"}])
        self.cli("add", self.raw / "tool", "--as", "Issue")  # A new type, one row fewer, another place given.
        self.cli("add", self.raw, "--as", "Issue")
        self.cli("add", "--approve")
        self.assertEqual(sorted((n["title"], n["kind"], n["access"]) for n in self.graph("leadership")["nodes"] if n["title"] in ("First", "Second", "Elsewhere")),
                         [("Elsewhere", "Issue", "Leadership"), ("First", "Issue", "Leadership")])
        self.assertEqual({s["name"] for s in json.loads((self.folder / "stack.json").read_text())["systems"]}, {"tool", "other"})

    def test_what_chat_connectors_really_return(self):
        """Shapes seen in a real setup: Google ids that look like keys, Notion's date fields, rows without a title."""
        ident = "1aB2cD3eF4gH5iJ6" + "kL7mN8oP9qR0sT1uV2wX3yZ4"
        self.put("google-drive/documents.json", [{"id": ident, "title": "Launch brief", "content": "Ship in March.", "createdTime": "2025-01-02T10:00:00Z",
                                                  "modifiedTime": "2026-12-20T10:00:00Z", "viewUrl": "https://docs.example/d/1"}])
        self.put("notion-leadership/applications.json", [{"id": "n1", "Company": "Blue Oak", "Role": "Writer", "Status": "Sent", "date:Sent on:start": "2026-12-01", "date:Sent on:is_datetime": 0},
                                                         {"id": "n2", "Company": "Red Fir", "Role": "Editor", "Status": "Draft"}])
        self.put("notion/posts-tasks.json", [{"id": "n3", "Title": "Teaser", "date:Due date:start": "2027-01-05", "userDefined:URL": "https://notion.example/n3"}])
        self.put("buffer/posts.json", [{"id": "b1", "account": "bo_channel", "text": "Hello there", "status": "scheduled", "dueAt": "2027-01-04T09:00:00Z"}])
        note = self.raw / "notes" / "old plan.md"
        self.put("notes/old plan.md", "The plan from spring.")
        os.utime(note, (1767700800, 1767700800))
        self.put("notes/new.md", "Copied just now.")
        shown = self.build()
        self.assertNotIn("Could not be read", shown)
        self.assertIn("1 documents have no date", shown)
        brief = self.record("Launch brief")
        self.assertEqual((brief["as_of"][-1], brief["url"]), ("2026-12-20", "https://docs.example/d/1"))
        self.assertNotIn(ident, json.dumps(self.graph()))
        sent = self.record("Writer, Blue Oak")
        self.assertEqual((sent["system"], sent["access"], sent["status"]), ("notion", "Leadership", "Sent"))
        self.assertTrue(self.record("Editor, Red Fir"))
        self.assertEqual((self.record("Teaser")["due"], self.record("Teaser")["url"], self.record("Teaser")["access"]), ("2027-01-05", "https://notion.example/n3", "Team"))
        self.assertEqual(self.record("Hello there")["due"], "2027-01-04")
        self.assertEqual((self.record("old plan")["as_of"][-1], "2026" in str(self.record("new").get("as_of"))), ("2026-01-06", False))

    def test_public_addresses_and_placeholders_are_not_secrets(self):
        import briefs
        address, key = "0x" + "a1B2c3D4e5" * 4, "0x" + "a1b2c3d4" * 8
        for text in ("The contract is " + address, "token: " + address, "api_key: YOUR_API_KEY", "token = <your-token-here>", "api key: ${SEARCH_API_KEY}"):
            self.assertEqual(briefs.mask(text), (text, []), text)
        self.assertNotIn(key, briefs.mask("private key: " + key)[0])

    def test_a_project_field_is_no_codename_and_a_real_one_is_announced(self):
        self.put("notion/tasks.json", [{"id": "t1", "Name": "Pick a logo", "Status": "To do", "Project": "Kayak"}, {"id": "3b10e526fab480e0b2acfa30", "Status": "To do", "Project": "Green Boat"}])
        self.put("notion-leadership/pages.json", [{"id": "p1", "title": "Partner terms", "content": "Project: Kayak\nProject: Green Boat\nShares are split."},
                                                  {"id": "p2", "title": "Plan", "content": "We call it Project Juniper."}])
        self.put("slack/threads.json", [{"channel": "#ops", "ts": "1767700800.1", "messages": [{"user": "a", "text": "Who works on Juniper?"}]}])
        self.cli("init", "Fernway")
        self.cli("add", self.raw)
        said = self.cli("add", "--approve")
        self.assertNotIn('"kayak"', said)
        self.assertIn('2 records that mention "juniper" are only in the Leadership copy', said)
        self.assertTrue(self.record("Pick a logo", "team"))
        self.assertNotIn('"green"', said)
        self.assertTrue(self.record("Untitled", "team"))
        self.assertNotIn("Juniper", json.dumps(self.graph("team")))
        self.cli("add", "--open-name", "Juniper")
        self.assertIn("Who works on Juniper", json.dumps(self.graph("team")))
        self.assertNotIn("We call it", json.dumps(self.graph("team")))

    def test_a_plain_question_finds_the_right_tool_and_leaves_out_the_noise(self):
        self.put("gmail/threads.json", [{"id": f"m{n}", "subject": f"Your application to Firm{n}", "date": "2026-12-20", "body": "Unfortunately we chose another candidate." if n < 11 else "Thanks, we will read it."} for n in range(14)])
        self.put("buffer/posts.json", [{"id": "b1", "title": "Your smoke alarm still chirps while you sleep and shows a light", "status": "scheduled"}])
        self.put("notion/pages.json", [{"id": f"p{n}", "title": f"Note {n}", "content": "Project: Kayak\n" + text} for n, text in enumerate(
            ["Pick a harbour.", "Ask for quotes.", "Boat length.", "Paint.", "Ropes.", "Sails.", "Permits.", "Insurance.", "Crew.", "Menu.", "Radio."])])
        self.put("drive/long.md", "Opening words.\n\n" + "\n\n".join(f"Paragraph {n} " + "word " * 300 for n in range(60)) + "\n\nThe last word.")
        self.cli("init", "Fernway")
        self.cli("add", self.raw)
        self.cli("add", "--approve")
        said = self.cli("ask", "Which companies turned me down by email while my list still shows them?")
        self.assertNotIn("smoke alarm", said)
        self.assertIn("gmail holds 14 records", said)
        self.assertNotIn("Already on it", said)
        self.assertNotIn("already_on_it", said)
        self.assertRegex(self.cli("ask", "pick up the Kayak work again"), r"Kayak is in 11 records and \d+ are not shown here")
        first, second = self.cli("find", "unfortunately", "--system", "gmail"), self.cli("find", "unfortunately", "--system", "gmail", "--page", "2")
        self.assertIn("11 records, best first. These are 1 to 8. More: page 2.", first)
        self.assertEqual(len(set(re.findall(r"Firm\d+", first)) | set(re.findall(r"Firm\d+", second))), 11)
        self.assertNotIn("None of these", second)
        self.assertNotIn("Kayak", self.cli("find", "--system", "gmail"))
        self.assertIn("1 records", self.cli("find", "--status", "scheduled"))
        parts = {n["title"]: n["id"] for n in self.graph()["nodes"] if n.get("system") == "drive"}
        self.assertGreater(len(parts), 1)
        start = next(i for t, i in parts.items() if "(part" not in t)
        pages, text = 1, self.cli("open", start)
        while "This text continues" in text:
            pages += 1
            text = self.cli("open", start, "--page", str(pages))
        self.assertIn("The document continues in [" + next(i for t, i in parts.items() if t.endswith("(part 2)")), text)

    def test_reading_again_updates_and_never_duplicates(self):
        self.put("linear/issues.json", [{"identifier": "ENG-1", "title": "Slow search", "state": "Todo"}])
        self.put("docs/plan.csv", "Topic,Notes\nHiring,Two engineers\n")
        self.build()
        self.put("linear/issues.json", [{"identifier": "ENG-1", "title": "Slow search", "state": "Shipped"}])
        self.cli("add", self.raw)
        self.cli("add", "--approve")
        self.assertEqual([n["status"] for n in self.graph()["nodes"] if n["title"] == "Slow search"], ["Shipped"])
        self.assertEqual(sum(n["title"] == "Hiring" for n in self.graph()["nodes"]), 1)
        self.assertIn("shipped", json.loads((self.folder / "settings.json").read_text())["kinds"]["Issue"]["done"])

    def test_restricted_places_stay_out_of_the_team_copy(self):
        self.put("drive/leadership/board.json", [{"id": "1", "title": "Board minutes", "body": "zebraword one"}])
        self.put("drive/docs.json", [{"id": "2", "title": "Memo", "body": "STRICTLY CONFIDENTIAL. zebraword two"}, {"id": "3", "title": "Guide", "body": "All you need to know about zebraword three. The two services do not share one meaning."},
                                     {"id": "7", "title": "Note", "body": "Please don't share this. zebraword seven"}])
        self.put("slack/threads.json", [{"channel": "#hr", "ts": "1767700800.1", "messages": [{"user": "a", "text": "zebraword four"}]}, {"channel": "#three", "ts": "1767700801.1", "messages": [{"user": "a", "text": "zebraword five"}]}])
        self.put("notion/pages.json", [{"id": "5", "title": "Plan", "body": "zebraword six", "visibility": "private"}])
        self.assertIn("look restricted, so only Leadership will see them", self.build())
        team = (self.folder / "shared" / "team" / "graph.json").read_text()
        seen = {w for w in ("one", "two", "three", "four", "five", "six", "seven") if "zebraword " + w in team}
        self.assertEqual(seen, {"three", "five"})
        self.assertIn("zebraword one", (self.folder / "shared" / "leadership" / "graph.json").read_text())

    def test_a_named_circle_is_pointed_out_and_can_be_left_out(self):
        self.put("drive/leadership.json", [{"id": "1", "title": "Claim summary", "body": "CONFIDENTIAL: Ann Lee, Bo Chen only. zebraword one"}, {"id": "2", "title": "Offer memo", "body": "Distribution: Ann Lee, Bo Chen. zebraword two"},
                                           {"id": "3", "title": "Budget", "body": "Ann Lee can only join on Monday. zebraword three"}])
        shown = self.build().partition("name the only people")[2]
        self.assertIn("Claim summary (now Leadership)", shown)
        self.assertIn("Offer memo", shown)
        self.assertNotIn("Budget (", shown)
        self.cli("add", self.raw)
        self.cli("add", "--leave-out", "claim summary", "Offer memo")  # One is waiting again, and both were added before.
        self.cli("add", self.raw)
        self.cli("add", "--approve")
        kept = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in self.folder.rglob("*") if p.is_file())
        self.assertIn("zebraword three", kept)
        self.assertNotIn("zebraword one", kept)
        self.assertNotIn("zebraword two", kept)
        with self.assertRaisesRegex(ValueError, "No waiting or added"):
            self.cli("add", "--leave-out", "Nothing like this")

    def test_secrets_never_get_in(self):
        self.put("slack/threads.json", [{"channel": "#dev", "ts": "1767700800.1", "messages": [{"user": "a", "text": "api_key: sk-" + "fake1234567890abcd for staging"}]}])
        self.assertIn("Secrets were left out", self.build())
        for path in self.folder.rglob("*"):
            if path.is_file():
                self.assertNotIn("fake1234567890abcd", path.read_text(encoding="utf-8", errors="ignore"), path)

    def test_nothing_is_added_before_a_yes(self):
        self.put("linear/issues.json", [{"identifier": "ENG-1", "title": "Slow search"}])
        self.cli("init", "Fernway")
        self.cli("add", self.raw)
        self.assertFalse((self.folder / "graph.json").exists())
        self.assertIn("wait for the person's yes", self.cli("next"))

    def test_odd_input(self):
        self.cli("init", "Fernway")
        for name, data, error in (("a/x.json", "{broken", "not JSON"), ("b/x.pdf", "x", "Nothing to read"), ("c/x.json", "[]", "Nothing to read")):
            self.put(name, data)
            with self.subTest(name), self.assertRaisesRegex(ValueError, error):
                self.cli("add", self.raw / name.split("/")[0])
        self.put("d/issues.json", [{"identifier": "ENG-1", "title": "x" * 400, "description": "y " * 40000}, {"title": None}, {"identifier": "ENG-2", "title": "Zoë <b>&amp;</b>\nlines", "state": None, "labels": [None, 3]}])
        self.assertNotIn("Could not be read:\n  3", self.cli("add", self.raw / "d"))
        self.cli("add", "--approve")
        titles = [n["title"] for n in self.graph()["nodes"]]
        self.assertTrue(any(t.endswith("(part 2)") for t in titles))
        self.assertTrue(any(t.startswith("Zoë") for t in titles))

    def test_an_existing_plan_nobody_approved_stays_unapproved(self):
        import stack
        self.put("linear/issues.json", [{"identifier": "ENG-1", "title": "Slow search"}])
        self.cli("init", "Fernway")
        cfg = json.loads((self.folder / "settings.json").read_text())
        stack.store(self.folder / "stack.json", dict(systems=[dict(name="Gmail", scope="Everything", collections=[dict(name="Inbox", kind="Source")])]))
        self.cli("add", self.raw)
        self.cli("add", "--approve")
        data = stack.load(self.folder, json.loads((self.folder / "settings.json").read_text()))
        self.assertEqual([s["name"] for s in data["systems"]], ["Gmail", "linear"])
        self.assertFalse(stack.approved(self.folder, data))


class GuideTests(Fresh):
    def test_next_leads_from_nothing_to_a_working_setup(self):
        self.assertIn("Which tools or files may I read", self.cli("next"))
        self.cli("init", "Fernway")
        self.assertIn("Save each tool's records", self.cli("next"))
        self.put("linear/issues.json", [{"identifier": "ENG-1", "title": "Slow search", "description": "Takes a minute"}])
        self.cli("add", self.raw)
        self.assertIn("claude mcp add", self.cli("add", "--approve"))
        self.assertIn("Fernway is set up", self.cli("next"))
        self.assertIn("Slow search", self.cli("ask", "fix", "the", "slow", "search"))
        self.assertIn("Takes a minute", self.cli("find", "slow search"))
        self.assertIn("Takes a minute", self.cli("open", self.record("Slow search")["id"]))
        self.assertIn("Slow search", self.cli("ask", "slow search", "--level", "Team"))


class UnlinkedTests(Fresh):
    """A customer describes a problem. The ticket that fixes it never names them."""

    def setUp(self):
        super().setUp()
        self.put("crm/companies.json", [{"id": "c100001", "name": "Blue Oak"}, {"id": "c100002", "name": "Red Fir"}])
        self.put("calls/calls.json", [
            {"id": "k1", "title": "Blue Oak check-in", "date": "2026-12-01", "company": {"id": "c100001", "name": "Blue Oak"},
             "transcript": [{"speaker": "Lee", "text": "Hello, good to see you."}, {"speaker": "Lee", "text": "The monthly export froze again, it stops halfway through a large workspace."}]},
            {"id": "k2", "title": "Red Fir check-in", "date": "2026-12-02", "company": {"id": "c100002", "name": "Red Fir"}, "transcript": [{"speaker": "Jo", "text": "We want Spanish invoices."}]}])
        noise = [{"identifier": f"ENG-{n}", "title": t, "state": "Todo"} for n, t in enumerate(("Update the login page", "Rename settings menu", "Dark theme for charts", "Remove old flags", "Faster unit tests",
                                                                                                "Keyboard help", "New signup form", "Tidy the footer", "Archive stale rooms", "Better empty states"), 50)]
        self.put("linear/issues.json", [{"identifier": "ENG-7", "title": "Export freezes on large workspaces", "state": "In Review", "assignee": "Dev Rao"},
                                        {"identifier": "ENG-8", "title": "Spanish invoices", "state": "Backlog"}, {"identifier": "ENG-9", "title": "Export froze on a large workspace", "state": "Done"}, *noise])
        self.build()

    def test_problem_leads_to_the_fix_with_both_quotes(self):
        got = briefs.start(self.graph(), "Prepare the Blue Oak renewal")
        self.assertEqual([m["ref"] for m in got["may_matter"]], ["ENG-7"])
        found = got["may_matter"][0]
        self.assertIn("froze again", found["because"]["says"])
        self.assertEqual(found["owner"], "Dev Rao")
        other = briefs.start(self.graph(), "Prepare the Red Fir renewal")["may_matter"]
        self.assertEqual([(m["ref"], m["owner"]) for m in other], [("ENG-8", "nobody")])

    def test_owner_learns_which_customer_waits(self):
        mine = briefs.start(self.graph(), "What is on my plate?", "Dev Rao")["your_open_work"]
        self.assertEqual([c["title"] for c in mine[0]["customers_who_raised_it"]], ["Blue Oak"])

    def test_search_quotes_the_passage_that_matches(self):
        found = mcp_server.Server(self.folder / "graph.json").call("search", dict(query="monthly export frozen"))
        self.assertIn("froze again", " ".join(r["says"] for r in found["records"][:3]))
        self.assertIn("frozen", found["not_found"])


class RecallTests(unittest.TestCase):
    def test_word_forms_meet(self):
        for a, b in (("alerts", "alert"), ("alerting", "alert"), ("policies", "policy"), ("thirty", "30"), ("organisation", "organization"), ("freezes", "freeze"), ("shipped", "ship"), ("delays", "delayed")):
            self.assertEqual(recall.stem(a), recall.stem(b), (a, b))
        self.assertNotEqual(recall.stem("price"), recall.stem("print"))

    def test_passages_keep_every_word(self):
        text = "\n".join(f"Line {i}. " + "word " * (i * 7 % 160) + f"end{i}" for i in range(60))
        self.assertEqual("".join(" ".join(recall.passages(text)).split()), "".join(text.split()))


if __name__ == "__main__":
    unittest.main()
