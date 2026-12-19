#!/usr/bin/env python3
"""Validate and package a full-source development build of the BetterCharacter extension."""

import ast
import json
import os
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.join(ROOT, "better_character")
DIST_DIR = os.path.join(ROOT, "dist")
CONFIG_PATH = os.path.join(ADDON_DIR, "native_release.json")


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
				source = fh.read()
			ast.parse(source, filename=fn)
			for lineno, line in enumerate(source.splitlines(), 1):
				indent = line[:len(line) - len(line.lstrip(" \t"))]
				if " " in indent and "\t" in indent:
					raise ValueError(f"Mixed tab/space indentation found in {fn}:{lineno}: {line!r}")
			count += 1
	return count


def build_zip():
	with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
		version = json.load(handle)["version"]
	os.makedirs(DIST_DIR, exist_ok=True)
	out_zip = os.path.join(DIST_DIR, f"better_character_v{version}-development.zip")
	with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
		for root, _, files in os.walk(ADDON_DIR):
			if "__pycache__" in root:
				continue
			for fn in sorted(files):
				if fn.endswith((".pyc", ".pyo")):
					continue
				full = os.path.join(root, fn)
				rel = os.path.relpath(full, ROOT)
				archive.write(full, rel)
	return out_zip, os.path.getsize(out_zip)


if __name__ == "__main__":
	n_files = validate_python_files(ADDON_DIR)
	out_zip, size = build_zip()
	print(f"OK: validated {n_files} Python files -> {out_zip} ({size:,} bytes)")
	print("Development package includes Python sources only; Studio is installed from its release when opened.")
