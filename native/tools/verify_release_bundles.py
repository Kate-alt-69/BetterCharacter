#!/usr/bin/env python3
"""Verify Compact and Complete indexes and their platform-specific assets."""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "better_character"))
sys.path.insert(0, str(REPO_ROOT / "native"))

import native_launcher
from tools.package_release import TARGETS


def read_manifest(index_bundle: Path, manifest_member: str) -> dict:
    try:
        with zipfile.ZipFile(index_bundle, "r") as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
            if names != [manifest_member]:
                raise RuntimeError(
                    f"Index must contain only {manifest_member}; found {names}"
                )
            return json.loads(archive.read(manifest_member).decode("utf-8"))
    except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid release index: {exc}") from exc


def verify_release_root(release_root: Path, version: str) -> dict[str, dict]:
    config = native_launcher._read_config()
    assets_config = config["assets"]
    index_name = assets_config["index_bundle"]
    checksum_name = assets_config["checksum_bundle"]
    pattern = assets_config["platform_bundle_pattern"]
    all_manifests: dict[str, dict] = {}
    all_members: dict[str, dict[str, set[str]]] = {}

    for channel in ("compact", "complete"):
        folder = release_root / channel
        index_path = folder / index_name
        checksum_path = folder / checksum_name
        if not index_path.is_file() or not checksum_path.is_file():
            raise RuntimeError(f"{channel} is missing {index_name} or {checksum_name}")

        checksum_index = native_launcher._verify_bundle_checksum(
            index_path,
            checksum_path,
            assets_config["checksum_member"],
        )
        manifest = read_manifest(index_path, assets_config["manifest_member"])
        expected_tag = config["channels"][channel]["tag"]

        if manifest.get("format_version") != 2:
            raise RuntimeError(f"{channel} has an unsupported manifest format")
        if manifest.get("version") != version or version != config["version"]:
            raise RuntimeError(f"{channel} manifest does not match pinned version {version}")
        if manifest.get("release_tag") != expected_tag:
            raise RuntimeError(f"{channel} manifest does not match pinned tag {expected_tag}")
        if manifest.get("channel") != channel:
            raise RuntimeError(f"{channel} index has the wrong channel marker")
        if set(manifest.get("targets", {})) != set(TARGETS):
            raise RuntimeError(f"{channel} does not list exactly the supported platforms")

        channel_members: dict[str, set[str]] = {}
        for target, executable in TARGETS.items():
            entry = manifest["targets"][target]
            asset_name = pattern.format(target=target)
            expected_binary = f"bin/{target}/{executable}"

            if entry.get("asset") != asset_name:
                raise RuntimeError(f"{channel} has an unexpected asset name for {target}")
            if entry.get("binary") != expected_binary:
                raise RuntimeError(f"{channel} has an unexpected executable path for {target}")

            runtime = entry.get("runtime")
            if not isinstance(runtime, list) or len(runtime) != len(set(runtime)):
                raise RuntimeError(f"{channel} has an invalid runtime list for {target}")
            for member in runtime:
                native_launcher._safe_member_path(member)

            platform_path = folder / asset_name
            if not platform_path.is_file():
                raise RuntimeError(f"{channel} is missing {asset_name}")
            members = native_launcher._verify_platform_bundle(
                platform_path,
                asset_name,
                checksum_index,
            )
            if expected_binary not in members:
                raise RuntimeError(f"{channel} {asset_name} is missing {expected_binary}")

            runtime_set = set(runtime)
            if channel == "compact" and runtime_set & members:
                raise RuntimeError(f"Compact {asset_name} unexpectedly contains runtime files")
            if channel == "complete" and not runtime_set.issubset(members):
                missing = sorted(runtime_set - members)
                raise RuntimeError(f"Complete {asset_name} is missing runtime files: {missing}")

            channel_members[target] = members
            print(
                f"{channel}/{asset_name}: {platform_path.stat().st_size:,} bytes "
                f"({len(runtime_set)} declared runtime files)"
            )

        all_manifests[channel] = manifest
        all_members[channel] = channel_members
        print(
            f"{channel}/{index_name}: {index_path.stat().st_size:,} bytes; "
            f"{checksum_name}: {checksum_path.stat().st_size:,} bytes"
        )

    compact_targets = all_manifests["compact"]["targets"]
    complete_targets = all_manifests["complete"]["targets"]
    for target in TARGETS:
        compact_runtime = set(compact_targets[target]["runtime"])
        complete_runtime = set(complete_targets[target]["runtime"])
        if compact_runtime != complete_runtime:
            raise RuntimeError(f"Compact and Complete runtime requirements differ for {target}")

        compact_members = all_members["compact"][target]
        complete_members = all_members["complete"][target]
        compact_executable_files = compact_members - compact_runtime
        complete_executable_files = complete_members - complete_runtime
        if compact_executable_files != complete_executable_files:
            raise RuntimeError(
                f"Compact and Complete base payloads differ for {target}"
            )

    print("Both release channels passed index, platform asset, and SHA-256 verification.")
    return all_manifests


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()

    verify_release_root(args.release_root, args.version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
