"""Standalone background post-release auto-updater for BetterTexture-ing.

Periodically checks `bt-v<version>` GitHub Release `release-meta.json` on a background
daemon thread (zero UI freeze, ETag-cached, SHA-256 verified, respects `bpy.app.online_access`).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

try:
	import bpy
except ImportError:  # pragma: no cover - unit testing outside Blender
	bpy = None


_REPOSITORY = "Kate-alt-69/BetterCharacter"
_USER_AGENT = "BetterTexture-ing-AutoUpdater/0.1.0"
_ADDON_ID = "bettertexture_ing"
_DEFAULT_INTERVAL_HOURS = 6.0


def _parse_semver(version: str) -> tuple[int, ...]:
	parts = re.findall(r"\d+", str(version or "0"))
	return tuple(int(p) for p in parts) if parts else (0,)


def is_newer_post_release(local_meta: dict, remote_meta: dict) -> bool:
	"""Return True when `remote_meta` has a newer base or post-version than `local_meta`."""
	if remote_meta.get("addon_id") not in (None, _ADDON_ID):
		return False
	lb = _parse_semver(local_meta.get("base_version", "0.0.0"))
	rb = _parse_semver(remote_meta.get("base_version", "0.0.0"))
	if rb != lb:
		return rb > lb
	return int(remote_meta.get("post_version", 0)) > int(local_meta.get("post_version", 0))


def read_local_release_meta(addon_root: Path | None = None) -> dict:
	"""Read local `release_meta.json`, falling back to `blender_manifest.toml` + post 0001."""
	root = addon_root or Path(__file__).resolve().parent
	meta_path = root / "release_meta.json"
	if meta_path.is_file():
		try:
			data = json.loads(meta_path.read_text(encoding="utf-8"))
			if isinstance(data, dict) and data.get("base_version"):
				return data
		except (OSError, json.JSONDecodeError):
			pass

	base_ver = "0.1.0"
	manifest_path = root / "blender_manifest.toml"
	if manifest_path.is_file():
		try:
			base_ver = str(tomllib.loads(manifest_path.read_text(encoding="utf-8")).get("version", base_ver))
		except Exception:
			pass

	return {
		"schema_version": 1,
		"addon_id": _ADDON_ID,
		"base_version": base_ver,
		"post_version": 1,
		"post_version_str": "0001",
		"full_version": f"{base_ver}-0001",
		"tag": f"bt-v{base_ver}",
	}


class _UpdaterState:
	status: str = "Up to date"
	checking: bool = False
	pending_zip: Path | None = None
	pending_version: str = ""
	timer_registered: bool = False


_STATE = _UpdaterState()


def get_status_line() -> str:
	local = read_local_release_meta()
	full = local.get("full_version", local.get("base_version", "0.1.0"))
	return f"v{full} · {_STATE.status}"


def _state_cache_path() -> Path:
	if bpy is not None:
		base = Path(bpy.utils.user_resource("CONFIG", path="bettertexture_ing", create=True))
	else:
		base = Path(tempfile.gettempdir()) / "bettertexture_ing"
		base.mkdir(parents=True, exist_ok=True)
	return base / "updater_state.json"


def _load_cache() -> dict:
	p = _state_cache_path()
	if p.is_file():
		try:
			return json.loads(p.read_text(encoding="utf-8"))
		except Exception:
			pass
	return {}


def _save_cache(data: dict) -> None:
	try:
		_state_cache_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
	except Exception:
		pass


def _prefs():
	if bpy is None:
		return None
	for key in (__package__, _ADDON_ID):
		if key and key in bpy.context.preferences.addons:
			return bpy.context.preferences.addons[key].preferences
	return None


def _online_allowed() -> bool:
	if bpy is None:
		return True
	return bool(getattr(bpy.app, "online_access", True))


def _apply_staged_update_main_thread():
	zip_path = _STATE.pending_zip
	target_ver = _STATE.pending_version
	_STATE.pending_zip = None
	_STATE.pending_version = ""
	if zip_path is None or not zip_path.is_file() or bpy is None:
		return None

	installed = False
	if hasattr(bpy.ops, "extensions") and hasattr(bpy.ops.extensions, "package_install_files"):
		try:
			res = bpy.ops.extensions.package_install_files(
				filepath=str(zip_path),
				repo="user_default",
				enable_on_install=True,
			)
			installed = "FINISHED" in res
		except Exception:
			installed = False

	try:
		shutil.rmtree(zip_path.parent, ignore_errors=True)
	except Exception:
		pass

	_STATE.status = f"Updated to v{target_ver}" if installed else f"Update v{target_ver} ready"
	return None


def _background_check(force: bool = False) -> None:
	if _STATE.checking:
		return
	_STATE.checking = True
	try:
		if not _online_allowed():
			_STATE.status = "Offline mode"
			return

		prefs = _prefs()
		interval_sec = float(getattr(prefs, "check_interval_hours", _DEFAULT_INTERVAL_HOURS)) * 3600.0
		cache = _load_cache()
		now = time.time()
		if not force and (now - float(cache.get("last_checked", 0.0))) < max(300.0, interval_sec):
			return

		local = read_local_release_meta()
		tag = str(local.get("tag") or f"bt-v{local['base_version']}")
		meta_url = f"https://github.com/{_REPOSITORY}/releases/download/{tag}/release-meta.json"

		headers = {"User-Agent": _USER_AGENT}
		if not force and cache.get("etag"):
			headers["If-None-Match"] = str(cache["etag"])

		req = urllib.request.Request(meta_url, headers=headers)
		try:
			with urllib.request.urlopen(req, timeout=15) as resp:
				remote = json.loads(resp.read().decode("utf-8"))
				cache["etag"] = resp.headers.get("ETag", "")
		except urllib.error.HTTPError as exc:
			if exc.code == 304:
				cache["last_checked"] = now
				_save_cache(cache)
				_STATE.status = "Up to date"
				return
			_STATE.status = "No published post-release yet" if exc.code == 404 else f"Check skipped ({exc.code})"
			cache["last_checked"] = now
			_save_cache(cache)
			return
		except Exception:
			_STATE.status = "Check skipped (network)"
			return

		cache["last_checked"] = now
		_save_cache(cache)

		if not is_newer_post_release(local, remote):
			_STATE.status = "Up to date"
			return

		asset = str(remote.get("asset", ""))
		expected_sha = str(remote.get("sha256", "")).lower()
		full_ver = str(remote.get("full_version", remote.get("base_version", "")))
		if not asset or len(expected_sha) != 64:
			_STATE.status = f"Update v{full_ver} available"
			return

		_STATE.status = f"Downloading v{full_ver}..."
		dl_url = f"https://github.com/{_REPOSITORY}/releases/download/{tag}/{asset}"
		stage_dir = Path(tempfile.mkdtemp(prefix="bt_upd_"))
		zip_path = stage_dir / asset
		dl_req = urllib.request.Request(dl_url, headers={"User-Agent": _USER_AGENT})
		with urllib.request.urlopen(dl_req, timeout=60) as resp:
			data = resp.read()
		if hashlib.sha256(data).hexdigest().lower() != expected_sha:
			shutil.rmtree(stage_dir, ignore_errors=True)
			_STATE.status = "Update rejected (SHA-256 mismatch)"
			return
		zip_path.write_bytes(data)

		with zipfile.ZipFile(zip_path, "r") as zf:
			if zf.testzip() is not None:
				shutil.rmtree(stage_dir, ignore_errors=True)
				_STATE.status = "Update rejected (corrupt ZIP)"
				return

		_STATE.pending_zip = zip_path
		_STATE.pending_version = full_ver
		if bpy is not None:
			bpy.app.timers.register(_apply_staged_update_main_thread, first_interval=0.2)
	finally:
		_STATE.checking = False


def trigger_check_async(force: bool = False) -> None:
	thread = threading.Thread(target=_background_check, args=(force,), daemon=True)
	thread.start()


def _timer_tick():
	prefs = _prefs()
	enabled = bool(getattr(prefs, "auto_update_enabled", True))
	interval_hours = float(getattr(prefs, "check_interval_hours", _DEFAULT_INTERVAL_HOURS))
	if enabled:
		trigger_check_async(force=False)
	return max(300.0, interval_hours * 3600.0)


def start_auto_updater() -> None:
	if bpy is None or _STATE.timer_registered:
		return
	_STATE.timer_registered = True
	bpy.app.timers.register(_timer_tick, first_interval=8.0)


def stop_auto_updater() -> None:
	_STATE.timer_registered = False
	if bpy is not None:
		try:
			if bpy.app.timers.is_registered(_timer_tick):
				bpy.app.timers.unregister(_timer_tick)
		except Exception:
			pass


if bpy is not None:

	class BETTERTEX_OT_check_updates(bpy.types.Operator):
		"""Check GitHub immediately for a newer BetterTexture-ing post-release hotfix."""

		bl_idname = "bettertexture_ing.check_updates"
		bl_label = "Check Post-Release Updates"
		bl_options = {"REGISTER"}

		def execute(self, context):
			trigger_check_async(force=True)
			self.report({"INFO"}, "Checking GitHub for BetterTexture-ing post-release updates...")
			return {"FINISHED"}

	class BetterTexturingPreferences(bpy.types.AddonPreferences):
		bl_idname = __package__ or _ADDON_ID

		auto_update_enabled: bpy.props.BoolProperty(
			name="Auto-Update Post-Releases",
			description="Automatically download and apply verified BetterTexture-ing hotfixes from GitHub Releases",
			default=True,
		)

		check_interval_hours: bpy.props.FloatProperty(
			name="Check Interval (Hours)",
			description="How often to check GitHub for newer post-release updates",
			default=_DEFAULT_INTERVAL_HOURS,
			min=0.5,
			max=168.0,
		)

		def draw(self, context):
			layout = self.layout
			layout.label(text=get_status_line(), icon="URL")
			row = layout.row(align=True)
			row.prop(self, "auto_update_enabled")
			row.prop(self, "check_interval_hours")
			layout.operator(BETTERTEX_OT_check_updates.bl_idname, icon="FILE_REFRESH")

	CLASSES = (
		BETTERTEX_OT_check_updates,
		BetterTexturingPreferences,
	)
else:  # pragma: no cover
	CLASSES = ()
