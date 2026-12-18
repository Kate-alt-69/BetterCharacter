#!/usr/bin/env python3
"""Validate and package BetterCharacter into a Blender 4.2+ Extension zip."""

import ast
import os
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.join(ROOT, "better_character")
DIST_DIR = os.path.join(ROOT, "dist")
OUT_ZIP = os.path.join(DIST_DIR, "better_character_v0.1-beta.zip")


def validate_python_files(directory):
	count = 0
	for root, _, files in os.walk(directory):
		if "__pycache__" in root:
			continue
		for fn in sorted(files):
			if not fn.endswith(".py"):
				continue
			path = os.path.join(root, fn)
			with open(path, "r", encoding="utf-8") as fh:
				text = fh.read()
			ast.parse(text, filename=fn)
			for lineno, line in enumerate(text.splitlines(), 1):
				if line.startswith(" ") and not line.lstrip().startswith("*"):
					raise ValueError(f"Space indentation found in {fn}:{lineno}: {line!r}")
			count += 1
	return count


def build_zip():
	os.makedirs(DIST_DIR, exist_ok=True)
	with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
		for root, _, files in os.walk(ADDON_DIR):
			if "__pycache__" in root:
				continue
			for fn in sorted(files):
				if fn.endswith((".pyc", ".pyo")):
					continue
				full = os.path.join(root, fn)
				rel = os.path.relpath(full, ROOT)
				zf.write(full, rel)
	return os.path.getsize(OUT_ZIP)


if __name__ == "__main__":
	n_files = validate_python_files(ADDON_DIR)
	size = build_zip()
	print(f"OK: validated {n_files} Python files -> {OUT_ZIP} ({size:,} bytes)")
