from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "better_character"))

import native_launcher


class NativeLauncherTests(unittest.TestCase):
    def test_rejects_archive_path_traversal(self):
        for path in ("../outside", "/absolute/path", "C:/outside.exe", "runtime\\..\\escape"):
            with self.subTest(path=path):
                with self.assertRaises(native_launcher.NativeLaunchError):
                    native_launcher._safe_member_path(path)

    def test_accepts_expected_studio_member(self):
        member = native_launcher._safe_member_path(
            "bin/windows-x86_64/better-character.exe"
        )
        self.assertEqual(
            member.parts,
            ("bin", "windows-x86_64", "better-character.exe"),
        )

    def test_rejects_noncanonical_archive_paths(self):
        for path in ("bin//app", "bin/./app", "bin/sub:stream/app"):
            with self.subTest(path=path):
                with self.assertRaises(native_launcher.NativeLaunchError):
                    native_launcher._safe_member_path(path)

    def test_rejects_duplicate_members_and_wrong_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "studio.zip"
            with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("bin/windows-x86_64/better-character.exe", b"binary")
                archive.writestr("bin/windows-x86_64/better-character.exe", b"duplicate")
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_archive(bundle, {"members": {}})

            clean = Path(temp) / "clean.zip"
            with zipfile.ZipFile(clean, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("bin/windows-x86_64/better-character.exe", b"binary")
            wrong = {
                "members": {
                    "bin/windows-x86_64/better-character.exe": "0" * 64
                }
            }
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_archive(clean, wrong)

    def test_verifies_exact_member_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "studio.zip"
            payload = b"verified executable payload"
            member = "bin/windows-x86_64/better-character.exe"
            with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(member, payload)
            component = {"members": {member: hashlib.sha256(payload).hexdigest()}}
            native_launcher._verify_archive(bundle, component)

    def test_reads_edition_pins_and_source_checkout_defaults(self):
        config = native_launcher._read_config()
        self.assertEqual(config["default_edition"], "compact")
        self.assertEqual(
            config["editions"]["compact"]["tag"],
            f'v{config["version"]}-compact',
        )
        self.assertEqual(
            config["editions"]["complete"]["tag"],
            f'v{config["version"]}-complete',
        )
        self.assertEqual(native_launcher.current_edition(), "Development")

    def test_verifies_installed_addon_payload_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            module = root / "verified.py"
            module.write_bytes(b"trusted module")
            manifest = {
                "files": {
                    "verified.py": hashlib.sha256(b"trusted module").hexdigest()
                }
            }
            with patch.object(native_launcher, "_addon_root", return_value=root):
                native_launcher._verify_packaged_files(manifest)
                module.write_bytes(b"modified module")
                with self.assertRaisesRegex(
                    native_launcher.NativeLaunchError, "SHA-256"
                ):
                    native_launcher._verify_packaged_files(manifest)

    def test_rejects_unknown_ui_before_install(self):
        with self.assertRaisesRegex(native_launcher.NativeLaunchError, "Unknown native UI"):
            native_launcher.launch_native_ui("not-a-real-ui")


if __name__ == "__main__":
    unittest.main()
