from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "better_character"))
sys.path.insert(0, str(Path(__file__).parents[1]))

import native_launcher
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
            "assets": {
                "index_bundle": "bin.zip",
                "platform_bundle_pattern": "bin-{target}.zip",
                "checksum_bundle": "bin.sha.zip",
                "checksum_member": "SHA256SUMS",
                "manifest_member": "manifest.json",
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
            runtime = folder / "runtime" / target
            runtime.mkdir(parents=True)
            (runtime / "helper.dat").write_bytes(f"runtime payload for {target}".encode())

    def tearDown(self):
        self.temp.cleanup()

    def _read_manifest(self, index_bundle):
        with zipfile.ZipFile(index_bundle) as archive:
            self.assertEqual(archive.namelist(), ["manifest.json"])
            return json.loads(archive.read("manifest.json"))

    def _verify_all_platform_assets(self, output_dir, manifest, checksum_path):
        checksum_index = native_launcher._verify_bundle_checksum(
            output_dir / "bin.zip",
            checksum_path,
            "SHA256SUMS",
        )
        for target in TARGETS:
            entry = manifest["targets"][target]
            asset_name = entry["asset"]
            members = native_launcher._verify_platform_bundle(
                output_dir / asset_name,
                asset_name,
                checksum_index,
            )
            self.assertIn(entry["binary"], members)
        return checksum_index

    def test_compact_has_target_binary_only_and_lists_required_runtime(self):
        output = self.output / "compact"
        index_bundle, checksum = build_release(
            self.artifacts, self.native_root, output, "0.1.0", "compact"
        )
        manifest = self._read_manifest(index_bundle)
        self.assertEqual(manifest["format_version"], 2)
        self.assertEqual(manifest["channel"], "compact")

        for target in TARGETS:
            entry = manifest["targets"][target]
            self.assertEqual(entry["asset"], f"bin-{target}.zip")
            runtime_member = f"runtime/{target}/helper.dat"
            self.assertIn(runtime_member, entry["runtime"])
            with zipfile.ZipFile(output / entry["asset"]) as archive:
                self.assertIn(entry["binary"], archive.namelist())
                self.assertNotIn(runtime_member, archive.namelist())

        self._verify_all_platform_assets(output, manifest, checksum)
        self.assertTrue((output / "bin.sha.zip").is_file())

    def test_complete_includes_platform_specific_runtime_payloads(self):
        output = self.output / "complete"
        index_bundle, checksum = build_release(
            self.artifacts, self.native_root, output, "0.1.0", "complete"
        )
        manifest = self._read_manifest(index_bundle)
        self.assertEqual(manifest["channel"], "complete")

        for target in TARGETS:
            entry = manifest["targets"][target]
            runtime_member = f"runtime/{target}/helper.dat"
            with zipfile.ZipFile(output / entry["asset"]) as archive:
                self.assertIn(entry["binary"], archive.namelist())
                self.assertIn(runtime_member, archive.namelist())

        self._verify_all_platform_assets(output, manifest, checksum)
        with zipfile.ZipFile(checksum) as archive:
            sums = archive.read("SHA256SUMS").decode()
        self.assertIn("  bin.zip", sums)
        for target in TARGETS:
            self.assertIn(f"  bin-{target}.zip", sums)
            self.assertIn(
                f"  bin-{target}.zip::runtime/{target}/helper.dat",
                sums,
            )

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
