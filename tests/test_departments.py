"""Optional departments: two groups that may not see each other's records. Everything is fictional."""
import io
import json
import unittest
from unittest.mock import patch

import access
import intake
import kit
import mcp_server
import stack
from test_access import Workspace

HR, SALES = "Quillon", "Marrowby"  # Words that exist only in one department's records.


class Terminal(io.StringIO):
    def isatty(self):
        return True


def config(**departments):
    return dict(access=dict(access.DEFAULTS, departments=departments))


class RuleTests(unittest.TestCase):
    def test_off_unless_asked_for(self):
        self.assertEqual(access.names({}), ["Everyone", "Team", "Leadership"])
        self.assertEqual(access.copies({}), ["Everyone", "Team", "Leadership"])

    def test_who_sees_what(self):
        cfg = config(HR={}, Sales=dict(top=True))
        sees = lambda copy: {v for v in access.names(cfg) if access.visible(v, copy, cfg)}
        self.assertEqual(sees("Everyone"), {"Everyone"})
        self.assertEqual(sees("Team"), {"Everyone", "Team"})
        self.assertEqual(sees("HR"), {"Everyone", "Team", "HR"})
        self.assertEqual(sees("Sales"), {"Everyone", "Team", "Sales"})
        self.assertEqual(sees("Leadership"), {"Everyone", "Team", "Leadership", "Sales"})
        self.assertNotIn(access.ADMIN, access.copies(cfg))

    def test_two_restrictions_keep_both(self):
        names = access.names(config(HR={}, Sales=dict(top=True), Legal=dict(top=True)))
        for given, want in ((("Team", "HR"), "HR"), (("HR", "Sales"), access.ADMIN), (("HR", "Leadership"), access.ADMIN), (("Sales", "Leadership"), "Leadership"),
                            (("Sales", "Legal"), "Leadership"), (("HR", access.ADMIN), access.ADMIN), (("hr", "", "Everyone"), "HR"), (("HR", "Nonsense"), access.ADMIN)):
            self.assertEqual(access.strictest(given, names), want, given)
            self.assertEqual(access.strictest(given[::-1], names), want, given)

    def test_bad_settings_are_refused(self):
        for bad in ({"Team": {}}, {"": {}}, {"a,b": {}}, {"admin only": {}}, {"HR": {"top": "yes"}}, {"HR": {"colour": 1}}, {"HR": {}, "hr!": {}}, ["HR"]):
            with self.assertRaises(ValueError, msg=bad):
                access.options(dict(access=dict(access.DEFAULTS, departments=bad)))
        with self.assertRaises(ValueError):
            access.options(dict(access=dict(levels=["Team"], default="Team", rules=[], departments=dict(HR=dict(top=True)))))

    def test_removed_department_locks_its_records(self):
        cfg = config(HR=dict(retired=True))
        self.assertEqual(access.strictest(["HR"], access.names(cfg)), access.ADMIN)
        self.assertNotIn("HR", access.copies(cfg))


