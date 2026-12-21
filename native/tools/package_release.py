#!/usr/bin/env python3
"""Build real Compact and Complete BetterCharacter Blender extension packages."""

from __future__ import annotations

import argparse
import hashlib
import json
import tomllib
import zipfile
from pathlib import Path

TARGETS = {
    "windows-x86_64": "better-character.exe",
    "linux-x86_64": "better-character",
    "macos-aarch64": "better-character",
}

CORE_TARGETS = {
    "windows-x86_64": "core.exe",
    "linux-x86_64": "core",
    "macos-aarch64": "core",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _zip_entries(path: Path, entries: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            archive.writestr(name, entries[name])


def _read_cargo_version(native_root: Path) -> str:
    with (native_root / "Cargo.toml").open("rb") as handle:
        return tomllib.load(handle)["package"]["version"]


def _read_blender_version(addon_root: Path) -> str:
    with (addon_root / "blender_manifest.toml").open("rb") as handle:
        return tomllib.load(handle)["version"]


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


def _write_checksums(folder: Path, assets: list[Path]) -> Path:
    lines = [f"{sha256_file(asset)}  {asset.name}" for asset in sorted(assets)]
    checksum_file = folder / "SHA256SUMS"
    checksum_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return checksum_file


def _verify_build_artifact(
    artifact_root: Path,
    target: str,
    expected_profile: str,
    *,
    version: str = "",
    source_commit: str = "",
) -> None:
    metadata_path = artifact_root / "build-info.json"
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Missing sidecar build metadata: {metadata_path}")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if (
        metadata.get("schema_version") != 1
        or metadata.get("target") != target
        or metadata.get("profile") != expected_profile
        or (version and metadata.get("version") != version)
        or (source_commit and metadata.get("source_commit") != source_commit)
    ):
        raise ValueError(
            f"Studio artifact {target} must be a {expected_profile} build for "
            f"source version {version or '(any)'} and commit {source_commit or '(any)'}; "
            f"found target={metadata.get('target')!r}, profile={metadata.get('profile')!r}, "
            f"version={metadata.get('version')!r}, source_commit={metadata.get('source_commit')!r}"
        )
    binary_name = TARGETS[target]
    binary = artifact_root / binary_name
    expected_hash = metadata.get("binary_sha256")
    if metadata.get("binary") != binary_name:
        raise ValueError(f"Studio {target} build metadata names the wrong binary")
    if not binary.is_file() or not isinstance(expected_hash, str):
        raise FileNotFoundError(f"Studio artifact binary or digest is missing: {binary}")
    if sha256_file(binary) != expected_hash:
        raise ValueError(f"Studio {target} binary does not match its build-info.json digest")


def build_release(
    artifact_dir: Path,
    repo_root: Path,
    output_dir: Path,
    version: str,
    *,
    editions: tuple[str, ...] = ("compact", "complete"),
    source_commit: str = "",
) -> dict[str, list[Path]]:
    repo_root = repo_root.resolve()
    native_root = repo_root / "native"
    addon_root = repo_root / "better_character"

    allowed_editions = {"compact", "complete"}
    if not editions or len(set(editions)) != len(editions) or not set(editions) <= allowed_editions:
        raise ValueError("Select one or more unique editions: compact and/or complete")
    if _read_cargo_version(native_root) != version:
        raise ValueError("Release version must match native/Cargo.toml package version")
    if _read_blender_version(addon_root) != version:
        raise ValueError("Release version must match better_character/blender_manifest.toml")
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

    # Keep separately downloadable payload assets in Complete's GitHub Release.
    # Compact references these exact files from its embedded component manifest.
    studio_components: dict[str, dict[str, object]] = {}
    studio_assets: list[Path] = []
    for target, executable_name in TARGETS.items():
        artifact_root = artifact_dir / f"native-{target}"
        _verify_build_artifact(
            artifact_root,
            target,
            "release",
            version=version,
            source_commit=source_commit,
        )
        binary = artifact_root / executable_name
        if not binary.is_file():
            raise FileNotFoundError(f"Missing Studio binary build artifact: {binary}")

        component_entries: dict[str, bytes] = {
            f"bin/{target}/{executable_name}": binary.read_bytes()
        }
        core_name = CORE_TARGETS[target]
        core_binary = artifact_root / core_name
        if core_binary.is_file() and core_binary.stat().st_size > 0:
            component_entries[f"bin/{target}/{core_name}"] = core_binary.read_bytes()
        for runtime_file in _runtime_files(artifact_root, target):
            relative = runtime_file.relative_to(artifact_root).as_posix()
            component_entries[relative] = runtime_file.read_bytes()

        asset_name = config["components"]["studio_asset_pattern"].format(target=target)
        asset_path = complete_dir / asset_name
        _zip_entries(asset_path, component_entries)
        studio_assets.append(asset_path)

        studio_components[target] = {
            "asset": asset_name,
            "sha256": sha256_file(asset_path),
            "members": {
                name: sha256_bytes(data)
                for name, data in sorted(component_entries.items())
            },
        }

    stage_window_source = addon_root / "void_window.py"
    if not stage_window_source.is_file():
        raise FileNotFoundError(f"Missing floating Blender Stage module: {stage_window_source}")
    stage_window_name = config["components"]["stage_window_asset"]
    stage_window_path = complete_dir / stage_window_name
    stage_window_entries = {"void_window.py": stage_window_source.read_bytes()}
    _zip_entries(stage_window_path, stage_window_entries)
    stage_window_component = {
        "asset": stage_window_name,
        "sha256": sha256_file(stage_window_path),
        "members": {
            name: sha256_bytes(data)
            for name, data in stage_window_entries.items()
        },
    }

    edition_outputs: dict[str, list[Path]] = {}
    for edition in editions:
        folder = compact_dir if edition == "compact" else complete_dir
        packaged_files = _source_files(addon_root, compact=(edition == "compact"))

        if edition == "complete":
            # Complete contains all three Studio binaries and all runtime sidecars
            # inside the actual installable Blender extension ZIP.
            for target, executable_name in TARGETS.items():
                artifact_root = artifact_dir / f"native-{target}"
                binary = artifact_root / executable_name
                packaged_files[f"native/bin/{target}/{executable_name}"] = binary.read_bytes()
                core_name = CORE_TARGETS[target]
                core_binary = artifact_root / core_name
                if core_binary.is_file() and core_binary.stat().st_size > 0:
                    packaged_files[f"native/bin/{target}/{core_name}"] = core_binary.read_bytes()
                for runtime_file in _runtime_files(artifact_root, target):
                    relative = runtime_file.relative_to(artifact_root / "runtime").as_posix()
                    packaged_files[f"native/runtime/{relative}"] = runtime_file.read_bytes()

        payload_manifest = {
            "schema_version": 1,
            "version": version,
            "edition": edition,
            "layout": edition,
            "channel": "release",
            "profile": "release",
            "tested": True,
            "targets": list(TARGETS),
            "files": {
                name: sha256_bytes(data)
                for name, data in sorted(packaged_files.items())
            },
            "components": {
                "studio": studio_components,
                "stage_window": stage_window_component,
            },
        }
        packaged_files["payload_manifest.json"] = (
            json.dumps(payload_manifest, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")

        addon_asset = config["editions"][edition]["addon_asset"].format(version=version)
        addon_path = folder / addon_asset
        _zip_entries(
            addon_path,
            {
                f"better_character/{name}": data
                for name, data in packaged_files.items()
            },
        )

        release_assets = [addon_path]
        if edition == "complete":
            release_assets.extend(studio_assets)
            release_assets.append(stage_window_path)
        checksum_path = _write_checksums(folder, release_assets)
        edition_outputs[edition] = [*release_assets, checksum_path]

        print(
            f"{edition}: {addon_asset} ({addon_path.stat().st_size:,} bytes); "
            f"{len(packaged_files) - 1} add-on files"
        )

    return edition_outputs


def build_nightly(
    artifact_dir: Path,
    repo_root: Path,
    output_dir: Path,
    version: str,
    *,
    source_commit: str = "",
) -> tuple[Path, Path]:
    """Package the latest debug sidecars as one untested, Complete-layout Nightly ZIP."""
    repo_root = repo_root.resolve()
    artifact_dir = artifact_dir.resolve()
    addon_root = repo_root / "better_character"
    native_root = repo_root / "native"

    if _read_cargo_version(native_root) != version:
        raise ValueError("Nightly version must match native/Cargo.toml")
    if _read_blender_version(addon_root) != version:
        raise ValueError("Nightly version must match better_character/blender_manifest.toml")
    config = json.loads((addon_root / "native_release.json").read_text(encoding="utf-8"))
    if config.get("schema_version") != 2 or config.get("version") != version:
        raise ValueError("Nightly version/configuration mismatch")
    if source_commit and (
        len(source_commit) != 40
        or any(character not in "0123456789abcdefABCDEF" for character in source_commit)
    ):
        raise ValueError("Nightly source_commit must be a full 40-character Git commit SHA")

    packaged_files = _source_files(addon_root, compact=False)
    studio_components: dict[str, dict[str, object]] = {}

    for target, executable_name in TARGETS.items():
        artifact_root = artifact_dir / f"native-{target}"
        _verify_build_artifact(
            artifact_root,
            target,
            "debug",
            version=version,
            source_commit=source_commit,
        )
        binary = artifact_root / executable_name
        binary_bytes = binary.read_bytes()
        binary_member = f"native/bin/{target}/{executable_name}"
        packaged_files[binary_member] = binary_bytes

        component_members = {
            f"bin/{target}/{executable_name}": sha256_bytes(binary_bytes)
        }
        core_name = CORE_TARGETS[target]
        core_binary = artifact_root / core_name
        if core_binary.is_file() and core_binary.stat().st_size > 0:
            core_bytes = core_binary.read_bytes()
            packaged_files[f"native/bin/{target}/{core_name}"] = core_bytes
            component_members[f"bin/{target}/{core_name}"] = sha256_bytes(core_bytes)
        for runtime_file in _runtime_files(artifact_root, target):
            relative = runtime_file.relative_to(artifact_root / "runtime").as_posix()
            packaged_member = f"native/runtime/{relative}"
            packaged_files[packaged_member] = runtime_file.read_bytes()
            component_members[f"runtime/{relative}"] = sha256_bytes(runtime_file.read_bytes())

        studio_components[target] = {"members": component_members}

    stage_window = addon_root / "void_window.py"
    if not stage_window.is_file():
        raise FileNotFoundError(f"Nightly Complete layout is missing {stage_window}")
    stage_window_bytes = stage_window.read_bytes()

    manifest = {
        "schema_version": 1,
        "version": version,
        "edition": "nightly",
        "layout": "complete",
        "channel": "nightly",
        "profile": "debug",
        "tested": False,
        "source_commit": source_commit or None,
        "targets": list(TARGETS),
        "files": {
            name: sha256_bytes(data)
            for name, data in sorted(packaged_files.items())
        },
        "components": {
            "studio": studio_components,
            "stage_window": {
                "members": {"void_window.py": sha256_bytes(stage_window_bytes)}
            },
        },
    }
    packaged_files["payload_manifest.json"] = (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    output_dir.mkdir(parents=True, exist_ok=True)
    addon_path = output_dir / "better_character-nightly.zip"
    temporary = addon_path.with_name(addon_path.name + ".part")
    checksum_path = output_dir / "SHA256SUMS"
    try:
        _zip_entries(
            temporary,
            {
                f"better_character/{name}": data
                for name, data in packaged_files.items()
            },
        )
        with zipfile.ZipFile(temporary, "r") as archive:
            corrupt_entry = archive.testzip()
            if corrupt_entry:
                raise RuntimeError(f"Nightly ZIP failed CRC validation at {corrupt_entry}")
        temporary.replace(addon_path)
        checksum_path.write_text(
            f"{sha256_file(addon_path)}  {addon_path.name}\n",
            encoding="utf-8",
        )
    finally:
        temporary.unlink(missing_ok=True)

    print(
        f"Nightly Complete-layout ZIP: {addon_path} "
        f"({addon_path.stat().st_size:,} bytes)"
    )
    print("Profile: debug (unoptimized); tests: not run; this is not a stable release.")
    return addon_path, checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()

    outputs = build_release(
        artifact_dir=args.artifact_dir,
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        version=args.version,
    )
    for edition, paths in outputs.items():
        print(f"{edition.title()} release assets:")
        for path in paths:
            print(f"  {path} ({path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
