"""Offline REST contract and merge tests."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError
from urllib.parse import parse_qs
import uuid

import notion


REAL_API = notion._api


class Server:
    def __init__(self):
        self.pages = {}
        self.schema = {}
        self.writes = []
        self.blocks = {}   # page id -> ordered list of (block id, block)
        self.homes = {}
        self.views = []
        self.files = {}
        self.boards, self.rows, self.broken = {}, {}, None  # Databases other than the context one.
        self.swap = True   # False makes Notion refuse to replace a file in place.

    def __call__(self, method, endpoint, body=None):
        path = endpoint.partition("?")[0]
        if self.broken and self.broken(method, path, body):
            raise notion.NotionError("Cannot reach Notion.")
        if path == "databases" and "Sync stamp" not in body["initial_data_source"]["properties"]:
            self.writes.append("databases")
            ident = str(uuid.uuid4())
            self.boards[ident] = dict(id=ident, title=body["title"][0]["text"]["content"], parent=body["parent"]["page_id"],
                                      schema=deepcopy(body["initial_data_source"]["properties"]), url="https://example.org/" + ident)
            self.rows[ident] = []
            return {"id": ident, "url": "https://example.org/" + ident, "data_sources": [{"id": ident}]}
        if path.startswith("databases/"):
            board = self.boards.get(path.split("/")[1])
            if not board:
                raise notion.NotionError("missing", 404)
            return board
        ident = path.split("/")[1] if path.startswith("data_sources/") else ""
        if ident in self.boards:
            if path.endswith("/query"):
                return {"results": deepcopy(self.rows[ident])}
            if method == "PATCH":
                self.writes.append("schema")
                self.boards[ident]["schema"].update(body["properties"])
            return {"properties": {k: dict(v, type=next(iter(v)), id="id-" + k) for k, v in self.boards[ident]["schema"].items()}}
        if path == "pages" and body["parent"].get("data_source_id") in self.boards:
            self.writes.append("job page")
            self.rows[body["parent"]["data_source_id"]].append(dict(deepcopy(body), id=str(uuid.uuid4())))
            return self.rows[body["parent"]["data_source_id"]][-1]
        if path.startswith("blocks/") and path.endswith("/children"):
            page = path.split("/")[1]
            if method == "GET":
                if page in self.homes and self.homes[page].get("in_trash"):
                    pass
                return {"results": [{"id": i, **b} for i, b in self.blocks.get(page, [])]}
            if page not in self.homes or self.homes[page].get("in_trash"):
                raise notion.NotionError("missing", 404)
            self.writes.append("append")
            items = self.blocks.setdefault(page, [])
            at = len(items)
            if body.get("position"):
                assert body["position"]["type"] == "after_block"
                ids = [i for i, _ in items]
                if body["position"]["after_block"]["id"] not in ids:
                    raise notion.NotionError("after block missing", 400)
                at = ids.index(body["position"]["after_block"]["id"]) + 1
            assert len(body["children"]) <= 100
            new = [(str(uuid.uuid4()), b) for b in body["children"]]
            items[at:at] = new
            return {"results": [{"id": i} for i, _ in items[:100]]}
        if path == "file_uploads":
            ident = str(uuid.uuid4())
            self.writes.append("upload")
            self.files[ident] = None
            return {"id": ident}
        if path.startswith("file_uploads/"):
            self.files[path.split("/")[1]] = body[1].decode()
            return {}
        if path.startswith("blocks/") and method in ("GET", "PATCH"):
            found = next((b for items in self.blocks.values() for i, b in items if i == path.split("/")[1]), None)
            if found is None:
                raise notion.NotionError("missing", 404)
            if method == "PATCH":
                if not self.swap:
                    raise notion.NotionError("refused", 400)
                self.writes.append("swap")
                found.update(body)
            return found
        if method == "DELETE" and path.startswith("blocks/"):
            self.writes.append("delete")
            ident = path.split("/")[1]
            for items in self.blocks.values():
                items[:] = [x for x in items if x[0] != ident]
            return {}
        if method == "GET" and path.startswith("pages/"):
            ident = path.split("/")[1]
            if ident in self.homes:
                return dict(self.homes[ident])
            return {"id": ident, "url": "https://example.org/parent"}
        if endpoint.startswith("data_sources/source/query?"):
            requested = parse_qs(endpoint.partition("?")[2])["filter_properties"]
            assert "Connections" in requested
            assert set(requested) == set(self.schema) & set(notion.SCHEMA)
            return {"results": deepcopy(list(self.pages.values()))}
        if method != "GET":
            self.writes.append(endpoint)
        if endpoint == "databases":
            self.schema.update(body["initial_data_source"]["properties"])
            return {"id": "database", "url": "https://example.org/db",
                    "data_sources": [{"id": "source"}]}
        if endpoint == "views":
            self.views.append(deepcopy(body))
            return {"id": body["name"]}
        if endpoint == "data_sources/source":
            if method == "PATCH":
                self.schema.update(body["properties"])
            return {"properties": {k: dict(v, type=next(iter(v)), id="id-" + k) for k, v in self.schema.items()}}
        if endpoint == "pages" and body["parent"].get("type") == "page_id":
            ident = str(uuid.uuid4())
            self.homes[ident] = {"id": ident, "url": "https://example.org/home-" + ident}
            return dict(self.homes[ident])
        if endpoint == "pages":
            self.assert_create(body)
            ident = str(uuid.uuid4())
            page = {"id": ident, "url": "https://example.org/" + ident,
                    "properties": {"Notes": {"rich_text": []}, **body["properties"]}}
            self.pages[ident] = page
            return deepcopy(page)
        if endpoint.startswith("pages/") and method == "PATCH":
            self.pages[endpoint.split("/")[1]]["properties"].update(body["properties"])
            return {}
        raise AssertionError((method, endpoint, body))

    def board(self, word):
        return next(b for b in self.boards.values() if word in b["title"])

    @staticmethod
    def assert_create(body):
        assert body["parent"] == {"type": "data_source_id", "data_source_id": "source"}
        assert len(body["properties"]["Context"]["rich_text"]) <= 100


class NotionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.nodes = [dict(id="a", title="Agent", kind="Contact", body="Initial",
                           status="Open", links=["b"], url="https://example.org/contact"),
                      dict(id="b", title="Buyer", kind="Account", body="Buyer",
                           status="", links=[], url="")]
        self.server = Server()
        api = patch.object(notion, "_api", side_effect=self.server)
        self.mock = api.start()
        self.addCleanup(api.stop)
        env = patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4()), NOTION_TOKEN="token")
        env.start()
        self.addCleanup(env.stop)

    def publish(self):
        return notion.sync(self.nodes, self.folder, "Company", apply=True)

    def test_no_network(self):
        self.assertEqual(notion.pull(self.folder), [])
        self.assertEqual(notion.sync(self.nodes, self.folder, "Company"), self.nodes)
        self.mock.assert_not_called()
        self.assertFalse((self.folder / "notion.json").exists())

    def test_oversized_inputs_stop_before_creating_database(self):
        self.nodes[0]["body"] = "x" * 90001
        with self.assertRaises(ValueError):
            self.publish()
        self.mock.assert_not_called()

    def test_idempotence_and_field_merge(self):
        output = self.publish()
        self.assertEqual(2, len(output))
        self.assertEqual(["b"], output[0]["links"])
        self.assertCountEqual([v["name"] for v in self.server.views], [
            "Tasks", "Briefs", "Contacts", "Accounts", "Sources", "Meetings", "Topics",
            "Changed this week", "Needs review", "Sales", "Marketing", "By due date",
            "Unassigned tasks", "Sources to verify"])
        self.server.writes.clear()
        self.assertEqual(self.publish(), output)
        self.assertEqual([], self.server.writes)
        page = next(iter(self.server.pages.values()))
        props = page["properties"]
        props["Context"] = notion._prop("Context", "Updated in Notion")
        props["Notes"] = notion._prop("Notes", "Private")
        props["Connections"] = notion._prop("Connections", [])
        self.nodes[0].update(title="Local change", body="New local copy")
        remote = notion.pull(self.folder)[0]
        self.assertEqual(set(remote["overrides"]), {"body", "links"})
        self.assertEqual(remote["body"], "Updated in Notion")
        self.assertEqual(remote["notes"], "Private")
        self.assertEqual([], self.server.writes)
        merged = self.publish()[0]
        self.assertEqual("Local change", merged["title"])
        self.assertEqual("Updated in Notion\n\nTeam notes\nPrivate", merged["body"])
        self.assertEqual("Updated in Notion", notion._read(page, "Context"))
        self.assertEqual([], merged["links"])
        self.assertEqual(self.nodes[0]["url"], merged["origin"])
        self.assertEqual(merged["url"], page["url"])
        self.assertEqual(self.publish()[0], merged)

    def test_team_fields_create_pull_edit_clear_and_native(self):
        seeds = dict(owner="Ada", team="Sales", stage="Pilot", priority="High",
                     due="2026-03-10", verified_by="Lin", verified_on="2026-02-26",
                     next_step="Schedule a review")
        self.nodes[0].update(seeds)
        self.nodes[1].update(owner="  ", due="")
        created, blank = self.publish()
        page, other = self.server.pages.values()
        props = page["properties"]
        self.assertEqual(props["Due"], {"date": {"start": seeds["due"]}})
        self.assertEqual(props["Verified on"], {"date": {"start": seeds["verified_on"]}})
        self.assertEqual(props["Team"], {"select": {"name": "Sales"}})
        self.assertEqual(notion._read(page, "Next step"), seeds["next_step"])
        self.assertFalse(set(seeds) & json.loads(notion._read(page, "Sync stamp")).keys())
        self.assertFalse(set(notion.TEAM_FIELDS.values()) & other["properties"].keys())
        for field, value in seeds.items():
            self.assertEqual(created[field], value)
            self.assertEqual(blank[field], "")
        self.assertEqual(self.publish(), [created, blank])
        native = deepcopy(page)
        native["id"] = str(uuid.uuid4())
        self.server.pages[native["id"]] = native
        for name in ("Key", "Sync stamp"):
            native["properties"][name] = notion._prop(name, "")
        edited = dict(owner="Jo", team="Marketing", stage="", priority="Low", due="",
                      verified_by="", verified_on="2026-03-02", next_step="Talk to Jo")
        for field, value in edited.items():
            name = notion.TEAM_FIELDS[field]
            props[name] = notion._prop(name, value)
        self.server.writes.clear()
        pulled = notion.pull(self.folder)
        self.assertEqual([], self.server.writes)
        self.nodes[0].update(title="New title", owner="Ignored")
        self.nodes[1].update(team="Sales")
        synced = self.publish()
        for rows in (pulled, synced):
            self.assertTrue(rows[2]["native"])
            self.assertFalse(rows[0]["overrides"])
            for field, value in edited.items():
                self.assertEqual(rows[0][field], value)
                self.assertEqual(rows[1][field], "")
                self.assertEqual(rows[2][field], seeds[field])
        # The other row only learns the new title in its connection notes.
        self.assertEqual(self.server.writes, ["pages/" + page["id"], "pages/" + other["id"]])
        self.assertEqual(set(self.mock.call_args_list[-2].args[2]["properties"]), {"Name", "Sync stamp"})
        self.assertEqual(set(self.mock.call_args.args[2]["properties"]), {notion.REASONS})

    def test_upgrade_only_adds_missing_columns_on_apply(self):
        self.publish()
        schema = self.server.schema
        missing = set(notion.TEAM_FIELDS.values()) - {"Team"}
        for name in missing:
            del schema[name]
        schema["Team"] = {"select": {"options": [{"name": "Support"}]}}
        page = next(iter(self.server.pages.values()))
        page["properties"]["Team"] = notion._prop("Team", "Support")
        before = deepcopy(self.server.pages)
        self.nodes[0].update(owner="Local default", team="Sales")
        self.server.writes.clear()
        notion.sync(self.nodes, self.folder, "Company")
        row = notion.pull(self.folder)[0]
        self.assertEqual((row["team"], row["owner"]), ("Support", ""))
        self.assertEqual([], self.server.writes)
        self.assertTrue(missing.isdisjoint(schema))
        row = self.publish()[0]
        self.assertEqual((row["team"], row["owner"]), ("Support", ""))
        self.assertEqual(schema["Team"]["select"]["options"], [{"name": "Support"}])
        self.assertEqual(set(schema), set(notion.SCHEMA))
        self.publish()
        self.assertEqual(self.server.writes, ["data_sources/source"])
        self.assertEqual(self.server.pages, before)

    def test_wrong_team_column_type_prevents_partial_migration(self):
        self.publish()
        del self.server.schema["Due"]
        self.server.schema["Owner"] = {"people": {}}
        self.server.writes.clear()
        with self.assertRaisesRegex(ValueError, "Owner"):
            self.publish()
        self.assertEqual([], self.server.writes)

    def test_invalid_seeds_rejected_offline(self):
        for field, value in (("due", "2025-02-29"), ("priority", "A,B"), ("owner", 3)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.nodes[0][field] = value
                self.publish()
            del self.nodes[0][field]
        self.mock.assert_not_called()

    def test_recover_after_interrupted_publish(self):
        def interrupt(method, endpoint, data=None):
            if endpoint == "pages" and self.server.pages:
                raise RuntimeError("Network disconnected")
            return self.server(method, endpoint, data)
        self.mock.side_effect = interrupt
        with self.assertRaises(RuntimeError):
            self.publish()
        self.mock.side_effect = self.server
        self.assertEqual(2, len(self.publish()))
        self.assertEqual(1, self.server.writes.count("databases"))
        self.assertEqual(2, self.server.writes.count("pages"))

    def test_native_and_duplicate_rows(self):
        self.publish()
        clone = deepcopy(next(iter(self.server.pages.values())))
        clone["id"] = str(uuid.uuid4())
        self.server.pages[clone["id"]] = clone
        with self.assertRaisesRegex(ValueError, "Duplicate Key"):
            self.publish()
        for field in ("Key", "Sync stamp"):
            clone["properties"][field] = notion._prop(field, "")
        self.server.writes.clear()
        native = self.publish()[-1]
        self.assertTrue(native["native"])
        self.assertTrue(native["id"].startswith("notion-"))
        self.assertEqual([], self.server.writes)

    def home(self, text):
        def make(records, changes, link):
            return "Company home", [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": [
                {"type": "text", "text": {"content": text, "link": {"url": link("a")}}}]}}]
        return make

    def test_home_is_idempotent_and_keeps_team_notes(self):
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("first"))
        state = json.loads((self.folder / "notion.json").read_text())
        page = state["home"]
        texts = lambda: [b[b["type"]]["rich_text"][0]["text"]["content"] if b["type"] != "divider" else "---"
                         for _, b in self.server.blocks[page]]
        self.assertEqual(texts()[1], "first")
        self.assertEqual(texts()[-2], "Team notes")
        link = self.server.blocks[page][1][1]["paragraph"]["rich_text"][0]["text"]["link"]["url"]
        self.assertTrue(link.startswith("https://example.org/"))
        # A teammate writes below Team notes.
        self.server.blocks[page].append(("mine", {"type": "paragraph", "paragraph": {"rich_text": [
            {"type": "text", "text": {"content": "Call Ada on Friday"}}]}}))
        self.server.writes.clear()
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("first"))
        self.assertEqual([], self.server.writes)
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("second"))
        self.assertEqual(texts()[1], "second")
        self.assertNotIn("first", texts())
        self.assertEqual(texts()[-1], "Call Ada on Friday")
        self.assertEqual(1, len(self.server.homes))

    def shown(self):
        """The map files on the home page, top to bottom, and the position of the first."""
        home = json.loads((self.folder / "notion.json").read_text())["home"]
        blocks = [b for _, b in self.server.blocks[home]]
        maps = [i for i, b in enumerate(blocks) if b["type"] == "embed"]
        return [self.server.files[blocks[i]["embed"]["file_upload"]["id"]] for i in maps], maps

    def test_map_sits_on_the_page_and_is_replaced(self):
        def home(records, changes, link):
            return "Home", [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": notion._text(words)}}]
        words = "First"
        self.assertFalse(notion.put_map(self.folder, "<html>", "0"))
        notion.sync(self.nodes, self.folder, "Company", True, home=home)
        self.assertTrue(notion.put_map(self.folder, "<html>one", "1"))
        self.assertEqual((["<html>one"], [1]), self.shown())
        self.server.writes.clear()
        self.assertFalse(notion.put_map(self.folder, "<html>same", "1"))
        self.assertEqual([], self.server.writes)
        self.assertTrue(notion.put_map(self.folder, "<html>two", "2"))
        words = "Second"
        notion.sync(self.nodes, self.folder, "Company", True, home=home)
        self.assertEqual((["<html>two"], [1]), self.shown())
        self.server.swap = False
        self.assertTrue(notion.put_map(self.folder, "<html>three", "3"))
        self.assertEqual((["<html>three"], [1]), self.shown())
        # Someone deleted it by accident. The next update puts it back once.
        page = json.loads((self.folder / "notion.json").read_text())["home"]
        self.server.blocks[page].pop(1)
        self.assertTrue(notion.put_map(self.folder, "<html>three", "3"))
        self.assertEqual((["<html>three"], [1]), self.shown())

    def test_trashed_home_is_recreated(self):
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("first"))
        first = json.loads((self.folder / "notion.json").read_text())["home"]
        self.server.homes[first]["in_trash"] = True
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("second"))
        second = json.loads((self.folder / "notion.json").read_text())["home"]
        self.assertNotEqual(first, second)

    def test_same_content_recreates_trashed_home_and_protects_moved_blocks(self):
        def sync(text):
            notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home(text))
            return notion._state(self.folder)
        first = sync("first")
        self.server.homes[first["home"]]["in_trash"] = True
        state = sync("first")
        self.assertNotEqual(first["home"], state["home"])
        blocks = self.server.blocks[state["home"]]
        moved = blocks.pop(1)
        blocks.append(moved)
        del state["home_notes"]  # A legacy state file.
        notion._save(self.folder, state)
        sync("second")
        self.assertEqual(moved, blocks[-1])
        self.assertEqual(len(blocks), 6)
        self.server.writes.clear()
        sync("second")
        self.assertEqual([], self.server.writes)

    def test_missing_notes_heading_stops_before_writing(self):
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("first"))
        state = notion._state(self.folder)
        blocks = self.server.blocks[state["home"]]
        del blocks[-2]
        self.server.writes.clear()
        with self.assertRaisesRegex(ValueError, "Team notes"):
            notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("second"))
        self.assertEqual([], self.server.writes)

    def test_interrupted_home_cleanup_does_not_duplicate_content(self):
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("first"))
        def interrupt(method, endpoint, data=None):
            if method == "DELETE":
                raise RuntimeError("disconnected")
            return self.server(method, endpoint, data)
        self.mock.side_effect = interrupt
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("second"))
        self.mock.side_effect = self.server
        self.server.writes.clear()
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("second"))
        self.assertEqual(["delete"], self.server.writes)
        self.assertEqual(5, len(next(iter(self.server.blocks.values()))))

    def test_interrupted_long_home_replaces_partial_batches_once(self):
        def long_home(records, changes, link):
            title, blocks = self.home("long")(records, changes, link)
            return title, blocks * 185

        def interrupt(method, endpoint, data=None):
            if method == "PATCH" and len(data.get("children", [])) == 5:
                raise RuntimeError("disconnected")
            return self.server(method, endpoint, data)

        self.mock.side_effect = interrupt
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            notion.sync(self.nodes, self.folder, "Company", apply=True, home=long_home)
        blocks = next(iter(self.server.blocks.values()))
        note = ("mine", {"type": "paragraph", "paragraph": {"rich_text": []}})
        blocks.append(note)
        self.mock.side_effect = self.server
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=long_home)
        self.assertEqual(len(blocks), 185 + 4 + 1)
        self.assertEqual(blocks[-1], note)
        self.server.writes.clear()
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=long_home)
        self.assertEqual([], self.server.writes)

    def test_missing_anchor_stops_with_advice(self):
        notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("first"))
        page = json.loads((self.folder / "notion.json").read_text())["home"]
        del self.server.blocks[page][0]
        with self.assertRaisesRegex(ValueError, "top callout"):
            notion.sync(self.nodes, self.folder, "Company", apply=True, home=self.home("second"))

    def test_access_preflight_explains_sharing(self):
        self.mock.side_effect = notion.NotionError(notion.HINTS[404], 404)
        with self.assertRaisesRegex(notion.NotionError, "Connections"):
            notion.check_access(str(uuid.uuid4()))
        self.assertNotIn("databases", self.server.writes)

    def test_cross_workspace_guard(self):
        self.publish()
        with patch.dict(os.environ, NOTION_PARENT_ID=str(uuid.uuid4())):
            with self.assertRaisesRegex(ValueError, "different Notion parent"):
                self.publish()

    def test_file_upload_is_multipart(self):
        with patch.object(notion, "_api", REAL_API), patch.object(notion, "urlopen") as request:
            request.return_value.__enter__.return_value.read.return_value = b"{}"
            notion._api("POST", "file_uploads/x/send", ("map.html", "<html>é".encode()))
            sent = request.call_args[0][0]
        kind = sent.get_header("Content-type")
        edge = kind.partition("boundary=")[2].encode()
        self.assertEqual("https://api.notion.com/v1/file_uploads/x/send", sent.full_url)
        self.assertTrue(sent.data.startswith(b"--" + edge) and sent.data.endswith(b"--" + edge + b"--\r\n"))
        self.assertIn(b'name="file"; filename="map.html"', sent.data)
        self.assertIn("\r\n\r\n<html>é\r\n".encode(), sent.data)

    def test_capped_results_are_rejected(self):
        self.mock.return_value = {"request_status": {"type": "incomplete"}, "results": []}
        self.mock.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            list(notion._all("data_sources/source/query", "POST"))

    def test_pagination(self):
        self.mock.side_effect = [{"results": [1], "has_more": True, "next_cursor": "next"},
                                 {"results": [2], "has_more": False}]
        self.assertEqual([1, 2], list(notion._all("data_sources/source/query", "POST")))
        self.assertEqual(self.mock.call_args.args[2]["start_cursor"], "next")


class TransportTests(unittest.TestCase):
    @patch.dict(os.environ, NOTION_TOKEN="test")
    @patch("notion.time.sleep")
    @patch("notion.urlopen")
    def test_throttle_then_success(self, request, sleep):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok":true}'
        request.side_effect = [HTTPError("", 429, "", {"Retry-After": "3"}, None), response]
        self.assertEqual({"ok": True}, notion._api("POST", "pages", {}))
        self.assertEqual(request.call_args.args[0].get_header("Notion-version"), "2026-12-01")
        sleep.assert_called_once_with(3)

    @patch.dict(os.environ, NOTION_TOKEN="test")
    @patch("notion.urlopen", side_effect=TimeoutError)
    def test_never_repeat_uncertain_create(self, request):
        with self.assertRaises(RuntimeError):
            notion._api("POST", "pages", {})
        self.assertEqual(request.call_count, 1)

    @patch.dict(os.environ, NOTION_TOKEN="test")
    @patch("notion.urlopen", side_effect=TimeoutError)
    def test_never_repeat_uncertain_append(self, request):
        with self.assertRaises(notion.NotionError):
            notion._api("PATCH", "blocks/home/children", {"children": []})
        request.assert_called_once()
