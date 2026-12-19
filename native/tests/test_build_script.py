from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("better_character_build", REPO_ROOT / "build.py")
build_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(build_script)


class DevelopmentBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addon = self.root / "better_character"
        self.native = self.root / "native"
        self.artifacts = self.root / "artifacts"
        self.output = self.root / "output"
        self.addon.mkdir()
        self.native.mkdir()

        (self.native / "Cargo.toml").write_text(
            '[package]\nname = "better-character"\nversion = "0.1.0"\n',
            encoding="utf-8",
        )
        (self.addon / "native_release.json").write_text(
            json.dumps({"version": "0.1.0"}),
            encoding="utf-8",
        )
        (self.addon / "blender_manifest.toml").write_text(
            'schema_version = "1.0.0"\nid = "better_character"\nversion = "0.1.0"\ntype = "add-on"\n',
            encoding="utf-8",
        )
        for filename in ("__init__.py", "native_launcher.py", "void_window.py"):
            (self.addon / filename).write_text(f"# {filename}\n", encoding="utf-8")

        self.artifact_root = self.artifacts / "native-windows-x86_64"
        self.artifact_root.mkdir(parents=True)
        (self.artifact_root / "better-character.exe").write_bytes(b"development studio executable")

    def tearDown(self):
        self.temp.cleanup()

    def _patch_project_paths(self):
        return (
            patch.object(build_script, "ADDON_DIR", self.addon),
            patch.object(build_script, "NATIVE_DIR", self.native),
            patch.object(build_script, "CARGO_MANIFEST", self.native / "Cargo.toml"),
        )

    def test_development_zip_is_host_only_and_embeds_the_native_sidecar(self):
        with self._patch_project_paths()[0], self._patch_project_paths()[1], self._patch_project_paths()[2]:
            output = build_script.package_development_host(
                self.artifacts,
                self.output,
                "x86_64-pc-windows-msvc",
                "debug",
            )

        self.assertEqual(output.name, "better_character-0.1.0-dev.zip")
        with zipfile.ZipFile(output, "r") as archive:
            members = set(archive.namelist())
            manifest = json.loads(archive.read("better_character/payload_manifest.json"))

        self.assertIn(
            "better_character/native/bin/windows-x86_64/better-character.exe",
            members,
        )
        self.assertIn("better_character/void_window.py", members)
        self.assertEqual(manifest["edition"], "development")
        self.assertEqual(manifest["layout"], "host")
        self.assertEqual(manifest["channel"], "development")
        self.assertIs(manifest["tested"], False)
        self.assertEqual(manifest["profile"], "debug")
        self.assertEqual(manifest["targets"], ["windows-x86_64"])
        self.assertIn(
            "native/bin/windows-x86_64/better-character.exe",
            manifest["files"],
        )

    def test_development_package_fails_when_sidecar_is_missing(self):
        (self.artifact_root / "better-character.exe").unlink()
        with self._patch_project_paths()[0], self._patch_project_paths()[1], self._patch_project_paths()[2]:
            with self.assertRaises(FileNotFoundError):
                build_script.package_development_host(
                    self.artifacts,
                    self.output,
                    "x86_64-pc-windows-msvc",
                    "debug",
                )


if __name__ == "__main__":
    unittest.main()
