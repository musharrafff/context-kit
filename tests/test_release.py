"""Offline packaging checks using only temporary, fictional inputs."""
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = {name: b"sample" for name in release.PUBLIC}
        self.files["ui/map.html"] = self.files["ui/workspace.html"] = b"__DATA__"
        self.files["settings.json"] = b'{"company": ""}'
        self.files["docs/map.jpg"] = b"\xff\xd8\xff\xdb"
        for page in ("MakeHuman demo.html", "MakeHuman workspace.html"):
            self.files[page] = b'<script type="application/json" id="records">{"demo": true, "company": "MakeHuman", "nodes": []}</script>'
        self.files["tests/test_release.py"] = b"# test"
        self.files["tests/test_example.py"] = b"# test"
        for name, data in self.files.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)

    def test_local_preview_only_contains_public_files(self):
        for name in ("notes.md", ".env", "docs/other.md", "demo/extra.md",
                     "ui/extra.html", "tools/other.py", "tests/debug.py",
                     "tests/test_local.py.bak", "tests/sub/test_other.py",
                     "private/settings.json", "preview/report.md"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"\0")
        with patch.object(release, "git", side_effect=AssertionError):
            data = release.preview(self.root)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn(b"DO NOT DISTRIBUTE", archive.comment)
            self.assertEqual(set(archive.namelist()), {release.PREVIEW + n for n in self.files})
            for name in ("briefs.py", "workspace.py", "ui/workspace.html", "MakeHuman workspace.html",
                         "docs/operations.md", "docs/PRD.md", "docs/agents.md", "install.sh",
                         "skills/context-kit/SKILL.md"):
                self.assertIn(release.PREVIEW + name, archive.namelist())
            for name in ("Live.command", "Start.command", "Update.command", "install.sh"):
                self.assertTrue(archive.getinfo(release.PREVIEW + name).external_attr >> 16 & stat.S_IXUSR)

    def test_incomplete_preview_fails_without_output(self):
        (self.root / "ui/workspace.html").unlink()
        output = self.root / "local.zip"
        with patch.object(release, "ROOT", self.root), patch.object(
                sys, "argv", ["release", "--preview", "-o", str(output)]), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                release.main()
        self.assertFalse(output.exists())

    @unittest.skipIf(os.name == "nt", "creating symlinks may require privileges")
    def test_rejects_links_and_linked_directories(self):
        for name in ("README.md", "tests"):
            path = self.root / name
            target = path.rename(path.with_suffix(".original"))
            path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "Unsafe path"):
                release.preview(self.root)
            path.unlink()
            target.rename(path)

    def test_pictures_carry_no_camera_or_author_details(self):
        release.check("docs/map.jpg", b"\xff\xd8\xff\xdb")
        for data in (b"plain text", b"\xff\xd8\xff\xe1\x00\x10Exif\0\0"):
            with self.assertRaisesRegex(ValueError, "picture"):
                release.check("docs/map.jpg", data)

    def test_no_leaks_or_private_snapshots(self):
        for name, value in [
            ("README.md", "ntn_" + "x" * 30),
            ("README.md", "https://www.notion.so/Team-" + "a" * 32),
            ("README.md", "http://127.0.0.1:9090/" + "a" * 42 + "/"),
            ("examples/contacts.csv", "person@" + "customer.org"),
            ("settings.json", '{"company": "Sample"}'),
            ("MakeHuman demo.html", '{"demo": ' + 'false}'),
            ("MakeHuman workspace.html", '{"company":"MakeHuman","demo":true,"native":true}'),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError) as caught:
                release.check(name, value.encode())
            self.assertNotIn(value, str(caught.exception))

    def test_rejects_connected_data_even_in_a_makehuman_demo(self):
        for name in ("MakeHuman workspace.html", "MakeHuman demo.html"):
            for field in (b'"connected": true', b'"source": "Notion demo"', b'"homeUrl": "internal"'):
                data = self.files[name].replace(b'"nodes"', field + b', "nodes"')
                with self.assertRaises(ValueError):
                    release.check(name, data)

    def test_existing_output_is_preserved(self):
        output = self.root / "local.zip"
        output.write_bytes(b"original")
        with patch.object(release, "ROOT", self.root), patch.object(
                sys, "argv", ["release", "--preview", "-o", str(output)]), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                release.main()
        self.assertEqual(output.read_bytes(), b"original")

    def test_distribution_requires_full_clean_reviewed_head(self):
        head = b"a" * 40
        for reviewed, replies in (("HEAD", []), ("b" * 40, [head]),
                                  ("a" * 40, [head, b"M file"]),
                                  ("a" * 40, [head, b"?? extra"])):
            with patch.object(release, "git", side_effect=replies), self.assertRaises(ValueError):
                release.distribution(self.root, reviewed)

    def test_distribution_checks_actual_git_archive(self):
        # Simulate Git without writing an index, objects or refs.
        head = "a" * 40
        (self.root / "kit.py").write_bytes(b"working tree")
        listing = b"".join(b"100755 blob abc\t" + name.encode() + b"\0" for name in self.files)
        for extra in ({}, {"other.md": b"extra"}, {"kit.py": b"\0"}):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as archive:
                archive.writestr(release.PREFIX, b"")
                for name, data in (self.files | extra).items():
                    archive.writestr(release.PREFIX + name, data)
            replies = [head.encode(), b"", listing, buf.getvalue(), head.encode(), b""]
            with patch.object(release, "git", side_effect=replies) as git:
                if extra:
                    with self.assertRaises(ValueError):
                        release.distribution(self.root, head)
                else:
                    self.assertEqual(release.distribution(self.root, head), buf.getvalue())
                    args = git.call_args_list[3].args
                    self.assertEqual(args[1:6], ("archive", "--format=zip", "--prefix=context-kit/", head, "--"))
                    self.assertEqual(set(args[6:]), set(self.files))


