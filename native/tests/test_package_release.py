from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

NATIVE_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(NATIVE_ROOT))

from tools.package_release import TARGETS, build_nightly, build_release
from tools.verify_release_bundles import verify_nightly_bundle, verify_release_root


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
                    "addon_asset": "better_character-{version}-compact.zip",
                },
                "complete": {
                    "tag": "v0.1.0-complete",
                    "addon_asset": "better_character-{version}-complete.zip",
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
            binary_payload = f"Studio binary for {target}".encode()
            (folder / executable).write_bytes(binary_payload)
            (folder / "build-info.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "target": target,
                    "binary": executable,
                    "profile": "release",
                    "version": "0.1.0",
                    "source_commit": None,
                    "binary_sha256": hashlib.sha256(binary_payload).hexdigest(),
                }),
                encoding="utf-8",
            )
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

        compact_zip = self.output / "compact" / "better_character-0.1.0-compact.zip"
        complete_zip = self.output / "complete" / "better_character-0.1.0-complete.zip"
        compact_members = self.members(compact_zip)
        complete_members = self.members(complete_zip)
        with zipfile.ZipFile(complete_zip, "r") as archive:
            complete_manifest = json.loads(
                archive.read("better_character/payload_manifest.json")
            )

        self.assertEqual(set(complete_manifest["targets"]), set(TARGETS))
        self.assertEqual(set(complete_manifest["components"]["studio"]), set(TARGETS))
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
        self.assertEqual(compact_assets, {"better_character-0.1.0-compact.zip", "SHA256SUMS"})

    def test_nightly_is_a_distinct_untested_debug_build_with_complete_layout(self):
        for target, executable in TARGETS.items():
            folder = self.artifacts / f"native-{target}"
            metadata_path = folder / "build-info.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["profile"] = "debug"
            metadata["source_commit"] = "a" * 40
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        nightly_dir = self.output / "nightly"
        source_commit = "a" * 40
        addon_zip, checksums = build_nightly(
            self.artifacts,
            self.repo,
            nightly_dir,
            "0.1.0",
            source_commit=source_commit,
        )
        manifest = verify_nightly_bundle(
            addon_zip,
            self.repo,
            "0.1.0",
            source_commit=source_commit,
        )

        self.assertEqual(addon_zip.name, "better_character-nightly.zip")
        self.assertTrue(checksums.is_file())
        self.assertEqual(manifest["edition"], "nightly")
        self.assertEqual(manifest["layout"], "complete")
        self.assertEqual(manifest["channel"], "nightly")
        self.assertEqual(manifest["profile"], "debug")
        self.assertIs(manifest["tested"], False)
        self.assertEqual(manifest["source_commit"], source_commit)

        nightly_members = self.members(addon_zip)
        self.assertIn("better_character/void_window.py", nightly_members)
        for target, executable in TARGETS.items():
            self.assertIn(
                f"better_character/native/bin/{target}/{executable}",
                nightly_members,
            )
            self.assertIn(
                f"better_character/native/runtime/{target}/lib/helper.so",
                nightly_members,
            )
        self.assertFalse((nightly_dir / "compact").exists())
        self.assertFalse((nightly_dir / "complete").exists())

    def test_nightly_rejects_optimized_sidecars(self):
        with self.assertRaisesRegex(ValueError, "debug build"):
            build_nightly(
                self.artifacts,
                self.repo,
                self.output / "nightly",
                "0.1.0",
            )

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
