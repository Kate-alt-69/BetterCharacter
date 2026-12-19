"""Install and launch BetterCharacter's Studio companion and optional Blender Stage window."""

import hashlib
import importlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath


_REPOSITORY = "Kate-alt-69/BetterCharacter"
_API_ROOT = "https://api.github.com/repos/" + _REPOSITORY
_USER_AGENT = "BetterCharacter-Blender-Extension/0.1.0"
_CHUNK_SIZE = 1024 * 1024
_ALLOWED_UIS = {"stage", "painting", "garments", "states", "post-edit"}
_WINDOW_MODULE_NAME = (__package__ or "better_character") + ".void_window"
_SUPPORTED_STUDIO_TARGETS = {
    "windows-x86_64": "better-character.exe",
    "linux-x86_64": "better-character",
    "macos-aarch64": "better-character",
}
_CORE_EXECUTABLE_NAMES = {
    "windows-x86_64": "core.exe",
    "linux-x86_64": "core",
    "macos-aarch64": "core",
}
_EDITION_CACHE = {}
_VERIFIED_MANIFEST_CACHE = set()


class NativeLaunchError(RuntimeError):
    """A release, verification, installation, or launch operation failed."""


def _read_config():
    path = Path(__file__).with_name("native_release.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NativeLaunchError(f"Could not read release configuration: {exc}") from exc
    if data.get("schema_version") != 2:
        raise NativeLaunchError("Unsupported release configuration version")
    if data.get("repository") != _REPOSITORY:
        raise NativeLaunchError("Release repository does not match the built-in repository")
    version = data.get("version")
    if not isinstance(version, str) or not version:
        raise NativeLaunchError("Release configuration has no version")
    for edition in ("compact", "complete"):
        entry = data.get("editions", {}).get(edition, {})
        if entry.get("tag") != f"v{version}-{edition}" or not entry.get("addon_asset"):
            raise NativeLaunchError(f"Invalid {edition.title()} edition release pin")
    return data


def _addon_root():
    return Path(__file__).resolve().parent


def _validate_embedded_studio_targets(manifest, expected_targets, label):
    """Reject packages that claim a layout without embedding every declared target."""
    targets = manifest.get("targets")
    components = manifest.get("components", {})
    studios = components.get("studio")
    files = manifest.get("files", {})
    if (
        not isinstance(targets, list)
        or len(targets) != len(expected_targets)
        or set(targets) != set(expected_targets)
        or not isinstance(studios, dict)
        or set(studios) != set(expected_targets)
    ):
        raise NativeLaunchError(
            f"{label} package does not declare exactly the required Studio platforms"
        )

    for target in expected_targets:
        component = studios[target]
        members = component.get("members") if isinstance(component, dict) else None
        executable = _SUPPORTED_STUDIO_TARGETS[target]
        binary_member = f"bin/{target}/{executable}"
        if not isinstance(members, dict) or binary_member not in members:
            raise NativeLaunchError(
                f"{label} package is missing the {target} Studio executable manifest entry"
            )
        for member, digest in members.items():
            packaged_name = f"native/{member}"
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or files.get(packaged_name) != digest
            ):
                raise NativeLaunchError(
                    f"{label} package is missing or has inconsistent hashes for {packaged_name}"
                )

    stage_members = components.get("stage_window", {}).get("members", {})
    if (
        not isinstance(stage_members, dict)
        or not isinstance(stage_members.get("void_window.py"), str)
        or files.get("void_window.py") != stage_members.get("void_window.py")
    ):
        raise NativeLaunchError(f"{label} package is missing its verified floating Stage module")