class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="kit folder ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "kit.py").write_text(
            'import sys\nprint("ARGS", *sys.argv[1:])\nsys.exit(7)\n')

    def launch(self, name, **env):
        windows = os.name == "nt"
        script = name + (".bat" if windows else ".command")
        (self.root / script).write_bytes((release.ROOT / script).read_bytes())
        cmd = ["cmd.exe", "/d", "/c", script] if windows else ["/bin/sh", str(self.root / script)]
        return subprocess.run(cmd, cwd=self.root, env={**os.environ, **env},
                              input="\n", capture_output=True, text=True, timeout=20)

    def test_routing_and_failure_code(self):
        for name, args in (("Start", "start"), ("Live", "live --demo --workspace"), ("Live", "live --workspace")):
            if args == "live --workspace":
                (self.root / "private").mkdir()
                (self.root / "private/settings.json").write_text("{}")
            result = self.launch(name)
            self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
            self.assertIn("ARGS " + args, result.stdout)

    def test_update_needs_a_company(self):
        result = self.launch("Update")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("ARGS", result.stdout)
        (self.root / "private").mkdir()
        (self.root / "private/settings.json").write_text("{}")
        self.assertIn("ARGS update --workspace", self.launch("Update").stdout)

    @unittest.skipIf(os.name == "nt", "covered by the PowerShell installer in CI")
    def test_installer_keeps_company_data(self):
        package = self.root / "kit.zip"
        def pack(top, **files):
            with zipfile.ZipFile(package, "w") as archive:
                for name, text in files.items():
                    archive.writestr(top + name, text)
        target = self.root / "My company"
        def install(**env):
            return subprocess.run(["/bin/sh", str(release.ROOT / "install.sh")], capture_output=True, text=True, timeout=30,
                                  env={**os.environ, "CONTEXT_KIT_URL": package.as_uri(), "CONTEXT_KIT_HOME": str(target),
                                       "CONTEXT_KIT_SETUP": "no", **env})
        pack("kit-main/", **{"kit.py": "one", "Start.command": "x", "docs/a.md": "a", "private/settings.json": "bad", "../out.txt": "bad"})
        self.assertEqual(install().returncode, 0)
        self.assertFalse((target / "private").exists() or (self.root / "out.txt").exists())
        self.assertTrue(os.access(target / "Start.command", os.X_OK))
        (target / "private").mkdir()
        (target / "private/settings.json").write_text("mine")
        pack("kit-main/", **{"kit.py": "two", "private/settings.json": "bad"})
        self.assertEqual(install().returncode, 0)
        self.assertEqual(((target / "kit.py").read_text(), (target / "private/settings.json").read_text()), ("two", "mine"))
        pack("other/", **{"readme": "x"})
        self.assertNotEqual(install().returncode, 0)
        self.assertIn("no GitHub address", install(CONTEXT_KIT_URL="", CONTEXT_KIT_REPO="OWNER/context-kit").stdout)

    def test_missing_kit(self):
        (self.root / "kit.py").unlink()
        for name in ("Start", "Live"):
            result = self.launch(name)
            self.assertEqual(result.returncode, 1)
            self.assertIn("kit.py", result.stdout)

    @unittest.skipIf(os.name == "nt", "Windows can resolve a system launcher outside PATH")
    def test_unusable_python(self):
        for name in ("Start", "Live"):
            stub = self.root / "python3"
            for installed in (False, True):
                if installed:
                    stub.write_text("#!/bin/sh\nexit 1\n")
                    stub.chmod(0o755)
                result = self.launch(name, PATH=str(self.root))
                self.assertEqual(result.returncode, 1)
                self.assertIn("python.org", result.stdout)
            stub.unlink()
