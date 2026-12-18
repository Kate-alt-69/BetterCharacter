#!/usr/bin/env python3
"""Build Compact or Complete per-platform native release assets."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

TARGETS = {
    "windows-x86_64": "better-character.exe",
    "linux-x86_64": "better-character",
    "macos-aarch64": "better-character",
}
FORMAT_VERSION = 2


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _runtime_files(artifact_root: Path, target: str) -> list[Path]:
    root = artifact_root / "runtime" / target
    if not root.exists():
        return []
    return sorted(
        path for path in root.rglob("*")
        if path.is_file() and not path.name.startswith(".")
    )


def _zip_tree(source_root: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        destination,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for path in sorted(source_root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source_root).as_posix())


def _read_cargo_version(native_root: Path) -> str | None:
    cargo_manifest = (native_root / "Cargo.toml").read_text(encoding="utf-8")
    in_package = False
    for line in cargo_manifest.splitlines():
        item = line.strip()
        if item.startswith("["):
            in_package = item == "[package]"
        elif in_package and item.startswith("version") and "=" in item:
            return item.split("=", 1)[1].strip().strip('"')
    return None


def build_release(
    artifact_dir: Path,
    native_root: Path,
    output_dir: Path,
    version: str,
    channel: str,
) -> tuple[Path, Path]:
    if channel not in {"compact", "complete"}:
        raise ValueError("channel must be compact or complete")
    if not version or any(character not in "0123456789.-" for character in version):
        raise ValueError("version must be a plain numeric semantic version")
    if _read_cargo_version(native_root) != version:
        raise ValueError("Release version must match native/Cargo.toml package version")

    release_config_path = native_root.parent / "better_character" / "native_release.json"
    release_config = json.loads(release_config_path.read_text(encoding="utf-8"))
    if release_config.get("version") != version:
        raise ValueError("Release version must match better_character/native_release.json")

    channels = release_config["channels"]
    expected_tag = channels[channel]["tag"]
    tag = f"v{version}-{channel}"
    if expected_tag != tag:
        raise ValueError(
            f"Release pin mismatch: update native_release.json to version {version} and tag {tag} before publishing"
        )

    assets = release_config["assets"]
    index_name = assets["index_bundle"]
    platform_pattern = assets["platform_bundle_pattern"]
    checksum_name = assets["checksum_bundle"]
    output_dir.mkdir(parents=True, exist_ok=True)

    checksum_lines: list[str] = []
    target_manifest: dict[str, dict[str, object]] = {}
    with tempfile.TemporaryDirectory(prefix="better-character-release-") as temp:
        root = Path(temp)
        index_root = root / "index"
        index_root.mkdir()

        for target, executable_name in TARGETS.items():
            artifact_root = artifact_dir / f"native-{target}"
            binary = artifact_root / executable_name
            if not binary.is_file():
                raise FileNotFoundError(f"Missing build artifact: {binary}")

            asset_name = platform_pattern.format(target=target)
            platform_root = root / target
            binary_member = f"bin/{target}/{executable_name}"
            binary_destination = platform_root / binary_member
            binary_destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(binary, binary_destination)

            runtime_sources = _runtime_files(artifact_root, target)
            runtime_members = [
                source.relative_to(artifact_root).as_posix()
                for source in runtime_sources
            ]

            if channel == "complete":
                for source, relative in zip(runtime_sources, runtime_members):
                    destination = platform_root / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)

            platform_bundle = output_dir / asset_name
            _zip_tree(platform_root, platform_bundle)

            target_manifest[target] = {
                "asset": asset_name,
                "binary": binary_member,
                "runtime": runtime_members,
            }

        manifest = {
            "format_version": FORMAT_VERSION,
            "version": version,
            "release_tag": tag,
            "channel": channel,
            "targets": target_manifest,
        }
        manifest_path = index_root / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        index_bundle = output_dir / index_name
        _zip_tree(index_root, index_bundle)

    # SHA256SUMS covers the small index, its members, every platform archive,
    # and each file inside every platform archive. The target-specific prefix
    # prevents identical member paths from different archives being ambiguous.
    checksum_lines.append(f"{sha256_file(index_bundle)}  {index_name}")
    with zipfile.ZipFile(index_bundle, "r") as index_archive:
        for info in sorted(index_archive.infolist(), key=lambda item: item.filename):
            if not info.is_dir():
                checksum_lines.append(
                    f"{sha256_bytes(index_archive.read(info))}  {info.filename}"
                )

    for target in TARGETS:
        asset_name = platform_pattern.format(target=target)
        platform_bundle = output_dir / asset_name
        checksum_lines.append(f"{sha256_file(platform_bundle)}  {asset_name}")
        with zipfile.ZipFile(platform_bundle, "r") as archive:
            for info in sorted(archive.infolist(), key=lambda item: item.filename):
                if not info.is_dir():
                    checksum_lines.append(
                        f"{sha256_bytes(archive.read(info))}  {asset_name}::{info.filename}"
                    )

    checksum_text = "\n".join(checksum_lines) + "\n"
    checksum_path = output_dir / checksum_name
    with tempfile.TemporaryDirectory(prefix="better-character-checksum-") as temp:
        checksum_file = Path(temp) / "SHA256SUMS"
        checksum_file.write_text(checksum_text, encoding="utf-8")
        with zipfile.ZipFile(
            checksum_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            archive.write(checksum_file, assets["checksum_member"])

    return index_bundle, checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", required=True, type=Path)
    parser.add_argument("--native-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", required=True, choices=("compact", "complete"))
    args = parser.parse_args()

    index_bundle, checksum = build_release(
        artifact_dir=args.artifact_dir,
        native_root=args.native_root,
        output_dir=args.output_dir,
        version=args.version,
        channel=args.channel,
    )
    print(f"Created {index_bundle} ({index_bundle.stat().st_size:,} bytes)")
    print(f"Created {checksum} ({checksum.stat().st_size:,} bytes)")
    for target in TARGETS:
        asset_name = f"bin-{target}.zip"
        asset = args.output_dir / asset_name
        print(f"Created {asset} ({asset.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
