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

    def test_rejects_noncanonical_archive_paths(self):
        for path in ("bin//app", "bin/./app", "bin/sub:stream/app"):
            with self.subTest(path=path):
                with self.assertRaises(native_launcher.NativeLaunchError):
                    native_launcher._safe_member_path(path)

    def test_rejects_duplicate_zip_members_even_with_valid_outer_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "bin.zip"
            with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", "{}")
                archive.writestr("manifest.json", '{"duplicate":true}')
            outer_hash = hashlib.sha256(bundle.read_bytes()).hexdigest()
            checksum_zip = root / "bin.sha.zip"
            checksums = [
                f"{outer_hash}  bin.zip",
                f"{hashlib.sha256(b'{}').hexdigest()}  manifest.json",
            ]
            with zipfile.ZipFile(checksum_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("SHA256SUMS", chr(10).join(checksums))
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_bundle_checksum(bundle, checksum_zip, "SHA256SUMS")

    def test_verifies_outer_and_per_file_checksums(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "bin.zip"
            member_name = "bin/windows-x86_64/better-character.exe"

            def write_bundle(binary_payload):
                with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as release:
                    release.writestr("manifest.json", "{}")
                    release.writestr(member_name, binary_payload)

            def write_checksums(member_hash):
                outer_hash = hashlib.sha256(bundle.read_bytes()).hexdigest()
                checksum_zip = root / "bin.sha.zip"
                lines = [
                    f"{outer_hash}  bin.zip",
                    f"{member_hash}  {member_name}",
                    f"{hashlib.sha256(b'{}').hexdigest()}  manifest.json",
                ]
                with zipfile.ZipFile(checksum_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("SHA256SUMS", chr(10).join(lines))
                return checksum_zip

            binary_payload = b"release payload"
            write_bundle(binary_payload)
            checksum_zip = write_checksums(hashlib.sha256(binary_payload).hexdigest())
            native_launcher._verify_bundle_checksum(bundle, checksum_zip, "SHA256SUMS")

            # Even when an altered ZIP has a matching outer hash, its member hash must fail.
            write_bundle(b"tampered binary")
            checksum_zip = write_checksums(hashlib.sha256(binary_payload).hexdigest())
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_bundle_checksum(bundle, checksum_zip, "SHA256SUMS")

            bundle.write_bytes(b"not a ZIP")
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