def _read_payload_manifest():
    path = _addon_root() / "payload_manifest.json"
    if not path.is_file():
        # A source checkout / local development build has all Python modules,
        # but the native Studio binaries are still downloaded on first use.
        return {
            "schema_version": 1,
            "version": _read_config()["version"],
            "edition": "development",
            "files": {},
            "components": {},
        }
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NativeLaunchError(f"Could not read add-on payload manifest: {exc}") from exc
    if (
        manifest.get("schema_version") != 1
        or manifest.get("version") != _read_config()["version"]
        or manifest.get("edition") not in {"development", "compact", "complete", "nightly"}
        or not isinstance(manifest.get("files"), dict)
        or not isinstance(manifest.get("components"), dict)
    ):
        raise NativeLaunchError("Add-on payload manifest is invalid or belongs to another version")

    edition = manifest["edition"]
    channel = manifest.get("channel", "release")
    layout = manifest.get("layout", edition)
    if edition == "nightly":
        if (
            channel != "nightly"
            or layout != "complete"
            or manifest.get("profile") != "debug"
            or manifest.get("tested") is not False
        ):
            raise NativeLaunchError("Nightly payload must be an untested debug build with the Complete layout")
        _validate_embedded_studio_targets(manifest, set(_SUPPORTED_STUDIO_TARGETS), "Nightly")
    elif edition == "complete":
        if (
            channel != "release"
            or layout != "complete"
            or manifest.get("profile") != "release"
            or manifest.get("tested") is not True
        ):
            raise NativeLaunchError("Stable Complete edition must be an optimized, tested release build")
        _validate_embedded_studio_targets(manifest, set(_SUPPORTED_STUDIO_TARGETS), "Complete")
    elif edition == "compact":
        if channel != "release" or layout != "compact":
            raise NativeLaunchError("Stable Compact edition has an invalid channel/layout combination")
    elif edition == "development":
        if (
            channel != "development"
            or layout != "host"
            or manifest.get("profile") not in {"debug", "release"}
            or manifest.get("tested") is not False
        ):
            raise NativeLaunchError("Local development package must be an untested host-only build")
        targets = manifest.get("targets")
        if not isinstance(targets, list) or len(targets) != 1 or targets[0] not in _SUPPORTED_STUDIO_TARGETS:
            raise NativeLaunchError("Local development package must contain exactly one supported host target")
        _validate_embedded_studio_targets(manifest, set(targets), "Development")
    return manifest


def current_edition():
    """Return the installed package channel/edition label shown in Blender (cached per manifest)."""
    root = _addon_root()
    manifest_path = root / "payload_manifest.json"
    try:
        mtime = manifest_path.stat().st_mtime_ns if manifest_path.is_file() else None
    except OSError:
        mtime = None
    cache_key = (str(root), mtime)
    cached = _EDITION_CACHE.get(cache_key)
    if cached is not None:
        return cached
    manifest = _read_payload_manifest()
    if manifest.get("channel") == "development" or manifest["edition"] == "development":
        label = "Development"
    else:
        label = manifest["edition"].title()
    _EDITION_CACHE.clear()
    _EDITION_CACHE[cache_key] = label
    return label


def _verify_packaged_files(manifest):
    root = _addon_root().resolve()
    for relative, expected in manifest.get("files", {}).items():
        member = _safe_member_path(relative)
        path = root.joinpath(*member.parts)
        if not path.is_file() or _sha256_file(path) != expected:
            raise NativeLaunchError(f"Installed add-on payload failed SHA-256 validation: {relative}")


def _target_name():
    machine = platform.machine().lower()
    if machine in {"amd64", "x86_64"}:
        arch = "x86_64"
    elif machine in {"arm64", "aarch64"}:
        arch = "aarch64"
    else:
        raise NativeLaunchError(f"Unsupported CPU architecture: {machine}")

    if sys.platform == "win32":
        if arch != "x86_64":
            raise NativeLaunchError("The Studio companion currently supports Windows x86_64 only")
        return "windows-x86_64"
    if sys.platform.startswith("linux"):
        if arch != "x86_64":
            raise NativeLaunchError("The Studio companion currently supports Linux x86_64 only")
        return "linux-x86_64"
    if sys.platform == "darwin":
        if arch != "aarch64":
            raise NativeLaunchError("The Studio companion currently supports macOS Apple Silicon only")
        return "macos-aarch64"
    raise NativeLaunchError(f"Unsupported operating system: {sys.platform}")


def _executable_name():
    return "better-character.exe" if sys.platform == "win32" else "better-character"


def _install_root():
    try:
        import bpy
        base = bpy.utils.user_resource(
            "CONFIG",
            path=os.path.join("better_character", "native"),
            create=True,
        )
    except Exception as exc:
        raise NativeLaunchError(f"Could not locate Blender's user configuration directory: {exc}") from exc
    if not base:
        raise NativeLaunchError("Blender did not provide a writable user configuration directory")
    root = Path(base).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _request(url, accept="application/vnd.github+json"):
    try:
        import bpy
        if not getattr(bpy.app, "online_access", True):
            raise NativeLaunchError(
                "Blender Online Access is disabled. Enable it in Preferences to download this component."
            )
    except ImportError:
        pass

    allowed_release_prefix = f"https://github.com/{_REPOSITORY}/releases/download/"
    if not (url.startswith(_API_ROOT + "/") or url.startswith(allowed_release_prefix)):
        raise NativeLaunchError("Refusing to contact an unexpected download host")
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": _USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        return urllib.request.urlopen(request, timeout=45)
    except Exception as exc:
        raise NativeLaunchError(f"Network request failed: {exc}") from exc


