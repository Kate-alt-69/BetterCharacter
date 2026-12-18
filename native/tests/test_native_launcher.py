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
            index = root / "bin.zip"
            with zipfile.ZipFile(index, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", "{}")
                archive.writestr("manifest.json", '{"duplicate":true}')
            outer_hash = hashlib.sha256(index.read_bytes()).hexdigest()
            checksum_zip = root / "bin.sha.zip"
            manifest_payload = b'{"duplicate":true}'
            checksums = [
                f"{outer_hash}  bin.zip",
                f"{hashlib.sha256(manifest_payload).hexdigest()}  manifest.json",
            ]
            with zipfile.ZipFile(checksum_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("SHA256SUMS", chr(10).join(checksums))
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_bundle_checksum(index, checksum_zip, "SHA256SUMS")

    def test_verifies_index_and_platform_asset_member_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            index = root / "bin.zip"
            asset_name = "bin-windows-x86_64.zip"
            platform_bundle = root / asset_name
            member_name = "bin/windows-x86_64/better-character.exe"

            with zipfile.ZipFile(index, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", '{"format_version":2}')

            def write_platform(binary_payload):
                with zipfile.ZipFile(platform_bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr(member_name, binary_payload)

            def write_checksums(member_hash):
                manifest_payload = b'{"format_version":2}'
                lines = [
                    f"{hashlib.sha256(index.read_bytes()).hexdigest()}  bin.zip",
                    f"{hashlib.sha256(manifest_payload).hexdigest()}  manifest.json",
                    f"{hashlib.sha256(platform_bundle.read_bytes()).hexdigest()}  {asset_name}",
                    f"{member_hash}  {asset_name}::{member_name}",
                ]
                checksum_zip = root / "bin.sha.zip"
                with zipfile.ZipFile(checksum_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("SHA256SUMS", chr(10).join(lines))
                return checksum_zip

            binary_payload = b"release payload"
            write_platform(binary_payload)
            checksum_zip = write_checksums(hashlib.sha256(binary_payload).hexdigest())
            checksum_index = native_launcher._verify_bundle_checksum(
                index, checksum_zip, "SHA256SUMS"
            )
            members = native_launcher._verify_platform_bundle(
                platform_bundle, asset_name, checksum_index
            )
            self.assertIn(member_name, members)

            # Re-hash the outer archive while keeping its member digest stale.
            write_platform(b"tampered binary")
            checksum_zip = write_checksums(hashlib.sha256(binary_payload).hexdigest())
            checksum_index = native_launcher._verify_bundle_checksum(
                index, checksum_zip, "SHA256SUMS"
            )
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_platform_bundle(
                    platform_bundle, asset_name, checksum_index
                )

            platform_bundle.write_bytes(b"not a ZIP")
            with self.assertRaises(native_launcher.NativeLaunchError):
                native_launcher._verify_platform_bundle(
                    platform_bundle, asset_name, checksum_index
                )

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