class DepartmentTests(Workspace):
    def answer(self, *lines):
        """The admin, typing in their own terminal."""
        return patch("sys.stdin", Terminal("\n".join(lines) + "\n"))

    def add(self, name, top="n"):
        kit.departments(name, self.args(note="Asked for"))
        with self.answer(name, top):
            kit.departments(None, self.args(approve=True))

    def args(self, **more):
        return type("Args", (), dict(dict(note="", approve=False, remove=False), **more))()

    def cfg(self):
        return kit.load(self.folder / "settings.json")

    def ready(self, hr_top="n"):
        self.add("HR", hr_top)
        self.add("Sales")
        inbox = self.folder / "inbox"
        for name, word in (("HR", HR), ("Sales", SALES)):
            (inbox / name).mkdir()
            (inbox / name / "note.md").write_text(f"# {word} review\n\n2026-01-05 Blue Oak pricing. DECISION: approve {word} pricing. ACTION: call {word}\n")

    def copies(self):
        kit.run("run")
        kit.share(self.folder, self.cfg(), False)
        return {access.slug(c): b"".join(p.read_bytes() for p in (self.folder / "shared" / access.slug(c)).rglob("*") if p.is_file()) for c in access.copies(self.cfg())}

    def test_agent_can_ask_but_not_add(self):
        kit.departments("HR", self.args(note="Salary reviews live in one board"))
        self.assertEqual(access.copies(self.cfg()), ["Everyone", "Team", "Leadership"])
        with patch("sys.stdin", io.StringIO("HR\nn\n")), self.assertRaisesRegex(ValueError, "terminal"):
            kit.departments(None, self.args(approve=True))
        self.assertEqual(access.copies(self.cfg()), ["Everyone", "Team", "Leadership"])
        # Writing it into the settings is not a way around the admin either.
        cfg = self.cfg()
        cfg["access"]["departments"] = {"HR": {}}
        kit.save(self.folder / "settings.json", json.dumps(cfg))
        for step in (lambda: kit.run("run"), lambda: kit.share(self.folder, cfg, False)):
            with self.assertRaisesRegex(ValueError, "confirm"):
                step()

    def test_admin_confirms_or_declines(self):
        self.add("HR")
        self.assertEqual(self.cfg()["access"]["departments"], {"HR": {"top": False}})
        kit.departments("Legal", self.args(note="Maybe"))
        with self.answer("", ""):
            kit.departments(None, self.args(approve=True))
        self.assertNotIn("Legal", access.copies(self.cfg()))
        with self.assertRaisesRegex(ValueError, "declined"):
            kit.departments("Legal", self.args(note="Again"))

    def test_departments_never_see_each_other(self):
        self.ready()
        got = self.copies()
        self.assertEqual({c for c, text in got.items() if HR.encode() in text}, {"hr"})
        self.assertEqual({c for c, text in got.items() if SALES.encode() in text}, {"sales"})
        self.assertIn(b"Oak call", got["hr"])
        self.assertNotIn(b"Zephyr", got["hr"] + got["sales"])
        # The other groups do not even learn which departments exist.
        graph = json.loads((self.folder / "shared" / "team" / "graph.json").read_text())
        self.assertEqual(graph["levels"], ["Everyone", "Team"])

    def test_leadership_sees_a_department_only_when_the_admin_says_so(self):
        self.ready(hr_top="y")
        got = self.copies()
        self.assertEqual({c for c, text in got.items() if HR.encode() in text}, {"hr", "leadership"})
        self.assertEqual({c for c, text in got.items() if SALES.encode() in text}, {"sales"})

    def test_record_two_departments_restrict_is_for_admins(self):
        self.ready()
        (self.folder / "inbox" / "HR" / "both.md").write_text("# Commission dispute Vellum\nAccess: Sales\n\nVellum text\n")
        got = self.copies()
        self.assertFalse([c for c, text in got.items() if b"Vellum" in text])
        self.assertEqual(self.row("Commission dispute Vellum")["access"], access.ADMIN)
        self.assertIn("1 record", next(line for line in (self.folder / "access.md").read_text().splitlines() if access.ADMIN in line))

    def test_search_in_one_department_finds_nothing_of_the_other(self):
        self.ready()
        self.copies()
        server = mcp_server.Server(self.folder / "shared" / "sales" / "graph.json")
        other = [n["id"] for n in json.loads((self.folder / "graph.json").read_text())["nodes"] if HR in n["title"]]
        self.assertTrue(other)
        for name, args in (("search", dict(query=HR)), ("start_work", dict(task=f"Read the {HR} review")), ("overview", {})):
            text = json.dumps(server.call(name, args)["records"] if name == "search" else server.call(name, args)).replace(f"Read the {HR} review", "")
            self.assertNotIn(HR, text)
        with self.assertRaises(ValueError):
            server.call("record", dict(key=other[0]))

    def test_agent_records_and_findings_stay_in_their_department(self):
        self.ready()
        self.copies()
        names = access.names(self.cfg())
        base = dict(kind="source", system="Drive", external_id="d1", title="Bonus table", text="Numbers.")
        intake.stage(self.folder, base | dict(access="HR"), names)
        intake.approve(self.folder, self.cfg())
        key = intake.stage(self.folder, base | dict(access="Sales"), names)
        self.assertIn(f"asks to go from {access.ADMIN} to Sales", intake.report(self.folder))
        intake.approve(self.folder, self.cfg())
        kit.run("run")
        self.assertEqual(self.row("Bonus table")["access"], access.ADMIN)
        intake.stage(self.folder, base | dict(access="Sales"), names)
        intake.approve(self.folder, self.cfg(), lower=[key])
        kit.run("run")
        self.assertEqual(self.row("Bonus table")["access"], "Sales")
        server = mcp_server.Server(self.folder / "shared" / "hr" / "graph.json", notes=self.folder / "shared" / "hr" / "agent" / "notes")
        server.call("share_finding", dict(title="Found it", text="Useful for the review.", by="Kim", keys=[self.row("Oak call")["id"]]))
        kit.gather(self.folder, self.cfg())
        self.assertEqual([r["access"] for r in intake.pending(self.folder).values()], ["HR"])

    def test_plan_with_two_departments_in_one_tool(self):
        self.ready()
        (self.folder / "stack.json").write_text(json.dumps(dict(systems=[dict(name="Drive", scope="Two folders.", collections=[
            dict(name="People", kind="Source", access="HR"), dict(name="Deals", kind="Source", access="Sales")])])))
        names = access.names(self.cfg())
        for given, want in (("", access.ADMIN), ("HR", "HR"), ("Sales", "Sales"), ("Team", access.ADMIN), ("Everyone", access.ADMIN)):
            key = intake.stage(self.folder, dict(kind="source", system="Drive", external_id="x" + given, title="T", text="t", access=given), names)
            self.assertEqual(intake.pending(self.folder)[key]["access"], want, given)

    def test_removing_locks_instead_of_opening(self):
        self.ready()
        self.copies()
        with patch("sys.stdin", io.StringIO("HR\n")), self.assertRaisesRegex(ValueError, "terminal"):
            kit.departments("HR", self.args(remove=True))
        with self.answer("HR"):
            kit.departments("HR", self.args(remove=True))
        got = self.copies()
        self.assertFalse([c for c, text in got.items() if HR.encode() in text])
        self.assertIn("hr", (self.folder / "access.md").read_text())

    def test_people_can_hold_a_level_and_departments(self):
        self.ready()
        cfg = self.cfg()
        access.grant(self.folder, cfg, "Kim", "leadership, HR")
        text = access.checklist(self.folder, cfg, [])
        for title, there in (("Leadership", True), ("HR", True), ("Sales", False), ("Team", False)):
            part = text.partition(f"## {title}\n")[2].partition("## ")[0]
            self.assertEqual("Kim" in part, there, title)
        for bad in ("Team, Leadership", "HR, Nope", access.ADMIN):
            with self.assertRaises(ValueError):
                access.grant(self.folder, cfg, "Kim", bad)


