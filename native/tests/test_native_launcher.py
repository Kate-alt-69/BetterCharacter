from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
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

    def test_accepts_expected_bundle_member(self):
        member = native_launcher._safe_member_path("bin/windows-x86_64/better-character.exe")
        self.assertEqual(member.parts, ("bin", "windows-x86_64", "better-character.exe"))

    def test_verifies_bin_zip_checksum(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "bin.zip"
            bundle.write_bytes(b"release payload")
            checksum = hashlib.sha256(bundle.read_bytes()).hexdigest()
            checksum_zip = root / "bin.sha.zip"
            with zipfile.ZipFile(checksum_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("SHA256SUMS", f"{checksum}  bin.zip")

            native_launcher._verify_bundle_checksum(bundle, checksum_zip, "SHA256SUMS")

            bundle.write_bytes(b"tampered payload")
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_bundle_checksum(bundle, checksum_zip, "SHA256SUMS")

    def test_rejects_unknown_ui_before_install(self):
        with self.assertRaises(native_launcher.NativeLaunchError):
            native_launcher.launch_native_ui("not-a-real-ui", "compact")

    def test_release_config_pins_both_distribution_tags(self):
        config = native_launcher._read_config()
        self.assertEqual(config["default_channel"], "compact")
        self.assertEqual(config["channels"]["compact"]["tag"], f'v{config["version"]}-compact')
        self.assertEqual(config["channels"]["complete"]["tag"], f'v{config["version"]}-complete')


if __name__ == "__main__":
    unittest.main()
