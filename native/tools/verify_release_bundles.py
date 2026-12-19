#!/usr/bin/env python3
"""Validate a versioned release pair or a Complete-only nightly Blender extension."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tomllib
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "native"))

from tools.package_release import TARGETS


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_zip(path: Path) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            files: dict[str, bytes] = {}
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if name in files:
                    raise RuntimeError(f"{path.name} contains duplicate member {name}")
                if name.startswith("/") or "\\" in name or any(
                    part in {"", ".", ".."} for part in name.split("/")
                ):
                    raise RuntimeError(f"{path.name} contains unsafe member {name}")
                files[name] = archive.read(info)
            return files
    except (OSError, zipfile.BadZipFile) as exc:
        raise RuntimeError(f"Cannot read {path}: {exc}") from exc


def _verify_checksums(folder: Path, expected_assets: list[str]) -> None:
    checksum_file = folder / "SHA256SUMS"
    if not checksum_file.is_file():
        raise RuntimeError(f"{folder.name} is missing SHA256SUMS")
    entries = {}
    for line in checksum_file.read_text(encoding="utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        if not separator or len(digest) != 64 or name in entries:
            raise RuntimeError(f"{folder.name} contains an invalid SHA256SUMS entry")
        entries[name] = digest
    if set(entries) != set(expected_assets):
        raise RuntimeError(
            f"{folder.name} checksum file does not list exactly its package assets: "
            f"{sorted(entries)}"
        )
    for name, digest in entries.items():
        path = folder / name
        if not path.is_file() or sha256(path.read_bytes()) != digest:
            raise RuntimeError(f"{folder.name}/{name} failed SHA-256 validation")


def verify_release_root(
    release_root: Path,
    repo_root: Path,
    version: str,
    *,
    editions: tuple[str, ...] = ("compact", "complete"),
    channel: str = "release",
) -> dict:
    if not editions or len(set(editions)) != len(editions):
        raise ValueError("Select one or more unique editions to verify")
    if not set(editions) <= {"compact", "complete"}:
        raise ValueError("Only Compact and Complete editions can be verified")
    if "compact" in editions and "complete" not in editions:
        # Compact assets are validated against the matching Complete component archives.
        # A compact-only verification does not require the Complete add-on ZIP itself.
        pass
    if channel not in {"release", "nightly"}:
        raise ValueError("Build channel must be 'release' or 'nightly'")
    if channel == "nightly" and editions != ("complete",):
        raise ValueError("Nightly verification is Complete-only")

    addon_root = repo_root / "better_character"
    config = json.loads((addon_root / "native_release.json").read_text(encoding="utf-8"))
    if config.get("version") != version:
        raise RuntimeError("Source release configuration does not match requested version")

    source_files = {
        path.relative_to(addon_root).as_posix()
        for path in addon_root.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
        and path.name != "payload_manifest.json"
        and not path.relative_to(addon_root).as_posix().startswith("native/")
    }
    compact_files = source_files - {"void_window.py"}
    all_manifests = {}
    all_packaged = {}

    for edition in editions:
        folder = release_root / edition
        addon_asset = config["editions"][edition]["addon_asset"]
        if channel == "nightly" and edition == "complete":
            addon_asset = "better_character-nightly-complete.zip"

        expected_assets = [addon_asset]
        if edition == "complete":
            expected_assets += [
                config["components"]["studio_asset_pattern"].format(target=target)
                for target in TARGETS
            ]
            expected_assets.append(config["components"]["stage_window_asset"])
        _verify_checksums(folder, expected_assets)

        addon_zip = _read_zip(folder / addon_asset)
        prefix = "better_character/"
        if not addon_zip or not all(name.startswith(prefix) for name in addon_zip):
            raise RuntimeError(f"{edition} archive must contain one top-level {prefix} folder")

        packaged = {name[len(prefix):]: data for name, data in addon_zip.items()}
        manifest_raw = packaged.get("blender_manifest.toml")
        if manifest_raw is None:
            raise RuntimeError(f"{edition} add-on is missing its Blender extension manifest")
        try:
            blender_manifest = tomllib.loads(manifest_raw.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise RuntimeError(f"{edition} has an invalid Blender extension manifest: {exc}") from exc
        if (
            blender_manifest.get("id") != "better_character"
            or blender_manifest.get("version") != version
            or blender_manifest.get("type") != "add-on"
        ):
            raise RuntimeError(
                f"{edition} archive folder must match a valid better_character add-on manifest"
            )
        if "__init__.py" not in packaged:
            raise RuntimeError(f"{edition} add-on is missing its package entry point")

        payload_manifest_raw = packaged.pop("payload_manifest.json", None)
        if payload_manifest_raw is None:
            raise RuntimeError(f"{edition} add-on is missing payload_manifest.json")
        manifest = json.loads(payload_manifest_raw.decode("utf-8"))
        if (
            manifest.get("schema_version") != 1
            or manifest.get("version") != version
            or manifest.get("edition") != edition
            or manifest.get("channel", "release") != channel
        ):
            raise RuntimeError(f"{edition} payload manifest has the wrong edition/version/channel")

        expected_source_set = compact_files if edition == "compact" else source_files
        missing = sorted(expected_source_set - set(packaged))
        if missing:
            raise RuntimeError(f"{edition} add-on is missing source files: {missing}")

        if edition == "compact":
            if "void_window.py" in packaged or any(name.startswith("native/") for name in packaged):
                raise RuntimeError("Compact must not embed the floating window or Studio binaries")
            if set(packaged) != expected_source_set:
                raise RuntimeError("Compact contains unexpected add-on files")
        else:
            if "void_window.py" not in packaged:
                raise RuntimeError("Complete edition is missing the floating Stage window script")
            expected_native_files = {
                f"native/{member}"
                for component in manifest["components"]["studio"].values()
                for member in component.get("members", {})
            }
            expected_complete_files = expected_source_set | expected_native_files
            if set(packaged) != expected_complete_files:
                missing = sorted(expected_complete_files - set(packaged))
                unexpected = sorted(set(packaged) - expected_complete_files)
                raise RuntimeError(
                    f"Complete payload does not exactly match its script/binary/runtime set "
                    f"(missing: {missing}; unexpected: {unexpected})"
                )

        file_hashes = manifest.get("files")
        if not isinstance(file_hashes, dict) or set(file_hashes) != set(packaged):
            raise RuntimeError(f"{edition} payload manifest file list does not match its ZIP")
        for name, data in packaged.items():
            if sha256(data) != file_hashes[name]:
                raise RuntimeError(f"{edition} packaged file failed SHA-256: {name}")

        components = manifest.get("components", {})
        if set(components.get("studio", {})) != set(TARGETS) or "stage_window" not in components:
            raise RuntimeError(f"{edition} payload manifest has an incomplete component list")
        all_manifests[edition] = manifest
        all_packaged[edition] = packaged
        print(
            f"{edition}: {addon_asset} ({(folder / addon_asset).stat().st_size:,} bytes), "
            f"{len(packaged)} add-on files verified"
        )

    compact_components = (
        all_manifests["compact"]["components"] if "compact" in all_manifests else None
    )
    complete_components = (
        all_manifests["complete"]["components"] if "complete" in all_manifests else None
    )
    if compact_components is not None and complete_components is not None:
        if compact_components != complete_components:
            raise RuntimeError("Compact and Complete on-demand component manifests differ")

    component_manifest = complete_components or compact_components
    if component_manifest is None:
        raise RuntimeError("No component manifest was available for verification")

    complete_dir = release_root / "complete"
    complete_packaged = all_packaged.get("complete")
    for target, executable in TARGETS.items():
        component = component_manifest["studio"][target]
        expected_asset = config["components"]["studio_asset_pattern"].format(target=target)
        if component.get("asset") != expected_asset:
            raise RuntimeError(f"Wrong Studio asset for {target}")
        asset = complete_dir / expected_asset
        if not asset.is_file() or sha256(asset.read_bytes()) != component["sha256"]:
            raise RuntimeError(f"Studio component archive hash mismatch for {target}")
        members = _read_zip(asset)
        if set(members) != set(component["members"]):
            raise RuntimeError(f"Studio component member list mismatch for {target}")
        if f"bin/{target}/{executable}" not in members:
            raise RuntimeError(f"Studio component does not contain the {target} executable")
        for name, data in members.items():
            if sha256(data) != component["members"][name]:
                raise RuntimeError(f"Studio component member hash mismatch: {name}")
            embedded_name = f"native/{name}"
            if complete_packaged is not None and complete_packaged.get(embedded_name) != data:
                raise RuntimeError(
                    f"Complete embedded component differs from its Studio asset: {embedded_name}"
                )
        print(f"complete/{expected_asset}: {len(members)} members verified")

    window_component = component_manifest["stage_window"]
    window_asset = complete_dir / config["components"]["stage_window_asset"]
    if not window_asset.is_file() or sha256(window_asset.read_bytes()) != window_component["sha256"]:
        raise RuntimeError("Floating Stage window component archive hash mismatch")
    window_members = _read_zip(window_asset)
    if set(window_members) != set(window_component["members"]) or set(window_members) != {"void_window.py"}:
        raise RuntimeError("Floating Stage window component has an unexpected payload")
    for name, data in window_members.items():
        if sha256(data) != window_component["members"][name]:
            raise RuntimeError(f"Floating Stage window component hash mismatch: {name}")
        if complete_packaged is not None and complete_packaged.get(name) != data:
            raise RuntimeError(
                "Complete's embedded floating Stage module differs from its component asset"
            )

    if channel == "nightly":
        print("Nightly is Complete-only and is not a GitHub Release or pre-release.")
    elif set(editions) == {"compact", "complete"}:
        print("Both versioned editions and all on-demand components passed SHA-256 verification.")
    else:
        print(f"The {editions[0].title()} edition and its component assets passed SHA-256 verification.")
    return all_manifests


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--version", required=True)
    parser.add_argument("--edition", action="append", choices=("compact", "complete"))
    parser.add_argument("--channel", choices=("release", "nightly"), default="release")
    args = parser.parse_args()
    verify_release_root(
        args.release_root,
        args.repo_root,
        args.version,
        editions=tuple(args.edition or ("compact", "complete")),
        channel=args.channel,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
