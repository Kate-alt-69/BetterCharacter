"""Install and launch the GPUI companion from the pinned GitHub release pair."""

import hashlib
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


class NativeLaunchError(RuntimeError):
	"""A release, verification, installation, or launch operation failed."""


def _read_config():
	path = Path(__file__).with_name("native_release.json")
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, json.JSONDecodeError) as exc:
		raise NativeLaunchError(f"Could not read native release configuration: {exc}") from exc
	if data.get("schema_version") != 1:
		raise NativeLaunchError("Unsupported native release configuration version")
	if data.get("repository") != _REPOSITORY:
		raise NativeLaunchError("Native release repository does not match the built-in repository")
	return data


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
			raise NativeLaunchError("The native companion currently supports Windows x86_64 only")
		return "windows-x86_64"
	if sys.platform.startswith("linux"):
		if arch != "x86_64":
			raise NativeLaunchError("The native companion currently supports Linux x86_64 only")
		return "linux-x86_64"
	if sys.platform == "darwin":
		if arch != "aarch64":
			raise NativeLaunchError("The native companion currently supports macOS Apple Silicon only")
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
				"Blender Online Access is disabled. Enable it in Preferences to download the native companion."
			)
	except ImportError:
		pass

	if not url.startswith("https://api.github.com/") and not url.startswith(
		"https://github.com/" + _REPOSITORY + "/releases/download/"
	):
		raise NativeLaunchError("Refusing to contact an unexpected download host")
	request = urllib.request.Request(
		url,
		headers={
			"Accept": accept,
			"User-Agent": _USER_AGENT,
			"X-GitHub-Api-Version": "2026-03-10",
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


def _download_asset(asset, destination):
	url = asset.get("browser_download_url", "")
	if not url.startswith("https://github.com/" + _REPOSITORY + "/releases/download/"):
		raise NativeLaunchError("Release asset has an unexpected download URL")

	destination = Path(destination)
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
			expected = advertised.split(":", 1)[1].lower()
			if actual != expected:
				raise NativeLaunchError(f"GitHub asset digest mismatch for {asset.get('name')}")
		os.replace(temporary, destination)
		return actual
	except Exception:
		try:
			temporary.unlink(missing_ok=True)
		except OSError:
			pass
		raise


def _asset_pair(release, assets, config, work_dir):
	names = config["assets"]
	index_name = names["index_bundle"]
	checksum_name = names["checksum_bundle"]
	if index_name not in assets or checksum_name not in assets:
		raise NativeLaunchError(
			f"Release {release.get('tag_name')} must contain {index_name} and {checksum_name}"
		)

	index_path = Path(work_dir) / index_name
	checksum_path = Path(work_dir) / checksum_name
	_download_asset(assets[index_name], index_path)
	_download_asset(assets[checksum_name], checksum_path)
	checksum_index = _verify_bundle_checksum(index_path, checksum_path, names["checksum_member"])
	return index_path, checksum_index


def _read_checksum_index(checksum_path, checksum_member):
	try:
		with zipfile.ZipFile(checksum_path, "r") as checksums:
			raw = checksums.read(checksum_member).decode("utf-8")
	except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError) as exc:
		raise NativeLaunchError(f"Invalid checksum archive: {exc}") from exc

	outer_hashes = {}
	index_member_hashes = {}
	asset_member_hashes = {}
	for line in raw.splitlines():
		parts = line.strip().split(None, 1)
		if len(parts) != 2:
			continue
		digest = parts[0].lower()
		filename = parts[1].lstrip("*").strip()
		if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
			continue

		if "::" in filename:
			asset_name, member_name = filename.split("::", 1)
			if not asset_name.endswith(".zip"):
				raise NativeLaunchError(f"Invalid platform checksum entry: {filename}")
			member_name = _safe_member_path(member_name).as_posix()
			members = asset_member_hashes.setdefault(asset_name, {})
			if member_name in members:
				raise NativeLaunchError(f"Duplicate SHA-256 entry for {filename}")
			members[member_name] = digest
		elif filename.endswith(".zip"):
			if filename in outer_hashes:
				raise NativeLaunchError(f"Duplicate SHA-256 entry for {filename}")
			outer_hashes[filename] = digest
		else:
			member_name = _safe_member_path(filename).as_posix()
			if member_name in index_member_hashes:
				raise NativeLaunchError(f"Duplicate SHA-256 entry for {filename}")
			index_member_hashes[member_name] = digest

	if "bin.zip" not in outer_hashes:
		raise NativeLaunchError("Checksum archive does not contain a valid SHA-256 for bin.zip")
	return {
		"outer": outer_hashes,
		"index_members": index_member_hashes,
		"asset_members": asset_member_hashes,
	}


def _verify_bundle_checksum(index_path, checksum_path, checksum_member):
	"""Verify the small index ZIP and return hashes for the platform assets."""
	checksum_index = _read_checksum_index(checksum_path, checksum_member)
	if _sha256_file(index_path) != checksum_index["outer"]["bin.zip"]:
		raise NativeLaunchError("bin.zip SHA-256 verification failed")

	try:
		with zipfile.ZipFile(index_path, "r") as index:
			members = {}
			for info in index.infolist():
				if info.is_dir():
					continue
				if info.filename in members:
					raise NativeLaunchError(f"Index archive contains a duplicate member: {info.filename}")
				_safe_member_path(info.filename)
				members[info.filename] = info

			if set(checksum_index["index_members"]) != set(members):
				missing = sorted(set(members) - set(checksum_index["index_members"]))
				extra = sorted(set(checksum_index["index_members"]) - set(members))
				raise NativeLaunchError(
					"Checksum archive does not exactly match bin.zip contents "
					f"(missing: {missing}; unexpected: {extra})"
				)
			for filename, info in members.items():
				actual = hashlib.sha256(index.read(info)).hexdigest()
				if actual != checksum_index["index_members"][filename]:
					raise NativeLaunchError(f"SHA-256 verification failed for {filename}")
	except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
		raise NativeLaunchError(f"Invalid release index archive: {exc}") from exc

	return checksum_index


def _verify_platform_bundle(bundle_path, asset_name, checksum_index):
	"""Verify the selected platform archive and all files inside it."""
	expected_outer = checksum_index["outer"].get(asset_name)
	if not expected_outer:
		raise NativeLaunchError(f"Checksum archive is missing {asset_name}")
	if _sha256_file(bundle_path) != expected_outer:
		raise NativeLaunchError(f"{asset_name} SHA-256 verification failed")

	expected_members = checksum_index["asset_members"].get(asset_name)
	if expected_members is None:
		raise NativeLaunchError(f"Checksum archive has no file hashes for {asset_name}")

	try:
		with zipfile.ZipFile(bundle_path, "r") as archive:
			members = {}
			for info in archive.infolist():
				if info.is_dir():
					continue
				if info.filename in members:
					raise NativeLaunchError(
						f"{asset_name} contains a duplicate member: {info.filename}"
					)
				_safe_member_path(info.filename)
				members[info.filename] = info

			if set(expected_members) != set(members):
				missing = sorted(set(members) - set(expected_members))
				extra = sorted(set(expected_members) - set(members))
				raise NativeLaunchError(
					f"Checksum entries do not exactly match {asset_name} "
					f"(missing: {missing}; unexpected: {extra})"
				)
			for filename, info in members.items():
				actual = hashlib.sha256(archive.read(info)).hexdigest()
				if actual != expected_members[filename]:
					raise NativeLaunchError(
						f"SHA-256 verification failed for {asset_name}::{filename}"
					)
	except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
		raise NativeLaunchError(f"Invalid platform archive {asset_name}: {exc}") from exc

	return set(members)


def _read_manifest(index_path, config, tag, channel, target):
	try:
		with zipfile.ZipFile(index_path, "r") as index:
			member_name = config["assets"]["manifest_member"]
			manifest = json.loads(index.read(member_name).decode("utf-8"))
	except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
		raise NativeLaunchError(f"Invalid native release manifest: {exc}") from exc

	if manifest.get("format_version") != 2:
		raise NativeLaunchError("Unsupported native release manifest format")
	if manifest.get("version") != config["version"]:
		raise NativeLaunchError("Native release version does not match the extension pin")
	if manifest.get("release_tag") != tag or manifest.get("channel") != channel:
		raise NativeLaunchError("Native release tag or channel does not match the requested release")

	target_data = manifest.get("targets", {}).get(target)
	if not isinstance(target_data, dict):
		raise NativeLaunchError(f"Release {tag} does not include the {target} platform")

	asset = target_data.get("asset")
	expected_asset = config["assets"]["platform_bundle_pattern"].format(target=target)
	binary = target_data.get("binary")
	runtime = target_data.get("runtime", [])
	if asset != expected_asset:
		raise NativeLaunchError(f"Release manifest has an unexpected asset name for {target}")
	if not isinstance(binary, str) or not isinstance(runtime, list):
		raise NativeLaunchError("Native release manifest has an invalid target entry")
	_safe_member_path(binary)
	for item in runtime:
		_safe_member_path(item)
	return manifest, target_data


def _extract_member(bundle_path, member_name, destination_root):
	member = _safe_member_path(member_name)
	destination_root = Path(destination_root).resolve()
	destination = destination_root.joinpath(*member.parts)
	resolved = destination.resolve()
	if destination_root != resolved and destination_root not in resolved.parents:
		raise NativeLaunchError(f"Archive path escaped installation directory: {member_name}")
	destination.parent.mkdir(parents=True, exist_ok=True)

	try:
		with zipfile.ZipFile(bundle_path, "r") as bundle:
			with bundle.open(member_name, "r") as source, open(destination, "wb") as output:
				shutil.copyfileobj(source, output, _CHUNK_SIZE)
	except (OSError, KeyError, zipfile.BadZipFile, RuntimeError) as exc:
		raise NativeLaunchError(f"Could not extract {member_name}: {exc}") from exc
	return destination


def _download_and_verify(channel, tag, config, work_dir, target):
	release, assets = _release_for_tag(tag)
	index_path, checksum_index = _asset_pair(release, assets, config, work_dir)
	manifest, target_data = _read_manifest(index_path, config, tag, channel, target)

	asset_name = target_data["asset"]
	if asset_name not in assets:
		raise NativeLaunchError(f"Release {tag} is missing its {asset_name} platform asset")
	platform_path = Path(work_dir) / asset_name
	_download_asset(assets[asset_name], platform_path)
	members = _verify_platform_bundle(platform_path, asset_name, checksum_index)

	binary_member = target_data["binary"]
	if binary_member not in members:
		raise NativeLaunchError(f"{asset_name} does not contain its declared executable")
	runtime_members = set(target_data.get("runtime", []))
	if channel == "compact" and runtime_members & members:
		raise NativeLaunchError(f"Compact {asset_name} unexpectedly contains runtime sidecars")
	if channel == "complete" and not runtime_members.issubset(members):
		missing = sorted(runtime_members - members)
		raise NativeLaunchError(f"Complete {asset_name} is missing runtime files: {missing}")

	return platform_path, manifest, target_data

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


def _read_manifest(bundle_path, config, tag, channel, target):
	try:
		with zipfile.ZipFile(bundle_path, "r") as bundle:
			member_name = config["assets"]["manifest_member"]
			manifest = json.loads(bundle.read(member_name).decode("utf-8"))
	except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
		raise NativeLaunchError(f"Invalid native binary manifest: {exc}") from exc

	if manifest.get("format_version") != 1:
		raise NativeLaunchError("Unsupported native binary bundle format")
	if manifest.get("version") != config["version"]:
		raise NativeLaunchError("Native binary bundle version does not match the extension pin")
	if manifest.get("release_tag") != tag or manifest.get("channel") != channel:
		raise NativeLaunchError("Native binary bundle tag or channel does not match the requested release")
	target_data = manifest.get("targets", {}).get(target)
	if not isinstance(target_data, dict):
		raise NativeLaunchError(f"Release {tag} does not include the {target} platform")
	binary = target_data.get("binary")
	runtime = target_data.get("runtime", [])
	if not isinstance(binary, str) or not isinstance(runtime, list):
		raise NativeLaunchError("Native binary manifest has an invalid target entry")
	_safe_member_path(binary)
	for item in runtime:
		_safe_member_path(item)
	return manifest, target_data


def _extract_member(bundle_path, member_name, destination_root):
	member = _safe_member_path(member_name)
	destination_root = Path(destination_root).resolve()
	destination = destination_root.joinpath(*member.parts)
	resolved = destination.resolve()
	if destination_root != resolved and destination_root not in resolved.parents:
		raise NativeLaunchError(f"Archive path escaped installation directory: {member_name}")
	destination.parent.mkdir(parents=True, exist_ok=True)

	try:
		with zipfile.ZipFile(bundle_path, "r") as bundle:
			with bundle.open(member_name, "r") as source, open(destination, "wb") as output:
				shutil.copyfileobj(source, output, _CHUNK_SIZE)
	except (OSError, KeyError, zipfile.BadZipFile, RuntimeError) as exc:
		raise NativeLaunchError(f"Could not extract {member_name}: {exc}") from exc
	return destination


def _download_and_verify(channel, tag, config, work_dir, target):
	release, assets = _release_for_tag(tag)
	bundle_path = _asset_pair(release, assets, config, work_dir)
	manifest, target_data = _read_manifest(bundle_path, config, tag, channel, target)
	return bundle_path, manifest, target_data


def _valid_existing_install(install_dir, version, channel, target, executable_name):
	marker = install_dir / "installed.json"
	binary = install_dir / "bin" / target / executable_name
	try:
		data = json.loads(marker.read_text(encoding="utf-8"))
	except (OSError, json.JSONDecodeError):
		return None
	if data.get("version") != version or data.get("channel") != channel or data.get("target") != target:
		return None
	if not binary.is_file() or _sha256_file(binary) != data.get("binary_sha256"):
		return None
	runtime_hashes = data.get("runtime_sha256", {})
	for relative in data.get("runtime", []):
		path = install_dir.joinpath(*_safe_member_path(relative).parts)
		if not path.is_file() or _sha256_file(path) != runtime_hashes.get(relative):
			return None
	return binary


def ensure_native_binary(distribution=None):
	"""Install the pinned Compact or Complete release and return its executable path."""
	config = _read_config()
	channel = (distribution or config.get("default_channel", "compact")).lower()
	if channel not in {"compact", "complete"}:
		raise NativeLaunchError(f"Unknown native distribution: {channel}")

	target = _target_name()
	executable_name = _executable_name()
	tag = config["channels"][channel]["tag"]
	root = _install_root()
	install_dir = root / config["version"] / channel / target

	existing = _valid_existing_install(install_dir, config["version"], channel, target, executable_name)
	if existing is not None:
		return existing

	staging = Path(tempfile.mkdtemp(prefix=".better-character-", dir=str(root)))
	try:
		work = staging / "downloads"
		work.mkdir()
		platform_bundle, manifest, target_data = _download_and_verify(
			channel, tag, config, work, target
		)

		binary_member = target_data["binary"]
		if Path(binary_member).name != executable_name:
			raise NativeLaunchError(
				f"Release binary name does not match this platform: expected {executable_name}"
			)

		_extract_member(platform_bundle, binary_member, staging)
		runtime_members = list(target_data.get("runtime", []))

		if channel == "compact" and runtime_members:
			complete_tag = config["channels"]["complete"]["tag"]
			complete_work = staging / "complete-download"
			complete_work.mkdir()
			complete_bundle, complete_manifest, complete_target = _download_and_verify(
				"complete", complete_tag, config, complete_work, target
			)
			available = set(complete_target.get("runtime", []))
			if available != set(runtime_members):
				raise NativeLaunchError(
					"Compact and Complete runtime requirements do not match for this platform"
				)
			for member in runtime_members:
				_extract_member(complete_bundle, member, staging)

		elif channel == "complete":
			for member in runtime_members:
				_extract_member(platform_bundle, member, staging)

		staged_binary = staging.joinpath(*_safe_member_path(binary_member).parts)
		if not staged_binary.is_file():
			raise NativeLaunchError("The downloaded bundle did not contain its declared executable")

		runtime_hashes = {}
		for relative in runtime_members:
			runtime_path = staging.joinpath(*_safe_member_path(relative).parts)
			runtime_hashes[relative] = _sha256_file(runtime_path)

		marker_data = {
			"version": config["version"],
			"channel": channel,
			"release_tag": tag,
			"target": target,
			"binary": binary_member,
			"binary_sha256": _sha256_file(staged_binary),
			"runtime": runtime_members,
			"runtime_sha256": runtime_hashes,
		}
		(staging / "installed.json").write_text(
			json.dumps(marker_data, indent=2) + "\n",
			encoding="utf-8",
		)

		# Downloaded archives are temporary; the installed tree keeps only
		# verified executable/runtime files and its install marker.
		shutil.rmtree(work, ignore_errors=True)
		shutil.rmtree(staging / "complete-download", ignore_errors=True)

		install_dir.parent.mkdir(parents=True, exist_ok=True)
		if install_dir.exists():
			shutil.rmtree(install_dir)
		os.replace(staging, install_dir)
		binary = install_dir.joinpath(*_safe_member_path(binary_member).parts)
		if sys.platform != "win32":
			binary.chmod(binary.stat().st_mode | 0o111)
		return binary
	except NativeLaunchError:
		raise
	except Exception as exc:
		raise NativeLaunchError(f"Native companion installation failed: {exc}") from exc
	finally:
		if staging.exists():
			shutil.rmtree(staging, ignore_errors=True)


def launch_native_ui(ui="stage", distribution=None):
	"""Launch one UI mode from the single BetterCharacter executable."""
	binary = ensure_native_binary(distribution)
	args = [str(binary), "--ui", ui]
	kwargs = {"cwd": str(binary.parent.parent.parent)}
	if sys.platform == "win32":
		kwargs["creationflags"] = (
			getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
			| getattr(subprocess, "CREATE_NO_WINDOW", 0)
		)
	try:
		return subprocess.Popen(args, **kwargs)
	except OSError as exc:
		raise NativeLaunchError(f"Could not start {binary.name}: {exc}") from exc
