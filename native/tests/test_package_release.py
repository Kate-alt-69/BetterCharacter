from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

NATIVE_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(NATIVE_ROOT))

from tools.package_release import TARGETS, build_release
from tools.verify_release_bundles import verify_release_root


class ReleasePackagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.addon = self.repo / "better_character"
        self.native = self.repo / "native"
        self.artifacts = self.root / "artifacts"
        self.output = self.root / "dist"
        self.addon.mkdir(parents=True)
        (self.native / "tools").mkdir(parents=True)

        config = {
            "schema_version": 2,
            "version": "0.1.0",
            "editions": {
                "compact": {
                    "tag": "v0.1.0-compact",
                    "addon_asset": "better_character-compact.zip",
                },
                "complete": {
                    "tag": "v0.1.0-complete",
                    "addon_asset": "better_character-complete.zip",
                },
            },
            "components": {
                "release_tag": "v0.1.0-complete",
                "studio_asset_pattern": "studio-{target}.zip",
                "stage_window_asset": "stage-window.zip",
                "stage_window_module": "void_window.py",
            },
        }
        (self.addon / "native_release.json").write_text(json.dumps(config), encoding="utf-8")
        (self.native / "Cargo.toml").write_text(
            '[package]\nname = "better-character"\nversion = "0.1.0"\n',
            encoding="utf-8",
        )
        (self.addon / "blender_manifest.toml").write_text(
            'schema_version = "1.0.0"\nid = "better_character"\nversion = "0.1.0"\ntype = "add-on"\n',
            encoding="utf-8",
        )
        for filename in (
            "__init__.py",
            "native_launcher.py",
            "pattern_engine.py",
            "rig_builder.py",
            "ui_panel.py",
            "face_module.py",
            "garment_module.py",
            "void_window.py",
        ):
            (self.addon / filename).write_text(f"# {filename}\n", encoding="utf-8")

        for target, executable in TARGETS.items():
            folder = self.artifacts / f"native-{target}"
            folder.mkdir(parents=True)
            (folder / executable).write_bytes(f"Studio binary for {target}".encode())
            runtime = folder / "runtime" / target / "lib"
            runtime.mkdir(parents=True)
            (runtime / "helper.so").write_bytes(f"runtime sidecar for {target}".encode())

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def members(path):
        with zipfile.ZipFile(path, "r") as archive:
            return set(archive.namelist())

    def test_compact_and_complete_are_real_addon_editions(self):
        outputs = build_release(self.artifacts, self.repo, self.output, "0.1.0")
        self.assertEqual(set(outputs), {"compact", "complete"})
        verify_release_root(self.output, self.repo, "0.1.0")

        compact_zip = self.output / "compact" / "better_character-compact.zip"
        complete_zip = self.output / "complete" / "better_character-complete.zip"
        compact_members = self.members(compact_zip)
        complete_members = self.members(complete_zip)

        self.assertIn("better_character/native_launcher.py", compact_members)
        self.assertNotIn("better_character/void_window.py", compact_members)
        self.assertFalse(any(name.startswith("better_character/native/") for name in compact_members))

        self.assertIn("better_character/void_window.py", complete_members)
        for target, executable in TARGETS.items():
            self.assertIn(f"better_character/native/bin/{target}/{executable}", complete_members)

        for name in ("face_module.py", "garment_module.py", "pattern_engine.py", "rig_builder.py"):
            self.assertIn(f"better_character/{name}", compact_members)
            self.assertIn(f"better_character/{name}", complete_members)

        complete_assets = {path.name for path in outputs["complete"]}
        self.assertIn("stage-window.zip", complete_assets)
        for target in TARGETS:
            self.assertIn(f"studio-{target}.zip", complete_assets)

        compact_assets = {path.name for path in outputs["compact"]}
        self.assertEqual(compact_assets, {"better_character-compact.zip", "SHA256SUMS"})

    def test_nightly_build_is_complete_only_and_uses_no_release_edition(self):
        outputs = build_release(
            self.artifacts,
            self.repo,
            self.output,
            "0.1.0",
            editions=("complete",),
            channel="nightly",
        )
        self.assertEqual(set(outputs), {"complete"})
        verify_release_root(
            self.output,
            self.repo,
            "0.1.0",
            editions=("complete",),
            channel="nightly",
        )

        nightly_zip = self.output / "complete" / "better_character-nightly-complete.zip"
        self.assertTrue(nightly_zip.is_file())
        self.assertFalse((self.output / "compact" / "better_character-compact.zip").exists())
        with zipfile.ZipFile(nightly_zip, "r") as archive:
            manifest = json.loads(archive.read("better_character/payload_manifest.json"))
        self.assertEqual(manifest["edition"], "complete")
        self.assertEqual(manifest["channel"], "nightly")

    def test_missing_studio_binary_stops_release_build(self):
        (self.artifacts / "native-linux-x86_64" / "better-character").unlink()
        with self.assertRaises(FileNotFoundError):
            build_release(self.artifacts, self.repo, self.output, "0.1.0")

    def test_release_version_must_match_cargo(self):
        with self.assertRaisesRegex(ValueError, "Cargo.toml"):
            build_release(self.artifacts, self.repo, self.output, "0.2.0")

    def test_verifier_rejects_modified_component(self):
        build_release(self.artifacts, self.repo, self.output, "0.1.0")
        component = self.output / "complete" / "stage-window.zip"
        component.write_bytes(b"tampered")
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            verify_release_root(self.output, self.repo, "0.1.0")


if __name__ == "__main__":
    unittest.main()
