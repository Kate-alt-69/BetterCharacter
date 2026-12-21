#!/usr/bin/env python3
"""Dynamic `<base_version>-<post_version>` release metadata helper for GitHub Actions & builds."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import urllib.error
import urllib.request
from pathlib import Path


_USER_AGENT = "BetterCharacter-Release-Tool/0.1.0"
_REPO_DEFAULT = "Kate-alt-69/BetterCharacter"


def format_post_version(post_num: int) -> str:
	return f"{max(1, int(post_num)):04d}"


def parse_semver_tuple(version: str) -> tuple[int, ...]:
	parts = re.findall(r"\d+", str(version or "0"))
	return tuple(int(p) for p in parts) if parts else (0,)


def is_newer_release(local_meta: dict, remote_meta: dict) -> bool:
	"""Return True if `remote_meta` is strictly newer than `local_meta`."""
	local_base = parse_semver_tuple(local_meta.get("base_version", "0.0.0"))
	remote_base = parse_semver_tuple(remote_meta.get("base_version", "0.0.0"))
	if remote_base != local_base:
		return remote_base > local_base
	return int(remote_meta.get("post_version", 0)) > int(local_meta.get("post_version", 0))


def fetch_remote_post_version(tag: str, repo: str = _REPO_DEFAULT, timeout: int = 10) -> int:
	"""Fetch the current `post_version` from an existing GitHub Release's `release-meta.json`."""
	url = f"https://github.com/{repo}/releases/download/{tag}/release-meta.json"
	req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
	try:
		with urllib.request.urlopen(req, timeout=timeout) as resp:
			data = json.loads(resp.read().decode("utf-8"))
			return max(0, int(data.get("post_version", 0)))
	except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
		return 0


def next_post_version(tag: str, repo: str = _REPO_DEFAULT) -> int:
	"""Return the next monotonic post-version integer (`1` if none exists yet)."""
	return fetch_remote_post_version(tag, repo=repo) + 1


def build_release_meta(
	*,
	addon_id: str,
	base_version: str,
	post_version: int,
	tag: str,
	asset_name: str,
	sha256: str = "",
	commit: str = "",
) -> dict[str, object]:
	post_int = max(1, int(post_version))
	post_str = format_post_version(post_int)
	return {
		"schema_version": 1,
		"addon_id": addon_id,
		"base_version": base_version,
		"post_version": post_int,
		"post_version_str": post_str,
		"full_version": f"{base_version}-{post_str}",
		"tag": tag,
		"asset": asset_name,
		"sha256": sha256,
		"commit": commit,
		"updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
	}


def sha256_file(path: Path) -> str:
	h = hashlib.sha256()
	with path.open("rb") as f:
		for chunk in iter(lambda: f.read(1024 * 1024), b""):
			h.update(chunk)
	return h.hexdigest()


def main() -> int:
	parser = argparse.ArgumentParser(description="Compute or write dynamic post-release metadata.")
	sub = parser.add_subparsers(dest="cmd", required=True)

	p_next = sub.add_parser("next-post", help="Print the next 4-digit post-version for a GitHub Release tag")
	p_next.add_argument("--tag", required=True)
	p_next.add_argument("--repo", default=_REPO_DEFAULT)

	p_write = sub.add_parser("write", help="Write release-meta.json for a packaged ZIP asset")
	p_write.add_argument("--addon-id", required=True)
	p_write.add_argument("--base-version", required=True)
	p_write.add_argument("--post-version", type=int, required=True)
	p_write.add_argument("--tag", required=True)
	p_write.add_argument("--asset", type=Path, required=True)
	p_write.add_argument("--out", type=Path, required=True)
	p_write.add_argument("--commit", default="")

	args = parser.parse_args()
	if args.cmd == "next-post":
		n = next_post_version(args.tag, repo=args.repo)
		print(format_post_version(n))
		return 0

	meta = build_release_meta(
		addon_id=args.addon_id,
		base_version=args.base_version,
		post_version=args.post_version,
		tag=args.tag,
		asset_name=args.asset.name,
		sha256=sha256_file(args.asset) if args.asset.is_file() else "",
		commit=args.commit,
	)
	args.out.parent.mkdir(parents=True, exist_ok=True)
	args.out.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
	print(f"Wrote {args.out} ({meta['full_version']})")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