class NotionDepartmentTests(DepartmentTests):
    """The same departments, each with its own Notion page."""
    def connect(self):
        self.ready()
        self.sync()
        for level in ("Team", "HR", "Sales", "Leadership"):
            self.sync(level)

    def sync(self, level=None):
        parent = {None: "11111111-1111-4111-8111-111111111111", "Team": "22222222-2222-4222-8222-222222222222", "HR": "33333333-3333-4333-8333-333333333333",
                  "Sales": "44444444-4444-4444-8444-444444444444", "Leadership": "55555555-5555-4555-8555-555555555555"}[level]
        if level:
            kit.run("sync", apply=True, level=level, level_parent=parent)
        else:
            with patch.dict("os.environ", NOTION_PARENT_ID=parent):
                kit.run("sync", apply=True)

    def held(self, i):
        return json.dumps([p for p in self.bases[i].pages.values() if not p.get("in_trash")])

    def test_each_notion_page_holds_one_department(self):
        self.connect()
        self.assertEqual([HR in self.held(i) for i in range(1, 5)], [False, True, False, False])
        self.assertEqual([SALES in self.held(i) for i in range(1, 5)], [False, False, True, False])

    def test_nested_pages_are_refused(self):
        self.connect()
        cfg = self.cfg()
        page = {v: json.loads((kit.level_dir(v) / "notion.json").read_text())["parent"] for v in ("Team", "HR", "Sales", "Leadership")}
        new = "99999999-9999-4999-8999-999999999999"
        for mine, other, ok in (("HR", "Sales", False), ("HR", "Leadership", False), ("HR", "Team", False), ("Leadership", "HR", False), ("Team", "HR", True)):
            with patch.object(kit.notion, "ancestors", side_effect=lambda p: [page[other]] if p == new else []):
                if ok:
                    kit.separate(cfg, self.folder, mine, new)
                else:
                    with self.assertRaisesRegex(ValueError, "nested", msg=(mine, other)):
                        kit.separate(cfg, self.folder, mine, new)


for name in [n for n in dir(DepartmentTests) if n.startswith("test_")]:
    setattr(NotionDepartmentTests, name, None)  # Run the shared ones once.


if __name__ == "__main__":
    unittest.main()