def _release_for_tag(tag):
    url = f"{_API_ROOT}/releases/tags/{tag}"
    with _request(url) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("tag_name") != tag:
        raise NativeLaunchError(f"GitHub returned a different release tag for {tag}")
    assets = {asset.get("name"): asset for asset in data.get("assets", [])}
    return data, assets


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _download_asset(asset, destination, expected_sha256):
    url = asset.get("browser_download_url", "")
    allowed_prefix = f"https://github.com/{_REPOSITORY}/releases/download/"
    if not url.startswith(allowed_prefix):
        raise NativeLaunchError("Release asset has an unexpected download URL")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    digest = hashlib.sha256()
    try:
        with _request(url, accept="application/octet-stream") as response, open(temporary, "wb") as output:
            while True:
                chunk = response.read(_CHUNK_SIZE)
                if not chunk:
                    break
                output.write(chunk)
                digest.update(chunk)
        actual = digest.hexdigest()
        advertised = asset.get("digest")
        if isinstance(advertised, str) and advertised.startswith("sha256:"):
            if actual != advertised.split(":", 1)[1].lower():
                raise NativeLaunchError(f"GitHub asset digest mismatch for {asset.get('name')}")
        if expected_sha256 and actual != expected_sha256:
            raise NativeLaunchError(f"Release component hash mismatch for {asset.get('name')}")
        os.replace(temporary, destination)
        return actual
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _safe_member_path(name):
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise NativeLaunchError("Release archive contains an invalid path")
    member = PurePosixPath(name)
    parts = name.split("/")
    if (
        member.is_absolute()
        or member.as_posix() != name
        or any(part in {"", ".", ".."} for part in parts)
        or any(":" in part for part in parts)
    ):
        raise NativeLaunchError(f"Release archive contains an unsafe or non-canonical path: {name}")
    return member


def _verify_archive(bundle_path, component):
    expected = component.get("members") or {}
    if not isinstance(expected, dict):
        raise NativeLaunchError("Component manifest has an invalid file list")
    try:
        with zipfile.ZipFile(bundle_path, "r") as archive:
            infos = {}
            for info in archive.infolist():
                if info.is_dir():
                    continue
                _safe_member_path(info.filename)
                if info.filename in infos:
                    raise NativeLaunchError(f"Component archive contains a duplicate file: {info.filename}")
                infos[info.filename] = info
            if expected and set(infos) != set(expected):
                missing = sorted(set(infos) - set(expected))
                extra = sorted(set(expected) - set(infos))
                raise NativeLaunchError(
                    f"Component file list does not match its manifest (missing hashes: {missing}; absent files: {extra})"
                )
            for name, info in infos.items():
                if expected and hashlib.sha256(archive.read(info)).hexdigest() != expected[name]:
                    raise NativeLaunchError(f"Component file failed SHA-256 validation: {name}")
            if not infos:
                raise NativeLaunchError("Component archive is empty")
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        if isinstance(exc, NativeLaunchError):
            raise
        raise NativeLaunchError(f"Invalid component archive: {exc}") from exc


def _download_component(component, tag, work_dir):
    asset_name = component.get("asset")
    expected_sha = component.get("sha256")
    if not isinstance(asset_name, str) or not isinstance(expected_sha, str):
        raise NativeLaunchError("Component manifest has an invalid asset reference")
    release, assets = _release_for_tag(tag)
    if release.get("tag_name") != tag or asset_name not in assets:
        raise NativeLaunchError(f"Release {tag} is missing component asset {asset_name}")
    bundle_path = Path(work_dir) / asset_name
    _download_asset(assets[asset_name], bundle_path, expected_sha)
    _verify_archive(bundle_path, component)
    return bundle_path


def _extract_archive(bundle_path, component, destination_root):
    destination_root = Path(destination_root).resolve()
    expected = component.get("members") or {}
    extracted = []
    try:
        with zipfile.ZipFile(bundle_path, "r") as archive:
            infos = {
                info.filename: info
                for info in archive.infolist()
                if not info.is_dir()
            }
            names = sorted(expected) if expected else sorted(infos)
            for name in names:
                if name not in infos:
                    raise NativeLaunchError(f"Component archive is missing {name}")
                member = _safe_member_path(name)
                destination = destination_root.joinpath(*member.parts)
                resolved = destination.resolve()
                if destination_root != resolved and destination_root not in resolved.parents:
                    raise NativeLaunchError(f"Component path escaped install directory: {name}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(infos[name], "r") as source, open(destination, "wb") as output:
                    shutil.copyfileobj(source, output, _CHUNK_SIZE)
                extracted.append(destination)
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError) as exc:
        if isinstance(exc, NativeLaunchError):
            raise
        raise NativeLaunchError(f"Could not install component: {exc}") from exc
    return extracted


