#!/usr/bin/env python3
"""Verify the real Compact and Complete archives produced from CI artifacts."""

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


def read_manifest(bundle: Path) -> tuple[dict, set[str]]:
    with zipfile.ZipFile(bundle, "r") as archive:
        names = {info.filename for info in archive.infolist() if not info.is_dir()}
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
    return manifest, names


def verify_release_root(release_root: Path, version: str) -> None:
    manifests = {}
    contents = {}

    for channel in ("compact", "complete"):
        folder = release_root / channel
        bundle = folder / "bin.zip"
        checksums = folder / "bin.sha.zip"
        if not bundle.is_file() or not checksums.is_file():
            raise RuntimeError(f"{channel} is missing bin.zip or bin.sha.zip")

        native_launcher._verify_bundle_checksum(
            bundle,
            checksums,
            "SHA256SUMS",
        )

        manifest, names = read_manifest(bundle)
        expected_tag = f"v{version}-{channel}"
        if manifest.get("format_version") != 1:
            raise RuntimeError(f"{channel} has an unsupported manifest format")
        if manifest.get("version") != version or manifest.get("release_tag") != expected_tag:
            raise RuntimeError(f"{channel} manifest does not match {expected_tag}")
        if manifest.get("channel") != channel:
            raise RuntimeError(f"{channel} archive has the wrong channel marker")
        if set(manifest.get("targets", {})) != set(TARGETS):
            raise RuntimeError(f"{channel} does not contain exactly the supported platform targets")

        for target, executable in TARGETS.items():
            entry = manifest["targets"][target]
            expected_binary = f"bin/{target}/{executable}"
            if entry.get("binary") != expected_binary or expected_binary not in names:
                raise RuntimeError(f"{channel} is missing the executable for {target}")

            runtime = entry.get("runtime")
            if not isinstance(runtime, list) or len(runtime) != len(set(runtime)):
                raise RuntimeError(f"{channel} has an invalid runtime list for {target}")
            for member in runtime:
                native_launcher._safe_member_path(member)

        manifests[channel] = manifest
        contents[channel] = names

        print(
            f"{channel}: bin.zip={bundle.stat().st_size:,} bytes, "
            f"bin.sha.zip={checksums.stat().st_size:,} bytes"
        )

    for target in TARGETS:
        compact_runtime = set(manifests["compact"]["targets"][target]["runtime"])
        complete_runtime = set(manifests["complete"]["targets"][target]["runtime"])
        if compact_runtime != complete_runtime:
            raise RuntimeError(f"Compact and Complete runtime requirements differ for {target}")

        if compact_runtime & contents["compact"]:
            raise RuntimeError(f"Compact unexpectedly contains sidecar runtime files for {target}")
        missing = compact_runtime - contents["complete"]
        if missing:
            raise RuntimeError(
                f"Complete is missing required runtime files for {target}: {sorted(missing)}"
            )

    print("Both release bundles passed manifest, content and SHA-256 verification.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()

    verify_release_root(args.release_root, args.version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
