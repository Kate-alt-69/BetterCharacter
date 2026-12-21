#!/usr/bin/env python3
"""Standalone build, validation, and packaging script for BetterTexture-ing."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import py_compile
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ADDON_DIR = ROOT / "bettertexture_ing"
DEFAULT_OUTPUT_DIR = ROOT / "dist"


def _read_version() -> str:
	with (ADDON_DIR / "blender_manifest.toml").open("rb") as handle:
		manifest = tomllib.load(handle)
	if manifest.get("id") != "bettertexture_ing" or manifest.get("type") != "add-on":
		raise ValueError("bettertexture_ing/blender_manifest.toml must declare id='bettertexture_ing' and type='add-on'")
	version = str(manifest.get("version", "")).strip()
	if not version:
		raise ValueError("bettertexture_ing/blender_manifest.toml is missing a version")
	return version


def validate_python_files() -> int:
	files = sorted(ADDON_DIR.rglob("*.py"))
	if not files:
		raise FileNotFoundError(f"No Python files found in {ADDON_DIR}")
	for path in files:
		py_compile.compile(str(path), doraise=True)
	return len(files)


def _build_release_meta(
	base_version: str,
	post_version: int,
	asset_name: str,
	sha256: str = "",
	commit: str = "",
) -> dict[str, object]:
	post_int = max(1, int(post_version))
	post_str = f"{post_int:04d}"
	return {
		"schema_version": 1,
		"addon_id": "bettertexture_ing",
		"base_version": base_version,
		"post_version": post_int,
		"post_version_str": post_str,
		"full_version": f"{base_version}-{post_str}",
		"tag": f"bt-v{base_version}",
		"asset": asset_name,
		"sha256": sha256,
		"commit": commit,
		"updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
	}


def package_addon(
	output_dir: Path,
	*,
	post_version: int | None = None,
	commit: str | None = None,
) -> tuple[Path, Path]:
	"""Package BetterTexture-ing as an independent installable Blender 4.2+ ZIP."""
	version = _read_version()
	count = validate_python_files()
	post_int = max(1, int(post_version if post_version is not None else os.environ.get("BT_POST_VERSION", "1")))
	commit_sha = commit if commit is not None else os.environ.get("GITHUB_SHA", "")
	print(f"Validated {count} BetterTexture-ing Python files (version {version}-{post_int:04d}).")

	output_dir = output_dir.resolve()
	output_dir.mkdir(parents=True, exist_ok=True)
	zip_path = output_dir / f"BetterTexture-ing-{version}.zip"
	tmp_path = zip_path.with_suffix(".zip.part")

	embedded_meta = _build_release_meta(version, post_int, zip_path.name, commit=commit_sha)

	try:
		with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
			for path in sorted(ADDON_DIR.rglob("*")):
				if not path.is_file() or path.is_symlink():
					continue
				if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
					continue
				rel = path.relative_to(ADDON_DIR).as_posix()
				if rel == "release_meta.json":
					continue
				archive.write(path, arcname=f"bettertexture_ing/{rel}")
			archive.writestr(
				"bettertexture_ing/release_meta.json",
				json.dumps(embedded_meta, indent=2, sort_keys=True) + "\n",
			)

		with zipfile.ZipFile(tmp_path, "r") as archive:
			bad = archive.testzip()
			if bad is not None:
				raise RuntimeError(f"CRC validation failed at {bad}")
		tmp_path.replace(zip_path)
	finally:
		tmp_path.unlink(missing_ok=True)

	digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
	checksum_path = output_dir / "SHA256SUMS"
	checksum_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")

	release_meta = dict(embedded_meta, sha256=digest)
	meta_path = output_dir / "release-meta.json"
	meta_path.write_text(json.dumps(release_meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")

	print(f"Created standalone add-on: {zip_path} ({zip_path.stat().st_size:,} bytes)")
	print(f"Release version: {release_meta['full_version']} · SHA256: {digest}")
	return zip_path, checksum_path


def run_tests() -> int:
	result = subprocess.run(
		[sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"],
		cwd=ROOT,
		check=False,
	)
	return result.returncode


def main() -> int:
	parser = argparse.ArgumentParser(description="Build and test BetterTexture-ing standalone Blender extension.")
	parser.add_argument(
		"mode",
		nargs="?",
		default="package",
		choices=("package", "validate", "test"),
		help="package (default): validate and build dist/BetterTexture-ing-<version>.zip; validate: check Python & manifest; test: run unit tests.",
	)
	parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
	parser.add_argument(
		"--post-version",
		type=int,
		default=None,
		help="4-digit internal post-release counter (e.g. 1 -> 0001). Defaults to BT_POST_VERSION env or 1.",
	)
	parser.add_argument("--commit", default=None, help="Optional Git commit SHA to record in release_meta.json.")
	args = parser.parse_args()

	if args.mode == "validate":
		version = _read_version()
		count = validate_python_files()
		print(f"OK: validated {count} BetterTexture-ing files (version {version}).")
		return 0
	if args.mode == "test":
		return run_tests()
	package_addon(args.output_dir, post_version=args.post_version, commit=args.commit)
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
