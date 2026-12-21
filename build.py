#!/usr/bin/env python3
"""Build BetterCharacter's Blender add-on editions and Rust/GPUI Studio sidecar."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ADDON_DIR = ROOT / "better_character"
NATIVE_DIR = ROOT / "native"
CARGO_MANIFEST = NATIVE_DIR / "Cargo.toml"
DEFAULT_ARTIFACT_DIR = ROOT / "dist" / ".cache" / "artifacts"
DEFAULT_OUTPUT_DIR = ROOT / "dist"

# Reuse the package/release helpers without duplicating their validation logic.
if str(NATIVE_DIR) not in sys.path:
    sys.path.insert(0, str(NATIVE_DIR))

# These are the only Studio targets currently supported by the Blender launcher
# and versioned release packager. Each build runs on its native OS/architecture.
RUST_TARGETS = {
    "x86_64-pc-windows-msvc": ("windows-x86_64", "better-character.exe"),
    "x86_64-unknown-linux-gnu": ("linux-x86_64", "better-character"),
    "aarch64-apple-darwin": ("macos-aarch64", "better-character"),
}


def _resolve_path(value: Path) -> Path:
    return value if value.is_absolute() else (ROOT / value).resolve()


def _read_version() -> str:
    try:
        with CARGO_MANIFEST.open("rb") as handle:
            cargo_version = tomllib.load(handle)["package"]["version"]
        with (ADDON_DIR / "blender_manifest.toml").open("rb") as handle:
            blender_version = tomllib.load(handle)["version"]
        config = json.loads((ADDON_DIR / "native_release.json").read_text(encoding="utf-8"))
    except (OSError, KeyError, json.JSONDecodeError, tomllib.TOMLDecodeError) as error:
        raise RuntimeError(f"Could not read the BetterCharacter version metadata: {error}") from error

    version = config.get("version")
    if not isinstance(version, str) or not version:
        raise RuntimeError("native_release.json does not contain a valid version")
    if cargo_version != version or blender_version != version:
        raise RuntimeError(
            "Version mismatch: native/Cargo.toml, better_character/blender_manifest.toml "
            "and better_character/native_release.json must all match."
        )
    return version


def validate_python_files(directory: Path = ADDON_DIR) -> int:
    """Parse all add-on Python files and reject mixed indentation in a line prefix."""
    count = 0
    for path in sorted(directory.rglob("*.py")):
        relative = path.relative_to(directory)
        if "__pycache__" in relative.parts or path.is_symlink():
            continue
        source = path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(path))
        for line_number, line in enumerate(source.splitlines(), 1):
            indent = line[:len(line) - len(line.lstrip(" \t"))]
            if " " in indent and "\t" in indent:
                raise ValueError(
                    f"Mixed tab/space indentation found in {relative.as_posix()}:{line_number}: {line!r}"
                )
        count += 1
    return count


def _rust_host_triple() -> str:
    rustc = shutil.which("rustc")
    if not rustc:
        raise RuntimeError("Rust is required. Install the stable Rust toolchain from https://rustup.rs.")
    result = subprocess.run(
        [rustc, "-vV"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Could not query rustc: {result.stderr.strip() or result.returncode}")
    match = re.search(r"(?m)^host:\s*(\S+)\s*$", result.stdout)
    if not match:
        raise RuntimeError("rustc -vV did not report its host target triple")
    return match.group(1)


def _expected_host_triple() -> str:
    system = platform.system()
    machine = platform.machine().lower()
    if machine in {"amd64", "x86_64"}:
        architecture = "x86_64"
    elif machine in {"arm64", "aarch64"}:
        architecture = "aarch64"
    else:
        architecture = machine

    expected = {
        ("Windows", "x86_64"): "x86_64-pc-windows-msvc",
        ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
        ("Darwin", "aarch64"): "aarch64-apple-darwin",
    }.get((system, architecture))
    if expected is None:
        raise RuntimeError(
            f"Studio builds are not configured for this host: {system} {platform.machine()}."
        )
    return expected


def resolve_target_triple(requested: str | None) -> tuple[str, str, str]:
    """Resolve a supported bundle target and ensure this process runs on its native host."""
    target = requested or os.environ.get("CARGO_BUILD_TARGET", "").strip() or _rust_host_triple()
    if target not in RUST_TARGETS:
        supported = ", ".join(sorted(RUST_TARGETS))
        raise ValueError(f"Unsupported Studio target '{target}'. Supported targets: {supported}")
    host_target = _expected_host_triple()
    rust_host = _rust_host_triple()
    if target != host_target or target != rust_host:
        raise ValueError(
            f"Cannot build {target} on this host (host target is {rust_host}). "
            "Build each Studio sidecar on its native OS/architecture runner."
        )
    bundle_target, executable = RUST_TARGETS[target]
    return target, bundle_target, executable


def _cargo_target_dir() -> Path:
    configured = os.environ.get("CARGO_TARGET_DIR", "").strip()
    return _resolve_path(Path(configured)) if configured else ROOT / "dist" / ".cache" / "cargo"


def build_sidecar(
    artifact_dir: Path,
    *,
    target: str | None = None,
    profile: str = "release",
    force: bool = False,
) -> Path:
    """Compile the GPUI executable and stage it in the release packager's artifact layout."""
    if profile not in {"debug", "release"}:
        raise ValueError("Rust profile must be 'debug' or 'release'")
    if not CARGO_MANIFEST.is_file():
        raise FileNotFoundError(f"Rust manifest was not found: {CARGO_MANIFEST}")
    cargo = shutil.which("cargo")
    if not cargo:
        raise RuntimeError("Cargo was not found. Install the stable Rust toolchain from https://rustup.rs.")

    target_triple, bundle_target, executable = resolve_target_triple(target)
    artifact_root = _resolve_path(artifact_dir) / f"native-{bundle_target}"
    artifact_root.mkdir(parents=True, exist_ok=True)
    # Never leave a previous build looking current if this compile/staging attempt fails.
    (artifact_root / executable).unlink(missing_ok=True)
    (artifact_root / "build-info.json").unlink(missing_ok=True)

    target_dir = _cargo_target_dir()
    build_env = os.environ.copy()
    build_env["CARGO_TARGET_DIR"] = str(target_dir)
    build_env["CARGO_BUILD_TARGET"] = target_triple

    if bundle_target == "windows-x86_64":
        # Avoid a machine-wide MSVC runtime dependency in the distributed sidecar.
        rustflags = build_env.get("RUSTFLAGS", "").strip()
        static_crt = "-C target-feature=+crt-static"
        if static_crt not in rustflags:
            build_env["RUSTFLAGS"] = f"{rustflags} {static_crt}".strip()

    binary = target_dir / target_triple / profile / executable
    if force:
        binary.unlink(missing_ok=True)

    command = [
        cargo,
        "build",
        "--manifest-path",
        str(CARGO_MANIFEST),
        "--workspace",
        "--bin",
        "better-character",
        "--bin",
        "core",
        "--target",
        target_triple,
    ]
    if (NATIVE_DIR / "Cargo.lock").is_file():
        command.append("--locked")
    if profile == "release":
        command.append("--release")

    print(f"Building BetterCharacter Studio: {target_triple} ({profile})")
    print("Command: " + " ".join(command))
    result = subprocess.run(command, cwd=ROOT, env=build_env, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Cargo build failed with exit code {result.returncode}")
    if not binary.is_file() or binary.stat().st_size <= 0:
        raise FileNotFoundError(f"Cargo completed without producing the Studio binary: {binary}")

    artifact_root.mkdir(parents=True, exist_ok=True)
    staged_binary = artifact_root / executable
    shutil.copy2(binary, staged_binary)
    core_exec = "core.exe" if bundle_target == "windows-x86_64" else "core"
    core_binary = target_dir / target_triple / profile / core_exec
    if core_binary.is_file():
        shutil.copy2(core_binary, artifact_root / core_exec)

    if bundle_target == "linux-x86_64":
        runtime_dir = artifact_root / "runtime" / bundle_target
        stage_script = NATIVE_DIR / "tools" / "stage_linux_runtime.py"
        stage_command = [
            sys.executable,
            str(stage_script),
            "--binary",
            str(staged_binary),
            "--runtime-dir",
            str(runtime_dir),
        ]
        print("Staging the Linux X11/xkb runtime sidecars...")
        stage_result = subprocess.run(stage_command, cwd=ROOT, env=build_env, check=False)
        if stage_result.returncode != 0:
            raise RuntimeError(
                "Linux runtime staging failed. Install the native build dependencies and patchelf, "
                "then retry."
            )

    build_info = {
        "schema_version": 1,
        "product": "BetterCharacter Studio",
        "target": bundle_target,
        "rust_target": target_triple,
        "profile": profile,
        "version": _read_version(),
        "source_commit": os.environ.get("GITHUB_SHA") or None,
        "binary": executable,
        "binary_sha256": hashlib.sha256(staged_binary.read_bytes()).hexdigest(),
    }
    (artifact_root / "build-info.json").write_text(
        json.dumps(build_info, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(f"Staged Studio artifact: {artifact_root}")
    return artifact_root


def _source_addon_files(addon_root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(addon_root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(addon_root).as_posix()
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        if relative == "payload_manifest.json" or relative.startswith("native/"):
            continue
        files[relative] = path.read_bytes()
    return files


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package_development_host(
    artifact_dir: Path,
    output_dir: Path,
    target: str,
    profile: str,
) -> Path:
    """Create a host-only development ZIP with the locally compiled Studio sidecar."""
    if target not in RUST_TARGETS:
        raise ValueError(f"Unsupported Studio target: {target}")
    bundle_target, executable = RUST_TARGETS[target]
    version = _read_version()
    packaged_files = _source_addon_files(ADDON_DIR)

    artifact_root = _resolve_path(artifact_dir) / f"native-{bundle_target}"
    binary = artifact_root / executable
    if not binary.is_file() or binary.stat().st_size <= 0:
        raise FileNotFoundError(f"Build the Studio sidecar first; missing: {binary}")

    binary_member = f"native/bin/{bundle_target}/{executable}"
    packaged_files[binary_member] = binary.read_bytes()

    studio_members = {
        f"bin/{bundle_target}/{executable}": _sha256(packaged_files[binary_member]),
    }
    core_exec = "core.exe" if bundle_target == "windows-x86_64" else "core"
    core_binary = artifact_root / core_exec
    if core_binary.is_file() and core_binary.stat().st_size > 0:
        core_member = f"native/bin/{bundle_target}/{core_exec}"
        packaged_files[core_member] = core_binary.read_bytes()
        studio_members[f"bin/{bundle_target}/{core_exec}"] = _sha256(packaged_files[core_member])

    runtime_root = artifact_root / "runtime" / bundle_target
    runtime_members = {}
    if runtime_root.is_dir():
        for path in sorted(runtime_root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(runtime_root).as_posix()
            member = f"native/runtime/{bundle_target}/{relative}"
            data = path.read_bytes()
            packaged_files[member] = data
            runtime_members[f"runtime/{bundle_target}/{relative}"] = _sha256(data)

    files_manifest = {
        name: _sha256(data)
        for name, data in sorted(packaged_files.items())
    }
    payload_manifest = {
        "schema_version": 1,
        "version": version,
        "edition": "development",
        "layout": "host",
        "channel": "development",
        "profile": profile,
        "tested": False,
        "targets": [bundle_target],
        "files": files_manifest,
        "components": {
            "studio": {
                bundle_target: {
                    "members": {
                        **studio_members,
                        **runtime_members,
                    }
                }
            },
            "stage_window": {
                "members": {
                    "void_window.py": _sha256(packaged_files["void_window.py"])
                }
            },
        },
    }
    packaged_files["payload_manifest.json"] = (
        json.dumps(payload_manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    destination_dir = _resolve_path(output_dir) / "dev"
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / (
        f"better_character-{version}-dev.zip"
    )
    temporary = destination.with_name(destination.name + ".part")
    try:
        with zipfile.ZipFile(
            temporary,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            for name, data in sorted(packaged_files.items()):
                archive.writestr(f"better_character/{name}", data)
        with zipfile.ZipFile(temporary, "r") as archive:
            corrupt = archive.testzip()
            if corrupt:
                raise RuntimeError(f"Development ZIP failed CRC validation at {corrupt}")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

    print(
        f"Created host development add-on: {destination} "
        f"({destination.stat().st_size:,} bytes)"
    )
    print(
        f"Bundled Studio target: {bundle_target} ({profile}); "
        "this local development ZIP is host-specific and is not a GitHub Release."
    )
    return destination


def _package_prebuilt_editions(
    artifact_dir: Path,
    output_dir: Path,
    *,
    editions: tuple[str, ...],
) -> dict[str, list[Path]]:
    from tools.package_release import build_release
    from tools.verify_release_bundles import verify_release_root

    version = _read_version()
    resolved_artifacts = _resolve_path(artifact_dir)
    resolved_output = _resolve_path(output_dir)
    outputs = build_release(
        artifact_dir=resolved_artifacts,
        repo_root=ROOT,
        output_dir=resolved_output,
        version=version,
        editions=editions,
        source_commit=os.environ.get("GITHUB_SHA", ""),
    )
    verify_release_root(
        resolved_output,
        ROOT,
        version,
        editions=editions,
    )
    for edition, paths in outputs.items():
        print(f"{edition.title()} release package assets:")
        for path in paths:
            print(f"  {path} ({path.stat().st_size:,} bytes)")
    return outputs



def _build_better_texturing(output_dir: Path | None = None, *, validate_only: bool = False) -> Path | None:
    """Validate or package the sibling BetterTexture-ing extension alongside BetterCharacter."""
    bt_script = ROOT / "BetterTexture-ing" / "build.py"
    if not bt_script.is_file():
        return None
    if validate_only:
        result = subprocess.run([sys.executable, str(bt_script), "validate"], cwd=ROOT, check=False)
        if result.returncode != 0:
            raise RuntimeError(f"BetterTexture-ing validation failed with exit code {result.returncode}")
        return None
    dest = _resolve_path(output_dir or DEFAULT_OUTPUT_DIR) / "texturing"
    result = subprocess.run(
        [sys.executable, str(bt_script), "package", "--output-dir", str(dest)],
        cwd=ROOT,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"BetterTexture-ing build failed with exit code {result.returncode}")
    return dest


def _build_dev(args: argparse.Namespace) -> int:
    version = _read_version()
    count = validate_python_files()
    print(f"Validated {count} add-on Python files (version {version}).")
    target_triple, bundle_target, _ = resolve_target_triple(args.target)
    profile = args.profile or "debug"
    build_sidecar(
        args.artifact_dir,
        target=target_triple,
        profile=profile,
        force=args.force_rust_build,
    )
    package_development_host(
        args.artifact_dir,
        args.output_dir,
        target_triple,
        profile,
    )
    _build_better_texturing(args.output_dir)
    return 0


def _build_sidecar(args: argparse.Namespace) -> int:
    _read_version()
    target_triple, _, _ = resolve_target_triple(args.target)
    profile = args.profile or "release"
    build_sidecar(
        args.artifact_dir,
        target=target_triple,
        profile=profile,
        force=args.force_rust_build,
    )
    return 0


def _build_addon(args: argparse.Namespace) -> int:
    if args.edition is None:
        raise ValueError("Use --edition compact or --edition complete with the addon command")
    _read_version()
    _package_prebuilt_editions(
        args.artifact_dir,
        args.output_dir,
        editions=(args.edition,),
    )
    _build_better_texturing(args.output_dir)
    return 0


def _build_release(args: argparse.Namespace) -> int:
    _read_version()
    resolved_artifacts = _resolve_path(args.artifact_dir)
    expected_targets = ("windows-x86_64", "linux-x86_64", "macos-aarch64")
    missing_targets = [
        target
        for target in expected_targets
        if not (resolved_artifacts / f"native-{target}" / "build-info.json").is_file()
    ]
    if missing_targets and not os.environ.get("GITHUB_ACTIONS"):
        print(
            f"Note: 3-OS Complete release requires prebuilt artifacts for {missing_targets} "
            "(built across Windows/Linux/macOS runners in GitHub Actions)."
        )
        print("Building optimized release host add-on + BetterTexture-ing locally instead...")
        args.profile = "release"
        return _build_dev(args)
    _package_prebuilt_editions(
        args.artifact_dir,
        args.output_dir,
        editions=("compact", "complete"),
    )
    _build_better_texturing(args.output_dir)
    return 0


def _build_nightly(args: argparse.Namespace) -> int:
    from tools.package_release import build_nightly
    from tools.verify_release_bundles import verify_nightly_bundle

    version = _read_version()
    output_dir = _resolve_path(args.output_dir) / "nightly"
    addon_path, checksum_path = build_nightly(
        _resolve_path(args.artifact_dir),
        ROOT,
        output_dir,
        version,
        source_commit=os.environ.get("GITHUB_SHA", ""),
    )
    verify_nightly_bundle(
        addon_path,
        ROOT,
        version,
        source_commit=os.environ.get("GITHUB_SHA", ""),
    )
    print(f"Nightly package: {addon_path}")
    print(f"Nightly checksum: {checksum_path}")
    print("Nightly is a fresh, unoptimized debug build in the Complete layout; no tests or stable release publishing are performed.")
    _build_better_texturing(args.output_dir)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build BetterCharacter Blender add-ons and the Rust/GPUI Studio sidecar."
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="dev",
        choices=("dev", "sidecar", "addon", "nightly", "release", "validate"),
        help=(
            "dev (default): compile the current host sidecar and package a host-only development ZIP; "
            "sidecar: compile/stage Rust only; addon: package one versioned edition from prebuilt artifacts; "
            "nightly: package the latest unoptimized three-platform debug build in Complete layout; "
            "release: package stable Compact and multi-platform Complete; "
            "validate: check add-on Python and version metadata."
        ),
    )
    parser.add_argument(
        "--target",
        help="Rust target triple (native host only): x86_64-pc-windows-msvc, x86_64-unknown-linux-gnu, or aarch64-apple-darwin.",
    )
    parser.add_argument(
        "--profile",
        choices=("debug", "release"),
        help="Cargo profile for dev/sidecar (dev defaults to debug; sidecar defaults to release).",
    )
    parser.add_argument(
        "--edition",
        choices=("compact", "complete"),
        help="Edition to package with the addon command.",
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=DEFAULT_ARTIFACT_DIR,
        help=f"Directory containing/storing native-<platform> sidecar artifacts (default: {DEFAULT_ARTIFACT_DIR}).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output directory for add-on packages (default: {DEFAULT_OUTPUT_DIR}).",
    )
    parser.add_argument(
        "--force-rust-build",
        action="store_true",
        help="Remove the selected Studio executable before invoking Cargo so it is rebuilt.",
    )
    args = parser.parse_args()

    try:
        if args.mode == "validate":
            version = _read_version()
            count = validate_python_files()
            print(f"OK: validated {count} add-on Python files (version {version}).")
            _build_better_texturing(validate_only=True)
            return 0

        if args.mode == "dev":
            if args.edition is not None:
                raise ValueError("--edition is only used with the addon command")
            return _build_dev(args)
        if args.mode == "sidecar":
            if args.edition is not None:
                raise ValueError("--edition is only used with the addon command")
            return _build_sidecar(args)
        if args.mode == "addon":
            if args.target or args.profile or args.force_rust_build:
                raise ValueError("addon packaging uses prebuilt artifacts; target/profile/force apply to dev or sidecar")
            return _build_addon(args)
        if args.mode == "nightly":
            if args.target or args.profile or args.force_rust_build or args.edition:
                raise ValueError("nightly packages an existing three-platform debug artifact set in the Complete layout")
            return _build_nightly(args)
        if args.mode == "release":
            if args.target or args.profile or args.force_rust_build or args.edition:
                raise ValueError("release packages the prebuilt target matrix and both editions")
            return _build_release(args)

    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
