"""Bridge and dual installer (GitHub Release + Install from Disk) for BetterTexture-ing."""

from __future__ import annotations

import importlib
import json
import shutil
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

try:
	import addon_utils
	import bpy
	from bpy_extras.io_utils import ImportHelper
except ImportError:  # pragma: no cover - allows unit testing outside Blender
	addon_utils = None
	bpy = None
	ImportHelper = object


_REPOSITORY = "Kate-alt-69/BetterCharacter"
_API_RELEASES = f"https://api.github.com/repos/{_REPOSITORY}/releases"
_USER_AGENT = "BetterCharacter-Blender-Extension/0.1.0"
_EXPECTED_ID = "bettertexture_ing"


class TexturingInstallError(RuntimeError):
	"""Raised when BetterTexture-ing download, validation, or installation fails."""


def validate_texturing_zip(zip_path: Path) -> tuple[str, str]:
	"""Validate a BetterTexture-ing archive without locking to one exact version.

	Returns `(version, top_prefix)` if the ZIP contains a valid `bettertexture_ing`
	extension manifest (`id == "bettertexture_ing"`) and `__init__.py` with safe paths.
	"""
	path = Path(zip_path)
	if not path.is_file():
		raise TexturingInstallError(f"Archive not found: {path}")

	try:
		with zipfile.ZipFile(path, "r") as archive:
			bad = archive.testzip()
			if bad is not None:
				raise TexturingInstallError(f"Archive failed CRC check at {bad}")

			names = [info.filename for info in archive.infolist() if not info.is_dir()]
			if not names:
				raise TexturingInstallError("Archive is empty")

			for name in names:
				if name.startswith("/") or "\\" in name or any(part in {"", ".", ".."} for part in name.split("/")):
					raise TexturingInstallError(f"Archive contains unsafe path: {name}")

			manifest_member = next(
				(n for n in names if n == "blender_manifest.toml" or n.endswith("/blender_manifest.toml")),
				None,
			)
			if manifest_member is None:
				raise TexturingInstallError("Archive is missing blender_manifest.toml")

			prefix = manifest_member[: -len("blender_manifest.toml")]
			if f"{prefix}__init__.py" not in names:
				raise TexturingInstallError("Archive is missing __init__.py")

			manifest = tomllib.loads(archive.read(manifest_member).decode("utf-8"))
	except TexturingInstallError:
		raise
	except (OSError, zipfile.BadZipFile, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
		raise TexturingInstallError(f"Invalid BetterTexture-ing archive: {exc}") from exc

	if manifest.get("id") != _EXPECTED_ID or manifest.get("type") != "add-on":
		raise TexturingInstallError(
			f"Archive is not a BetterTexture-ing add-on (found id={manifest.get('id')!r})"
		)
	version = str(manifest.get("version", "")).strip() or "unknown"
	return version, prefix


def find_installed_module():
	"""Return `(module, version_str)` if BetterTexture-ing is loaded, else `(None, None)`."""
	# Check loaded modules first (handles both Blender 4.2+ bl_ext.* and legacy addons).
	for mod_name, mod in list(sys.modules.items()):
		if mod is None:
			continue
		if mod_name == _EXPECTED_ID or mod_name.endswith(f".{_EXPECTED_ID}"):
			if hasattr(mod, "prepare_mesh_for_painting"):
				return mod, str(getattr(mod, "VERSION", "installed"))

	# Try direct import if installed on sys.path.
	try:
		mod = importlib.import_module(_EXPECTED_ID)
		if hasattr(mod, "prepare_mesh_for_painting"):
			return mod, str(getattr(mod, "VERSION", "installed"))
	except Exception:
		pass

	return None, None


def install_from_disk(zip_path: Path) -> str:
	"""Validate and install any version of BetterTexture-ing from a local `.zip` file."""
	version, prefix = validate_texturing_zip(zip_path)
	if bpy is None:
		return version

	# Prefer Blender 4.2+'s native extension installer when available.
	installed_via_ext = False
	if hasattr(bpy.ops, "extensions") and hasattr(bpy.ops.extensions, "package_install_files"):
		try:
			result = bpy.ops.extensions.package_install_files(
				filepath=str(Path(zip_path).resolve()),
				repo="user_default",
				enable_on_install=True,
			)
			installed_via_ext = "FINISHED" in result
		except Exception:
			installed_via_ext = False

	if not installed_via_ext:
		# Fallback: extract cleanly into Blender's user addons directory and enable.
		addons_dir = Path(bpy.utils.user_resource("SCRIPTS", path="addons", create=True))
		target_dir = addons_dir / _EXPECTED_ID
		if target_dir.exists():
			shutil.rmtree(target_dir)
		target_dir.mkdir(parents=True, exist_ok=True)
		with zipfile.ZipFile(zip_path, "r") as archive:
			for info in archive.infolist():
				if info.is_dir() or not info.filename.startswith(prefix):
					continue
				rel = info.filename[len(prefix):]
				if not rel:
					continue
				dest = target_dir / rel
				dest.parent.mkdir(parents=True, exist_ok=True)
				dest.write_bytes(archive.read(info))
		if addon_utils is not None:
			addon_utils.enable(_EXPECTED_ID, default_set=True, persistent=True)

	return version


def download_latest_github_zip(dest_dir: Path) -> Path:
	"""Download the latest `bt-v*` BetterTexture-ing release ZIP from GitHub."""
	req = urllib.request.Request(
		_API_RELEASES,
		headers={"User-Agent": _USER_AGENT, "Accept": "application/vnd.github+json"},
	)
	try:
		with urllib.request.urlopen(req, timeout=20) as resp:
			releases = json.loads(resp.read().decode("utf-8"))
	except Exception as exc:
		raise TexturingInstallError(f"Could not query GitHub Releases: {exc}") from exc

	asset_url = None
	asset_name = None
	for rel in releases:
		tag = str(rel.get("tag_name", ""))
		if not tag.startswith("bt-v"):
			continue
		for asset in rel.get("assets", ()):
			name = str(asset.get("name", ""))
			if name.lower().startswith("bettertexture-ing-") and name.endswith(".zip"):
				asset_url = asset.get("browser_download_url")
				asset_name = name
				break
		if asset_url:
			break

	if not asset_url or not asset_name:
		raise TexturingInstallError(
			"No published `bt-v*` BetterTexture-ing release asset was found on GitHub yet. "
			"Use 'Install from Disk (.zip)' to install a local build."
		)

	dest_dir.mkdir(parents=True, exist_ok=True)
	target = dest_dir / asset_name
	dl_req = urllib.request.Request(asset_url, headers={"User-Agent": _USER_AGENT})
	try:
		with urllib.request.urlopen(dl_req, timeout=60) as resp:
			target.write_bytes(resp.read())
	except Exception as exc:
		raise TexturingInstallError(f"Failed downloading {asset_name}: {exc}") from exc

	return target


if bpy is not None:

	class BETTERCHAR_OT_install_texturing_github(bpy.types.Operator):
		"""Download and install the latest BetterTexture-ing release from GitHub."""

		bl_idname = "better_character.install_texturing_github"
		bl_label = "Auto-Install BetterTexture-ing"
		bl_options = {"REGISTER"}

		def execute(self, context):
			try:
				with tempfile.TemporaryDirectory(prefix="bt_dl_") as tmp:
					zip_path = download_latest_github_zip(Path(tmp))
					version = install_from_disk(zip_path)
			except TexturingInstallError as exc:
				self.report({"ERROR"}, str(exc))
				return {"CANCELLED"}
			self.report({"INFO"}, f"Installed BetterTexture-ing v{version} from GitHub")
			return {"FINISHED"}

	class BETTERCHAR_OT_install_texturing_disk(bpy.types.Operator, ImportHelper):
		"""Install any version of BetterTexture-ing from a local .zip file on disk."""

		bl_idname = "better_character.install_texturing_disk"
		bl_label = "Install BetterTexture-ing from Disk"
		bl_options = {"REGISTER"}

		filename_ext = ".zip"
		filter_glob: bpy.props.StringProperty(default="*.zip", options={"HIDDEN"})

		def execute(self, context):
			try:
				version = install_from_disk(Path(self.filepath))
			except TexturingInstallError as exc:
				self.report({"ERROR"}, str(exc))
				return {"CANCELLED"}
			self.report({"INFO"}, f"Installed BetterTexture-ing v{version} from disk")
			return {"FINISHED"}

	class BETTERCHAR_OT_prepare_painting(bpy.types.Operator):
		"""Run BetterTexture-ing Auto-UV + Auto-Texture and hand off to Simple Painter."""

		bl_idname = "better_character.prepare_painting"
		bl_label = "Prepare Mesh for Simple Painter"
		bl_options = {"REGISTER", "UNDO"}

		def execute(self, context):
			mod, _ = find_installed_module()
			if mod is None:
				self.report({"ERROR"}, "Install BetterTexture-ing first (GitHub or Disk)")
				return {"CANCELLED"}
			props = context.scene.better_character
			target = props.target_mesh or context.active_object
			try:
				result = mod.prepare_mesh_for_painting(context, obj=target, enter_paint_mode=True)
			except Exception as exc:
				self.report({"ERROR"}, str(exc))
				return {"CANCELLED"}
			self.report(
				{"INFO"},
				f"Ready for painting ({result['preset']} · {result['overlaps']} overlaps)",
			)
			return {"FINISHED"}

	CLASSES = (
		BETTERCHAR_OT_install_texturing_github,
		BETTERCHAR_OT_install_texturing_disk,
		BETTERCHAR_OT_prepare_painting,
	)
else:  # pragma: no cover
	CLASSES = ()
