#!/usr/bin/env python3
"""Build the Compact and Complete Blender add-on editions and their on-demand components."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

TARGETS = {
    "windows-x86_64": "better-character.exe",
    "linux-x86_64": "better-character",
    "macos-aarch64": "better-character",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    import io
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            archive.writestr(name, entries[name])
    return buffer.getvalue()


def _write_zip(path: Path, entries: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_zip_bytes(entries))


def _source_files(addon_root: Path, *, compact: bool) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(addon_root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(addon_root).as_posix()
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        if relative == "payload_manifest.json" or relative.startswith("native/"):
            continue
        if compact and relative == "void_window.py":
            continue
        files[relative] = path.read_bytes()
    required = {
        "__init__.py",
        "blender_manifest.toml",
        "native_launcher.py",
        "native_release.json",
        "pattern_engine.py",
        "rig_builder.py",
        "ui_panel.py",
    }
    missing = required - set(files)
    if missing:
        raise FileNotFoundError(f"Add-on source is missing required files: {sorted(missing)}")
    return files


def _runtime_files(artifact_root: Path, target: str) -> list[Path]:
    root = artifact_root / "runtime" / target
    if not root.exists():
        return []
    return sorted(
        path for path in root.rglob("*")
        if path.is_file() and not path.name.startswith(".")
    )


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


def _write_sha256sums(folder: Path, assets: list[Path]) -> Path:
    lines = [f"{sha256_file(asset)}  {asset.name}" for asset in sorted(assets)]
    path = folder / "SHA256SUMS"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def build_release(
    artifact_dir: Path,
    repo_root: Path,
    output_dir: Path,
    version: str,
) -> dict[str, list[Path]]:
    native_root = repo_root / "native"
    addon_root = repo_root / "better_character"
    if _read_cargo_version(native_root) != version:
        raise ValueError("Release version must match native/Cargo.toml package version")

    config = json.loads((addon_root / "native_release.json").read_text(encoding="utf-8"))
    if config.get("schema_version") != 2 or config.get("version") != version:
        raise ValueError("Release version/configuration mismatch")
    for edition in ("compact", "complete"):
        expected_tag = f"v{version}-{edition}"
        if config["editions"][edition]["tag"] != expected_tag:
            raise ValueError(f"native_release.json must pin {expected_tag}")

    compact_dir = output_dir / "compact"
    complete_dir = output_dir / "complete"
    compact_dir.mkdir(parents=True, exist_ok=True)
    complete_dir.mkdir(parents=True, exist_ok=True)

    studio_components: dict[str, dict[str, object]] = {}
    studio_archives: list[Path] = []
    for target, executable_name in TARGETS.items():
        artifact_root = artifact_dir / f"native-{target}"
        binary = artifact_root / executable_name
        if not binary.is_file():
            raise FileNotFoundError(f"Missing Studio binary build artifact: {binary}")

        members: dict[str, bytes] = {
            f"bin/{target}/{executable_name}": binary.read_bytes()
        }
        for runtime_file in _runtime_files(artifact_root, target):
            members[runtime_file.relative_to(artifact_root).as_posix()] = runtime_file.read_bytes()

        asset_name = config["components"]["studio_asset_pattern"].format(target=target)
        asset_path = complete_dir / asset_name
        _write_zip(asset_path, members)
        studio_archives.append(asset_path)
        studio_components[target] = {
            "asset": asset_name,
            "sha256": sha256_file(asset_path),
            "members": {name: sha256_bytes(data) for name, data in sorted(members.items())},
        }

    window_source = addon_root / "void_window.py"
    if not window_source.is_file():
        raise FileNotFoundError(f"Missing floating Blender Stage window module: {window_source}")
    window_asset_name = config["components"]["stage_window_asset"]
    window_asset = complete_dir / window_asset_name
    window_members = {"void_window.py": window_source.read_bytes()}
    _write_zip(window_asset, window_members)
    window_component = {
        "asset": window_asset_name,
        "sha256": sha256_file(window_asset),
        "members": {name: sha256_bytes(data) for name, data in window_members.items()},
    }

    edition_outputs: dict[str, list[Path]] = {}
    for edition, folder in (("compact", compact_dir), ("complete", complete_dir)):
        source_files = _source_files(addon_root, compact=(edition == "compact"))
        if edition == "complete":
            for target, executable_name in TARGETS.items():
                artifact_root = artifact_dir / f"native-{target}"
                source_files[f"native/bin/{target}/{executable_name}"] = (
                    artifact_root / executable_name
                ).read_bytes()
                for runtime_file in _runtime_files(artifact_root, target):
                    relative = runtime_file.relative_to(artifact_root / "runtime").as_posix()
                    source_files[f"native/runtime/{relative}"] = runtime_file.read_bytes()

        file_hashes = {name: sha256_bytes(data) for name, data in sorted(source_files.items())}
        payload_manifest = {
            "schema_version": 1,
            "version": version,
            "edition": edition,
            "files": file_hashes,
            "components": {
                "studio": studio_components,
                "stage_window": window_component,
            },
        }
        source_files["payload_manifest.json"] = (
            json.dumps(payload_manifest, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")

        addon_asset = config["editions"][edition]["addon_asset"]
        addon_path = folder / addon_asset
        _write_zip(
            addon_path,
            {f"better_character/{name}": data for name, data in source_files.items()},
        )

        release_assets = [addon_path]
        if edition == "complete":
            release_assets.extend(studio_archives)
            release_assets.append(window_asset)
        checksum_path = _write_sha256sums(folder, release_assets)
        edition_outputs[edition] = [*release_assets, checksum_path]

    return edition_outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()

    outputs = build_release(args.artifact_dir, args.repo_root, args.output_dir, args.version)
    for edition, paths in outputs.items():
        print(f"{edition.title()} edition:")
        for path in paths:
            print(f"  {path} ({path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
