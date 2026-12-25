"""Secrets, access levels and finding things. Each test is a problem seen in a stress test. Everything is fictional."""
import json
import unittest

import access
import briefs
import engine
import intake
import kit
import mcp_server
import stack
from test_access import Workspace
from test_stack import Company

LEVELS = access.DEFAULTS["levels"]
KEY = "Qz7rT1xLw9PbV3nK"


def node(ident, kind, title, body="", links=(), **more):
    return dict(id=ident, kind=kind, title=title, body=body, links=list(links), status=more.pop("status", "Review"), url="", **more)


class SecretTests(Workspace):
    def source(self, text, **more):
        return dict(kind="source", system="Slack", external_id="C1/1", title="Relay thread", text=text) | more

    def test_values_are_removed_however_they_are_labelled(self):
        for text in (f"api_key: {KEY}", f"api_key value: {KEY}", f"the API key for staging is {KEY}", f"use {KEY} as the api key",
                     f'{{"apiKey": "{KEY}"}}', f"| password | {KEY} |", f"Password\n{KEY}", f"password — {KEY}", "password: hunter",
                     f"Authorization: Bearer {KEY}", f"https://app.example/cb?token={KEY}&x=1", f"https://bob:{KEY}@host.example/db",
                     f"RELAY_API_KEY={KEY}", f"client_secret = '{KEY}'", "the passcode is 77-Tulip!", f"the thing you asked for: {KEY}", f"pass: {KEY}",
                     f"DB_PASS={KEY}", f"login lee / {KEY}", f"creds: lee:{KEY}", f"Passwort: {KEY}", f"contraseña: {KEY}", f"key: {KEY}", "port: 443\\napi_key: TEST-FAKE-1234\\nretry: 30".replace("TEST-FAKE-1234", KEY), "PIN: 482913"):
            clean, kinds = briefs.mask(text)
            self.assertTrue(kinds, text)
            for hidden in (KEY, "hunter", "Tulip", "482913"):
                self.assertNotIn(hidden, clean, text)
            self.assertEqual(briefs.mask(clean), (clean, []), "masking twice changes nothing")

    def test_known_key_formats_need_no_label(self):
        for value in ("sk-" + "a1B2" * 8, "ghp_" + "a1B2" * 9, "AKIA" + "ABCD1234EFGH5678", "xoxb-" + "12345678-abcdefgh", "ntn_" + "a1B2" * 10,
                      "eyJ" + "hbGciOiJI" + ".eyJ" + "zdWIiOiIx" + "." + "dozjgNryP4J3",
                      "-----BEGIN RSA PRIVATE" + " KEY-----\nabc\ndef\n-----END RSA PRIVATE" + " KEY-----"):
            clean, kinds = briefs.mask("before " + value + " after")
            self.assertTrue(kinds, value)
            self.assertNotIn(value[8:20], clean)
            self.assertTrue(clean.startswith("before ") and clean.endswith(" after"))

    def test_ordinary_sentences_are_left_alone(self):
        for text in ("Session token: refresh fails after an hour", "The password reset link never arrives", "api_key: missing in the header",
                     "We rotated every secret last week", "Authorization: who signs this off?", "SSO tokens expire in 24 hours", "Token is TSL-412",
                     "ARR is $286k/yr on a 3-year term", "https://linear.example/issue/TSL-412", "id 32f0c1d2e3f4a5b6c7d8e9f0a1b2c3d4", "Pass: 12 of 14 checks",
                     "https://drive.example/file/d/1aB2cD3eF4gH5iJ6kL7mN8/view", "TemperatureSensorModel220 ships", "Compass 2026 launch"):
            self.assertEqual(briefs.mask(text), (text, []))

    def test_record_is_kept_and_the_admin_is_told(self):
        cfg = kit.load(self.folder / "settings.json")
        intake.stage(self.folder, self.source(f"Red Fir cannot connect. api_key value: {KEY}", url=f"https://x.example/?token={KEY}"), LEVELS)
        told = intake.report(self.folder)
        self.assertIn("Relay thread", told)
        self.assertIn("password manager", told)
        intake.approve(self.folder, cfg)
        (self.folder / "inbox" / "dropped.md").write_text(f"# Dropped by hand\n\n2026-01-05 Blue Oak password: {KEY}\n")
        kit.run("run")
        self.assertIn("Red Fir cannot connect", self.row("Relay thread")["body"])
        self.assertIn("password", self.row("Dropped by hand")["body"])
        for p in self.folder.rglob("*"):
            if p.is_file() and p.name != "dropped.md":
                self.assertNotIn(KEY.encode(), p.read_bytes(), p)
        self.assertTrue(any(not ok and "password manager" in line for ok, line in kit.doctor()))
        # Once the original is cleaned up and read again, the reminder goes away.
        (self.folder / "inbox" / "dropped.md").unlink()
        intake.stage(self.folder, self.source("Red Fir cannot connect."), LEVELS)
        self.assertNotIn("password manager", intake.report(self.folder))

    def test_agent_hears_that_something_was_left_out(self):
        server = mcp_server.Server(self.folder / "graph.json", intake=(self.folder, LEVELS))
        out = server.call("stage_record", dict(record=self.source(f"password: {KEY}")))
        self.assertIn("Tell the admin", json.dumps(out))
        self.assertNotIn(KEY, json.dumps(out))

    def test_one_secret_does_not_hide_a_record(self):
        self.assertEqual(briefs.clean(f"Go live Friday. password: {KEY} Call Lee."), "Go live Friday. password: [secret removed] Call Lee.")


