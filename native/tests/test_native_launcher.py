from __future__ import annotations

import hashlib
import json
import shutil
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

    def _write_fixture_addon(self, root: Path, edition: str, packaged_files: dict[str, bytes], components: dict):
        config = native_launcher._read_config()
        (root / "native_release.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
        hashes = {
            name: hashlib.sha256(data).hexdigest()
            for name, data in packaged_files.items()
        }
        if edition == "development":
            layout = "host"
            channel = "development"
            profile = "debug"
            tested = False
        else:
            layout = "complete" if edition in {"complete", "nightly"} else "compact"
            channel = "nightly" if edition == "nightly" else "release"
            profile = "debug" if edition == "nightly" else "release"
            tested = False if edition == "nightly" else True
        (root / "payload_manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "version": config["version"],
                    "edition": edition,
                    "layout": layout,
                    "channel": channel,
                    "profile": profile,
                    "tested": tested,
                    "targets": list(components.get("studio", {})),
                    "files": hashes,
                    "components": components,
                }
            ),
            encoding="utf-8",
        )
        for name, data in packaged_files.items():
            path = root.joinpath(*native_launcher._safe_member_path(name).parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return config

    @staticmethod
    def _full_platform_fixture():
        packaged_files = {"void_window.py": b"verified floating Stage module"}
        studio = {}
        stage_hash = hashlib.sha256(packaged_files["void_window.py"]).hexdigest()
        for target, executable in {
            "windows-x86_64": "better-character.exe",
            "linux-x86_64": "better-character",
            "macos-aarch64": "better-character",
        }.items():
            payload = f"Studio binary for {target}".encode()
            packaged_files[f"native/bin/{target}/{executable}"] = payload
            member = f"bin/{target}/{executable}"
            studio[target] = {
                "members": {member: hashlib.sha256(payload).hexdigest()}
            }
        return packaged_files, {
            "studio": studio,
            "stage_window": {"members": {"void_window.py": stage_hash}},
        }

    def test_complete_uses_its_embedded_platform_binary(self):
        with tempfile.TemporaryDirectory() as temp:
            addon_root = Path(temp) / "better_character"
            addon_root.mkdir()
            packaged_files, components = self._full_platform_fixture()
            binary_member = "native/bin/windows-x86_64/better-character.exe"
            binary_payload = packaged_files[binary_member]
            self._write_fixture_addon(
                addon_root,
                "complete",
                packaged_files,
                components,
            )
            with (
                patch.object(native_launcher, "_addon_root", return_value=addon_root),
                patch.object(native_launcher, "_target_name", return_value="windows-x86_64"),
                patch.object(native_launcher, "_executable_name", return_value="better-character.exe"),
                patch.object(native_launcher.sys, "platform", "win32"),
                patch.object(native_launcher, "_release_for_tag") as release,
            ):
                binary = native_launcher.ensure_native_binary()
                release.assert_not_called()
            self.assertEqual(binary, addon_root / binary_member)
            self.assertEqual(binary.read_bytes(), binary_payload)

    def test_complete_rejects_a_host_only_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            addon_root = Path(temp) / "better_character"
            addon_root.mkdir()
            payload = b"only the Windows binary"
            stage = b"floating Stage module"
            self._write_fixture_addon(
                addon_root,
                "complete",
                {
                    "native/bin/windows-x86_64/better-character.exe": payload,
                    "void_window.py": stage,
                },
                {
                    "studio": {
                        "windows-x86_64": {
                            "members": {
                                "bin/windows-x86_64/better-character.exe":
                                    hashlib.sha256(payload).hexdigest()
                            }
                        }
                    },
                    "stage_window": {
                        "members": {"void_window.py": hashlib.sha256(stage).hexdigest()}
                    },
                },
            )
            with patch.object(native_launcher, "_addon_root", return_value=addon_root):
                with self.assertRaisesRegex(
                    native_launcher.NativeLaunchError, "required Studio platforms"
                ):
                    native_launcher._read_payload_manifest()

    def test_development_package_uses_its_embedded_host_binary_only(self):
        with tempfile.TemporaryDirectory() as temp:
            addon_root = Path(temp) / "better_character"
            addon_root.mkdir()
            target = "windows-x86_64"
            binary_member = f"native/bin/{target}/better-character.exe"
            binary_payload = b"local host development executable"
            stage_payload = b"local floating Stage module"
            self._write_fixture_addon(
                addon_root,
                "development",
                {binary_member: binary_payload, "void_window.py": stage_payload},
                {
                    "studio": {
                        target: {
                            "members": {
                                f"bin/{target}/better-character.exe":
                                    hashlib.sha256(binary_payload).hexdigest()
                            }
                        }
                    },
                    "stage_window": {
                        "members": {"void_window.py": hashlib.sha256(stage_payload).hexdigest()}
                    },
                },
            )
            with (
                patch.object(native_launcher, "_addon_root", return_value=addon_root),
                patch.object(native_launcher, "_target_name", return_value=target),
                patch.object(native_launcher, "_executable_name", return_value="better-character.exe"),
                patch.object(native_launcher.sys, "platform", "win32"),
                patch.object(native_launcher, "_release_for_tag") as release,
            ):
                self.assertEqual(native_launcher.current_edition(), "Development")
                binary = native_launcher.ensure_native_binary()
                release.assert_not_called()
            self.assertEqual(binary, addon_root / binary_member)
            self.assertEqual(binary.read_bytes(), binary_payload)

    def test_nightly_is_not_stable_complete_and_uses_its_embedded_binary(self):
        with tempfile.TemporaryDirectory() as temp:
            addon_root = Path(temp) / "better_character"
            addon_root.mkdir()
            packaged_files, components = self._full_platform_fixture()
            binary_member = "native/bin/windows-x86_64/better-character.exe"
            binary_payload = packaged_files[binary_member]
            self._write_fixture_addon(
                addon_root,
                "nightly",
                packaged_files,
                components,
            )

            with (
                patch.object(native_launcher, "_addon_root", return_value=addon_root),
                patch.object(native_launcher, "_target_name", return_value="windows-x86_64"),
                patch.object(native_launcher, "_executable_name", return_value="better-character.exe"),
                patch.object(native_launcher.sys, "platform", "win32"),
                patch.object(native_launcher, "_release_for_tag") as release,
            ):
                self.assertEqual(native_launcher.current_edition(), "Nightly")
                binary = native_launcher.ensure_native_binary()
                release.assert_not_called()

            self.assertEqual(binary, addon_root / binary_member)
            self.assertEqual(binary.read_bytes(), binary_payload)

    def test_compact_downloads_and_reuses_only_its_platform_component(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            addon_root = base / "better_character"
            addon_root.mkdir()
            config = native_launcher._read_config()
            target = "windows-x86_64"
            binary_name = "better-character.exe"
            binary_member = f"bin/{target}/{binary_name}"
            binary_payload = b"compact target Studio executable"
            runtime_member = f"runtime/{target}/lib/helper.dll"
            runtime_payload = b"required sidecar"
            component_file = base / "studio-windows-x86_64.zip"
            with zipfile.ZipFile(component_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(binary_member, binary_payload)
                archive.writestr(runtime_member, runtime_payload)
            component_members = {
                binary_member: hashlib.sha256(binary_payload).hexdigest(),
                runtime_member: hashlib.sha256(runtime_payload).hexdigest(),
            }
            component = {
                "asset": "studio-windows-x86_64.zip",
                "sha256": native_launcher._sha256_file(component_file),
                "members": component_members,
            }
            self._write_fixture_addon(
                addon_root,
                "compact",
                {},
                {
                    "studio": {target: component},
                    "stage_window": {
                        "asset": "stage-window.zip",
                        "sha256": "0" * 64,
                        "members": {"void_window.py": "0" * 64},
                    },
                },
            )
            install_root = base / "blender-config" / "better_character" / "native"
            install_root.mkdir(parents=True)
            asset = {"name": component["asset"], "browser_download_url": "https://example.invalid/asset"}
            release = {"tag_name": config["components"]["release_tag"]}
            def copy_bundle(_asset, destination, _expected_sha):
                Path(destination).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(component_file, destination)
                return component["sha256"]

            with (
                patch.object(native_launcher, "_addon_root", return_value=addon_root),
                patch.object(native_launcher, "_target_name", return_value=target),
                patch.object(native_launcher, "_executable_name", return_value=binary_name),
                patch.object(native_launcher.sys, "platform", "win32"),
                patch.object(native_launcher, "_install_root", return_value=install_root),
                patch.object(native_launcher, "_release_for_tag", return_value=(release, {component["asset"]: asset})) as get_release,
                patch.object(native_launcher, "_download_asset", side_effect=copy_bundle) as download,
            ):
                binary_first = native_launcher.ensure_native_binary()
                binary_second = native_launcher.ensure_native_binary()
                get_release.assert_called_once_with(config["components"]["release_tag"])
                download.assert_called_once()
            self.assertEqual(binary_first, binary_second)
            self.assertEqual(binary_first.read_bytes(), binary_payload)
            installed_runtime = binary_first.parents[2] / runtime_member
            self.assertEqual(installed_runtime.read_bytes(), runtime_payload)

    def test_rejects_unknown_ui_before_install(self):
        with self.assertRaisesRegex(native_launcher.NativeLaunchError, "Unknown native UI"):
            native_launcher.launch_native_ui("not-a-real-ui")


if __name__ == "__main__":
    unittest.main()
