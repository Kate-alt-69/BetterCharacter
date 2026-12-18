#!/usr/bin/env python3
"""Build the bin.zip and bin.sha.zip assets for one native release channel."""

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
FORMAT_VERSION = 1


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _runtime_files(runtime_root: Path, target: str) -> list[Path]:
    target_root = runtime_root / target
    if not target_root.exists():
        return []
    return sorted(
        path for path in target_root.rglob("*")
        if path.is_file() and not path.name.startswith(".")
    )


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

    cargo_manifest = (native_root / "Cargo.toml").read_text(encoding="utf-8")
    in_package = False
    cargo_version = None
    for line in cargo_manifest.splitlines():
        item = line.strip()
        if item.startswith("["):
            in_package = item == "[package]"
        elif in_package and item.startswith("version") and "=" in item:
            cargo_version = item.split("=", 1)[1].strip().strip('"')
            break
    if cargo_version != version:
        raise ValueError("Release version must match native/Cargo.toml package version")

    release_config_path = native_root.parent / "better_character" / "native_release.json"
    release_config = json.loads(release_config_path.read_text(encoding="utf-8"))
    expected_tag = release_config["channels"][channel]["tag"]
    tag = f"v{version}-{channel}"
    if release_config.get("version") != version or expected_tag != tag:
        raise ValueError(
            f"Release pin mismatch: update native_release.json to version {version} and tag {tag} before publishing"
        )
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="better-character-release-") as temp:
        staging = Path(temp) / "bundle"
        staging.mkdir()
        targets: dict[str, dict[str, object]] = {}

        for target, executable_name in TARGETS.items():
            artifact = artifact_dir / f"native-{target}" / executable_name
            if not artifact.is_file():
                raise FileNotFoundError(f"Missing build artifact: {artifact}")

            binary_member = f"bin/{target}/{executable_name}"
            binary_destination = staging / binary_member
            binary_destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(artifact, binary_destination)

            target_artifact_root = artifact_dir / f"native-{target}"
            runtime_sources = _runtime_files(artifact_dir, f"native-{target}/runtime")
            runtime_members = [
                path.relative_to(target_artifact_root).as_posix()
                for path in runtime_sources
            ]

            if channel == "complete":
                for source in runtime_sources:
                    relative = source.relative_to(target_artifact_root).as_posix()
                    destination = staging / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)

            targets[target] = {
                "binary": binary_member,
                # Compact carries the same requirement list but omits these files.
                # The launcher resolves them from the matching Complete release.
                "runtime": runtime_members,
            }

        manifest = {
            "format_version": FORMAT_VERSION,
            "version": version,
            "release_tag": tag,
            "channel": channel,
            "targets": targets,
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        bundle_path = output_dir / "bin.zip"
        with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(staging).as_posix())

    checksum_path = output_dir / "bin.sha.zip"
    checksum_lines = [f"{sha256(bundle_path)}  bin.zip"]
    with zipfile.ZipFile(bundle_path, "r") as bundle:
        for info in sorted(bundle.infolist(), key=lambda item: item.filename):
            if info.is_dir():
                continue
            digest = hashlib.sha256(bundle.read(info)).hexdigest()
            checksum_lines.append(f"{digest}  {info.filename}")
    checksum_text = "\n".join(checksum_lines) + "\n"

    with tempfile.TemporaryDirectory(prefix="better-character-checksum-") as temp:
        checksum_file = Path(temp) / "SHA256SUMS"
        checksum_file.write_text(checksum_text, encoding="utf-8")
        with zipfile.ZipFile(checksum_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(checksum_file, "SHA256SUMS")

    return bundle_path, checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", required=True, type=Path)
    parser.add_argument("--native-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", required=True, choices=("compact", "complete"))
    args = parser.parse_args()

    bundle, checksum = build_release(
        artifact_dir=args.artifact_dir,
        native_root=args.native_root,
        output_dir=args.output_dir,
        version=args.version,
        channel=args.channel,
    )
    print(f"Created {bundle} ({bundle.stat().st_size:,} bytes)")
    print(f"Created {checksum} ({checksum.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