class NotionSecretTests(Company):
    def test_notion_row_with_a_secret_is_kept_without_it(self):
        self.ready()
        self.pages[next(iter(self.pages))][0]["properties"]["Notitie"]["rich_text"][0]["plain_text"] = f"After ENG-41. api key is {KEY}"
        row = self.update()["Brief the Blue Oak launch"]
        self.assertIn("After ENG-41", row["body"])
        for p in self.folder.rglob("*"):
            if p.is_file():
                self.assertNotIn(KEY.encode(), p.read_bytes(), p)
        self.assertIn("password manager", stack.report(self.folder, self.cfg))


class LevelTests(Company):
    def level(self, title):
        return self.update()[title]["access"]

    def put(self, lower=(), **record):
        key = self.stage(**record)
        intake.approve(self.folder, self.cfg, lower=lower)
        return key

    def test_reading_again_never_lowers_a_level(self):
        self.ready()
        for kind in (dict(), dict(kind="source", system="drive", external_id="d1", title="Reorg plan", text="Support moves.")):
            def put(lower=(), **more):
                record = {**kind, **more} if kind else dict(title="Zephyr", **more)
                if kind:
                    key = intake.stage(self.folder, record, LEVELS)
                    intake.approve(self.folder, self.cfg, lower=lower)
                    return key
                return self.put(lower, **record)
            title = kind.get("title", "Zephyr")
            key = put(access="Leadership")
            put()
            self.assertEqual(self.level(title), "Leadership")
            put(access="Team")
            self.assertEqual(self.level(title), "Leadership")
            # Only naming the record lowers it.
            put(lower=[key], access="Team")
            self.assertEqual(self.level(title), "Team")
            put()
            self.assertEqual(self.level(title), "Team")

    def test_waiting_record_keeps_its_level_and_the_admin_sees_the_request(self):
        self.ready()
        self.stage(title="Zephyr", access="Leadership")
        self.stage(title="Zephyr", access="Everyone")
        self.assertIn("asks to go from Leadership to Everyone", intake.report(self.folder))
        intake.approve(self.folder, self.cfg)
        self.assertEqual(self.level("Zephyr"), "Leadership")

    def test_contact_keeps_its_level(self):
        self.ready()
        person = dict(kind="contact", system="hubspot", email="kai@fir.example", name="Kai")
        for more in (dict(access="Leadership"), {}):
            intake.stage(self.folder, person | more, LEVELS)
            intake.approve(self.folder, self.cfg)
        self.assertEqual(self.level("Kai"), "Leadership")

    def test_approved_level_of_a_tool_applies_when_the_agent_leaves_it_out(self):
        plan = json.loads(json.dumps(stack.read(self.folder / "stack.json")))
        plan["systems"].append(dict(name="Drive", scope="Board folder.", collections=[dict(name="Board", kind="Source", access="Leadership")]))
        self.write("stack.json", plan)
        stack.approve(self.folder, plan)
        for more in ({}, dict(access="Team")):
            intake.stage(self.folder, dict(kind="source", system="drive", external_id="b" + str(len(more)), title=f"Minutes {len(more)}", text="Budget.") | more, LEVELS)
        intake.approve(self.folder, self.cfg)
        rows = self.update()
        self.assertEqual([rows[t]["access"] for t in ("Minutes 0", "Minutes 1")], ["Leadership"] * 2)


