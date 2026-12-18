from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from tools.package_release import TARGETS, build_release


class ReleasePackagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.artifacts = self.root / "artifacts"
        self.native_root = self.root / "native"
        (self.native_root / "tools").mkdir(parents=True)
        self.output = self.root / "dist"
        config = {
            "version": "0.1.0",
            "channels": {
                "compact": {"tag": "v0.1.0-compact"},
                "complete": {"tag": "v0.1.0-complete"},
            },
        }
        (self.root / "better_character").mkdir()
        (self.root / "better_character" / "native_release.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
        (self.native_root / "Cargo.toml").write_text(
            chr(10).join([
                "[package]",
                'name = "better-character"',
                'version = "0.1.0"',
                "",
            ]),
            encoding="utf-8",
        )
        for target, executable in TARGETS.items():
            folder = self.artifacts / f"native-{target}"
            folder.mkdir(parents=True)
            (folder / executable).write_bytes(f"fake binary for {target}".encode())
            runtime = self.artifacts / f"native-{target}" / "runtime" / target
            runtime.mkdir(parents=True)
            (runtime / "helper.dat").write_bytes(b"runtime payload")

    def tearDown(self):
        self.temp.cleanup()

    def test_compact_omits_runtime_but_declares_requirements(self):
        bundle, checksum = build_release(
            self.artifacts, self.native_root, self.output / "compact", "0.1.0", "compact"
        )
        with zipfile.ZipFile(bundle) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertIn("runtime/" + next(iter(TARGETS)) + "/helper.dat", manifest["targets"][next(iter(TARGETS))]["runtime"])
            self.assertNotIn("runtime/windows-x86_64/helper.dat", archive.namelist())
        self.assertTrue(checksum.is_file())

    def test_complete_includes_runtime_files(self):
        bundle, checksum = build_release(
            self.artifacts, self.native_root, self.output / "complete", "0.1.0", "complete"
        )
        with zipfile.ZipFile(bundle) as archive:
            self.assertIn("runtime/windows-x86_64/helper.dat", archive.namelist())
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["channel"], "complete")
        with zipfile.ZipFile(checksum) as archive:
            sums = archive.read("SHA256SUMS").decode()
        expected = hashlib.sha256(bundle.read_bytes()).hexdigest()
        sum_lines = sums.splitlines()
        self.assertEqual(sum_lines[0], expected + "  bin.zip")
        with zipfile.ZipFile(bundle) as release:
            for member in release.namelist():
                member_hash = hashlib.sha256(release.read(member)).hexdigest()
                self.assertIn(member_hash + "  " + member, sum_lines)

    def test_release_version_must_match_cargo_package(self):
        with self.assertRaisesRegex(ValueError, "native/Cargo.toml"):
            build_release(
                self.artifacts, self.native_root, self.output / "wrong-version", "0.2.0", "complete"
            )

    def test_missing_platform_binary_fails(self):
        (self.artifacts / "native-linux-x86_64" / "better-character").unlink()
        with self.assertRaises(FileNotFoundError):
            build_release(
                self.artifacts, self.native_root, self.output / "missing", "0.1.0", "complete"
            )


if __name__ == "__main__":
    unittest.main()