def _valid_existing_studio(install_dir, version, target, component):
    marker = install_dir / "installed.json"
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (
        data.get("version") != version
        or data.get("target") != target
        or data.get("component_sha256") != component.get("sha256")
    ):
        return None
    for name, digest in component.get("members", {}).items():
        path = install_dir.joinpath(*_safe_member_path(name).parts)
        if not path.is_file() or _sha256_file(path) != digest:
            return None
    binary = install_dir / "bin" / target / _executable_name()
    return binary if binary.is_file() else None


def ensure_native_binary():
    """Return the Studio executable, using embedded files for Complete or downloading Compact's target."""
    config = _read_config()
    manifest = _read_payload_manifest()
    edition = manifest["edition"]
    bundled_development = edition == "development" and manifest.get("channel") == "development"
    is_embedded_package = edition in {"complete", "nightly"} or bundled_development
    if edition in {"compact", "complete", "nightly"} or bundled_development:
        manifest_path = _addon_root() / "payload_manifest.json"
        try:
            mtime = manifest_path.stat().st_mtime_ns if manifest_path.is_file() else None
        except OSError:
            mtime = None
        verify_key = (str(_addon_root().resolve()), mtime, len(manifest.get("files", {})))
        if verify_key not in _VERIFIED_MANIFEST_CACHE:
            _verify_packaged_files(manifest)
            _VERIFIED_MANIFEST_CACHE.add(verify_key)

    target = _target_name()
    executable_name = _executable_name()
    addon_root = _addon_root()

    if is_embedded_package:
        binary = addon_root / "native" / "bin" / target / executable_name
        if not binary.is_file():
            raise NativeLaunchError(f"{edition.title()} package is missing its bundled Studio binary for {target}")
        if sys.platform != "win32":
            try:
                binary.chmod(binary.stat().st_mode | 0o111)
            except OSError:
                pass
        return binary

    component = manifest.get("components", {}).get("studio", {}).get(target)
    if not isinstance(component, dict):
        if edition == "development":
            component = {
                "asset": config["components"]["studio_asset_pattern"].format(target=target),
                "sha256": "",
                "members": {},
            }
        else:
            raise NativeLaunchError("This Compact package has no pinned Studio download component")
    complete_tag = config["components"]["release_tag"]
    root = _install_root()
    install_dir = root / config["version"] / "studio" / target
    existing = _valid_existing_studio(install_dir, config["version"], target, component)
    if existing is not None:
        if sys.platform != "win32":
            existing.chmod(existing.stat().st_mode | 0o111)
        return existing

    staging = Path(tempfile.mkdtemp(prefix=".better-character-studio-", dir=str(root)))
    try:
        downloads = staging / "downloads"
        downloads.mkdir()
        bundle = _download_component(component, complete_tag, downloads)
        files = _extract_archive(bundle, component, staging)
        expected_binary = staging / "bin" / target / executable_name
        if not expected_binary.is_file():
            raise NativeLaunchError("Downloaded Studio archive did not contain its platform executable")
        marker = {
            "version": config["version"],
            "target": target,
            "component_sha256": component["sha256"],
            "files": component["members"],
        }
        (staging / "installed.json").write_text(
            json.dumps(marker, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        shutil.rmtree(downloads, ignore_errors=True)
        install_dir.parent.mkdir(parents=True, exist_ok=True)
        if install_dir.exists():
            shutil.rmtree(install_dir)
        os.replace(staging, install_dir)
        binary = install_dir / "bin" / target / executable_name
        if not binary.is_file():
            raise NativeLaunchError("Downloaded Studio component did not contain its executable")
        if sys.platform != "win32":
            binary.chmod(binary.stat().st_mode | 0o111)
        return binary
    except NativeLaunchError:
        raise
    except Exception as exc:
        raise NativeLaunchError(f"Studio installation failed: {exc}") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def load_window_module():
    """Load the bundled floating window in Complete or download it on demand in Compact."""
    config = _read_config()
    manifest = _read_payload_manifest()
    if manifest["edition"] in {"compact", "complete", "nightly"} or (
        manifest["edition"] == "development" and manifest.get("channel") == "development"
    ):
        _verify_packaged_files(manifest)
    addon_module = _addon_root() / "void_window.py"
    module_path = addon_module

    if not addon_module.is_file():
        component = manifest.get("components", {}).get("stage_window")
        if not isinstance(component, dict):
            raise NativeLaunchError("This Compact package has no floating Stage window download")
        root = _install_root()
        modules_dir = root / config["version"] / "modules"
        module_path = modules_dir / config["components"]["stage_window_module"]
        expected_hash = component.get("members", {}).get(config["components"]["stage_window_module"])
        needs_download = not module_path.is_file() or not expected_hash or _sha256_file(module_path) != expected_hash
        if needs_download:
            staging = Path(tempfile.mkdtemp(prefix=".better-character-window-", dir=str(root)))
            try:
                downloads = staging / "downloads"
                downloads.mkdir()
                bundle = _download_component(component, config["components"]["release_tag"], downloads)
                extracted = _extract_archive(bundle, component, staging)
                staged_module = staging / config["components"]["stage_window_module"]
                if not staged_module.is_file():
                    raise NativeLaunchError("Floating Stage component did not contain void_window.py")
                modules_dir.mkdir(parents=True, exist_ok=True)
                temporary = modules_dir / "void_window.py.part"
                shutil.copy2(staged_module, temporary)
                os.replace(temporary, module_path)
            finally:
                shutil.rmtree(staging, ignore_errors=True)

    existing = sys.modules.get(_WINDOW_MODULE_NAME)
    if existing is not None and Path(getattr(existing, "__file__", "")).resolve() == module_path.resolve():
        return existing

    if module_path == addon_module:
        return importlib.import_module(".void_window", __package__)
    spec = importlib.util.spec_from_file_location(_WINDOW_MODULE_NAME, module_path)
    if spec is None or spec.loader is None:
        raise NativeLaunchError("Could not load the downloaded Blender Stage window module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_WINDOW_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_WINDOW_MODULE_NAME, None)
        raise
    return module


def register_stage_window():
    """Load and register the optional Blender-native floating Stage window classes."""
    import bpy

    module = load_window_module()
    for cls in (module.BETTERCHAR_OT_stage_action, module.BETTERCHAR_OT_character_stage):
        try:
            bpy.utils.register_class(cls)
        except (RuntimeError, ValueError) as exc:
            if "already registered" not in str(exc).lower():
                raise
    module.install_header_hook()
    return module


def unregister_stage_window():
    """Unregister the optional floating-window classes if they were loaded."""
    import bpy

    module = sys.modules.get(_WINDOW_MODULE_NAME)
    if module is None:
        return
    try:
        module.uninstall_header_hook()
    except Exception:
        pass
    for cls in (module.BETTERCHAR_OT_character_stage, module.BETTERCHAR_OT_stage_action):
        try:
            bpy.utils.unregister_class(cls)
        except (RuntimeError, ValueError):
            pass
    sys.modules.pop(_WINDOW_MODULE_NAME, None)


def launch_native_ui(ui="stage"):
    """Launch the requested workspace from the Studio executable."""
    if ui not in _ALLOWED_UIS:
        raise NativeLaunchError(f"Unknown native UI workspace: {ui}")
    binary = ensure_native_binary()
    kwargs = {"cwd": str(binary.parents[2])}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    try:
        return subprocess.Popen([str(binary), "--ui", ui], **kwargs)
    except OSError as exc:
        raise NativeLaunchError(f"Could not start {binary.name}: {exc}") from exc


def find_core_binary(studio_binary=None):
    """Locate core.exe alongside the Studio binary or in local Cargo target output."""
    target = _target_name()
    core_name = _CORE_EXECUTABLE_NAMES[target]
    candidates = []
    if studio_binary is not None:
        candidates.append(Path(studio_binary).with_name(core_name))
    addon_root = _addon_root()
    candidates.append(addon_root / "native" / "bin" / target / core_name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def ensure_core_running(studio_binary=None):
    """Start the persistent core.exe headless daemon once in the background if available."""
    from . import core_bridge

    if core_bridge.is_core_alive():
        return True
    core_bin = find_core_binary(studio_binary)
    if core_bin is None:
        return False
    if sys.platform != "win32":
        try:
            core_bin.chmod(core_bin.stat().st_mode | 0o111)
        except OSError:
            pass
    kwargs = {"cwd": str(core_bin.parent)}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    try:
        subprocess.Popen([str(core_bin), "--serve"], **kwargs)
    except OSError:
        return False
    return True