class RestrictedWorkTests(unittest.TestCase):
    def resolve(self, *rows):
        access.resolve(rows, {}, {})
        return {n["id"]: n["access"] for n in rows}

    def test_records_that_name_or_link_a_restricted_project_follow_it(self):
        got = self.resolve(
            node("item-p", "Project", "Project Juniper", "Buy Coldspring", ["item-back"], access="Leadership", ref="PRJ-9"),
            node("item-linked", "Issue", "Import their sensors", "Needed soon", ["item-p"]),
            node("item-back", "Issue", "Map their accounts", "Quiet work"),
            node("source-name", "Source", "platform", "Anyone know what juniper is?"),
            node("source-code", "Source", "standup", "Waiting on PRJ-9"),
            node("source-plain", "Source", "lunch", "Pizza on Friday"),
            node("item-plain", "Issue", "Fix login", "Broken"),
            node("account-a", "Account", "Blue Oak"))
        self.assertEqual({k for k, v in got.items() if v == "Leadership"}, {"item-p", "item-linked", "item-back", "source-name", "source-code"})

    def test_a_restricted_note_does_not_hide_the_customer_or_its_work(self):
        got = self.resolve(node("account-a", "Account", "Blue Oak"), node("item-t", "Issue", "Fix login", links=["account-a"]),
                           node("source-s", "Source", "Legal claim", "Blue Oak", ["account-a", "item-t"], access="Leadership"))
        self.assertEqual((got["account-a"], got["item-t"]), ("Team", "Team"))

    def test_common_words_in_a_title_do_not_restrict_everything(self):
        got = self.resolve(node("item-p", "Task", "Plan", access="Leadership"), node("item-q", "Project", "Project Team", access="Leadership"),
                           node("source-s", "Source", "Sync", "The plan is that the team ships"))
        self.assertEqual(got["source-s"], "Team")


class FindingThings(unittest.TestCase):
    def server(self, *rows):
        graph = dict(company="Fjord", updated="2026-12-23", nodes=list(rows))
        server = mcp_server.Server(None)
        server.graph = lambda: graph
        return server

    def test_owner_is_a_name_everywhere(self):
        for given, shown in (("anand.iyer@fjord.example", "Anand Iyer"), ("Ana Ruiz <ana@fjord.example>", "Ana Ruiz"), ("Dan Whitlock", "Dan Whitlock"),
                             ("ana.ruiz@fjord.example, bo_lind@fjord.example", "Ana Ruiz, Bo Lind"), ("", "")):
            self.assertEqual(briefs.owner(given), shown)
        server = self.server(node("item-d", "Deal", "Oak renewal", owner="daniel.osei@fjord.example"))
        for call in (("record", dict(key="item-d")), ("search", dict(owner="Daniel Osei")), ("search", dict(owner="daniel.osei@fjord.example")),
                     ("search", dict(query="osei")), ("start_work", dict(task="Oak renewal"))):
            self.assertIn("Daniel Osei", json.dumps(server.call(*call)), call)
        self.assertNotIn("fjord.example", json.dumps(server.call("start_work", dict(task="Oak renewal"))))

    def test_person_is_matched_by_whole_names(self):
        rows = [node("item-" + str(i), "Issue", "Job " + str(i), owner=o) for i, o in enumerate(("Dan Whitlock", "Jordan Pike", "daniel.osei@fjord.example"))]
        mine = lambda who: [w["title"] for w in self.server(*rows).call("start_work", dict(task="Job list", person=who))["your_open_work"]]
        self.assertEqual((mine("Dan"), mine("dan whitlock"), mine("Daniel Osei"), mine("Jordan Pike")), (["Job 0"], ["Job 0"], ["Job 2"], ["Job 1"]))

    def test_long_searches_stay_small(self):
        rows = [node(f"source-{i}", "Source", f"Kiln report {i}", "The kiln ran hot. " * 60) for i in range(30)]
        got = self.server(*rows).call("search", dict(query="kiln", limit=30))
        self.assertEqual((got["total"], len(got["records"]), len(got["weaker_matches"])), (30, 8, 22))

    def test_long_record_can_be_read_to_the_end(self):
        body = "\n".join(f"line {i} small talk" for i in range(900)) + "\nDECIDED: residency in writing"
        server = self.server(node("source-a", "Source", "Long call", body))
        first = server.call("record", dict(key="source-a"))
        self.assertGreater(first["pages"], 1)
        self.assertIn("page 2", first["more"])
        pages = [server.call("record", dict(key="source-a", page=p)) for p in range(1, first["pages"] + 1)]
        self.assertEqual("\n".join(p["text"] for p in pages), body)
        self.assertNotIn("more", pages[-1])
        for bad in (0, first["pages"] + 1, "2", True):
            with self.assertRaises(ValueError):
                server.call("record", dict(key="source-a", page=bad))
        short = server.call("record", dict(key="source-a")) and self.server(node("source-b", "Source", "Short", "Hi")).call("record", dict(key="source-b"))
        self.assertNotIn("more", short)
        one = self.server(node("source-c", "Source", "One line", "word " * 8000)).call("record", dict(key="source-c", page=3))
        self.assertTrue(one["text"])

    def test_ticket_code_finds_the_ticket_first(self):
        server = self.server(node("item-a", "Issue", "Alerts arrive late", "Under load", ref="TSL-412"), node("item-b", "Issue", "EU residency", "No owner", ref="TSL-431"),
                             node("source-a", "Source", "TSL-412 TSL-412 standup", "TSL-412 is in review"))
        found = server.call("search", dict(query="tsl-412"))["records"]
        self.assertEqual([r["id"] for r in found], ["item-a", "source-a"])
        self.assertEqual(found[0]["ref"], "TSL-412")
        self.assertEqual([r["id"] for r in server.call("search", dict(query="TSL-431"))["records"]], ["item-b"])

    def test_busy_customer_still_has_evidence_and_work(self):
        for size in (5, 20, 80, 400):
            calls = [node(f"source-{i:03}", "Source", f"Call {i}", f"Imported from Gong, 2026-{i % 12 + 1:02}-{i % 28 + 1:02}\n\nWe talked.", ["account-a"]) for i in range(size)]
            got = briefs.start(dict(company="F", nodes=[node("account-a", "Account", "Oakhurst Grocers"), *calls,
                               node("item-x", "Issue", "Gateway drops out", "Broken", ["account-a"], status="Open")]), "Prepare the Oakhurst Grocers renewal")
            self.assertEqual(len(got["evidence"]), min(size, 6), size)
            self.assertIn("Gateway drops out", [w["title"] for w in got["work"]], size)
            self.assertNotIn("No call, note", str(got["notes"]))
            if size > 6:
                self.assertIn(f"{size} calls, notes or documents", str(got["notes"]))
        newest = sorted((n["body"][20:30] for n in calls), reverse=True)[:3]
        shown = [next(n for n in calls if n["id"] == e["id"])["body"][20:30] for e in got["evidence"]]
        self.assertEqual(shown[:3], newest)
