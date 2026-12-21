"""Unit tests for BetterTexture-ing UV analyzer, scale calculator, packager, and auto-updater."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


BT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BT_ROOT.parent


def _load_module(name: str, path: Path):
	spec = importlib.util.spec_from_file_location(name, path)
	mod = importlib.util.module_from_spec(spec)
	sys.modules[name] = mod
	spec.loader.exec_module(mod)
	return mod


scale_calc = _load_module("bt_scale_calc", BT_ROOT / "bettertexture_ing" / "scale_calc.py")
uv_analyzer = _load_module("bt_uv_analyzer", BT_ROOT / "bettertexture_ing" / "uv_analyzer.py")
sys.modules["bettertexture_ing"] = type(sys)("bettertexture_ing")
sys.modules["bettertexture_ing.uv_analyzer"] = uv_analyzer
uv_raster = _load_module("bettertexture_ing.uv_raster", BT_ROOT / "bettertexture_ing" / "uv_raster.py")
bt_build = _load_module("bt_build", BT_ROOT / "build.py")
texturing_bridge = _load_module("bc_texturing_bridge", REPO_ROOT / "better_character" / "texturing_bridge.py")
release_meta_tool = _load_module("bc_release_meta", REPO_ROOT / "native" / "tools" / "release_meta.py")
bt_updater = _load_module("bt_auto_updater", BT_ROOT / "bettertexture_ing" / "auto_updater.py")
bc_updater = _load_module("bc_auto_updater", REPO_ROOT / "better_character" / "auto_updater.py")


class ScaleCalcTests(unittest.TestCase):
	def test_auto_scale_maps_small_mid_and_large_meshes(self):
		self.assertEqual(scale_calc.resolve_scale("AUTO", 0.2, 0.05).resolution, 512)
		self.assertEqual(scale_calc.resolve_scale("AUTO", 0.8, 0.6).resolution, 1024)
		self.assertEqual(scale_calc.resolve_scale("AUTO", 1.8, 2.2).resolution, 2048)
		self.assertEqual(scale_calc.resolve_scale("AUTO", 3.2, 9.0).resolution, 4096)

	def test_explicit_tier_and_uv_margin(self):
		preset = scale_calc.resolve_scale("MID", 0.1, 0.01)
		self.assertEqual(preset.resolution, 2048)
		self.assertAlmostEqual(preset.uv_margin, 8.0 / 2048.0, places=6)


class UVAnalyzerTests(unittest.TestCase):
	def test_clean_adjacent_quad_has_zero_overlaps(self):
		t1 = uv_analyzer.UVTriangle(0, ((0.0, 0.0), (0.5, 0.0), (0.5, 0.5)))
		t2 = uv_analyzer.UVTriangle(1, ((0.0, 0.0), (0.5, 0.5), (0.0, 0.5)))
		report = uv_analyzer.analyze_uv_triangles([t1, t2])
		self.assertTrue(report.is_clean)
		self.assertEqual(report.overlap_pair_count, 0)
		self.assertEqual(len(report.overlap_lines_2d), 0)

	def test_overlapping_triangles_emit_2d_and_3d_lines(self):
		t1 = uv_analyzer.UVTriangle(
			0,
			((0.1, 0.1), (0.6, 0.1), (0.35, 0.6)),
			((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.5, 1.0, 0.0)),
		)
		t2 = uv_analyzer.UVTriangle(
			1,
			((0.2, 0.2), (0.7, 0.2), (0.45, 0.7)),
			((0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (0.5, 1.0, 1.0)),
		)
		report = uv_analyzer.analyze_uv_triangles([t1, t2])
		self.assertFalse(report.is_clean)
		self.assertEqual(report.overlap_pair_count, 1)
		self.assertEqual(report.overlapping_polys, {0, 1})
		self.assertEqual(len(report.overlap_lines_2d), 12)
		self.assertEqual(len(report.overlap_lines_3d), 12)

	def test_detects_inverted_and_oob_faces_with_udim_option(self):
		flipped_udim = uv_analyzer.UVTriangle(5, ((1.1, 0.1), (1.3, 0.5), (1.6, 0.1)))
		r_strict = uv_analyzer.analyze_uv_triangles([flipped_udim], allow_udim=False)
		self.assertEqual(r_strict.inverted_polys, {5})
		self.assertEqual(r_strict.oob_polys, {5})

		r_udim = uv_analyzer.analyze_uv_triangles([flipped_udim], allow_udim=True)
		self.assertEqual(r_udim.inverted_polys, {5})
		self.assertEqual(r_udim.oob_polys, set())


class PackagingAndDiskInstallTests(unittest.TestCase):
	def test_standalone_build_and_version_agnostic_disk_validation(self):
		with tempfile.TemporaryDirectory() as tmp:
			out = Path(tmp)
			zip_path, checksum = bt_build.package_addon(out, post_version=4, commit="deadbeef")
			self.assertTrue(zip_path.is_file())
			self.assertTrue(checksum.is_file())
			version, prefix = texturing_bridge.validate_texturing_zip(zip_path)
			self.assertEqual(version, "0.1.0")
			self.assertEqual(prefix, "bettertexture_ing/")

			# Verify embedded release_meta.json and sidecar release-meta.json carry 0.1.0-0004
			with zipfile.ZipFile(zip_path, "r") as zf:
				embedded = json.loads(zf.read("bettertexture_ing/release_meta.json").decode("utf-8"))
			self.assertEqual(embedded["full_version"], "0.1.0-0004")
			self.assertEqual(embedded["post_version"], 4)
			self.assertEqual(embedded["commit"], "deadbeef")

			sidecar = json.loads((out / "release-meta.json").read_text(encoding="utf-8"))
			self.assertEqual(sidecar["full_version"], "0.1.0-0004")
			self.assertEqual(sidecar["sha256"], hashlib.sha256(zip_path.read_bytes()).hexdigest())

			alt_zip = out / "BetterTexture-ing-9.4.2-custom.zip"
			with zipfile.ZipFile(alt_zip, "w") as zf:
				zf.writestr(
					"bettertexture_ing/blender_manifest.toml",
					'schema_version = "1.0.0"\nid = "bettertexture_ing"\nversion = "9.4.2"\ntype = "add-on"\n',
				)
				zf.writestr("bettertexture_ing/__init__.py", "VERSION = '9.4.2'\n")
			alt_ver, _ = texturing_bridge.validate_texturing_zip(alt_zip)
			self.assertEqual(alt_ver, "9.4.2")

			bad_zip = out / "bad.zip"
			with zipfile.ZipFile(bad_zip, "w") as zf:
				zf.writestr("../evil.py", "print('nope')")
			with self.assertRaises(texturing_bridge.TexturingInstallError):
				texturing_bridge.validate_texturing_zip(bad_zip)


class PostReleaseAndAutoUpdaterTests(unittest.TestCase):
	def test_dynamic_post_version_comparison_and_formatting(self):
		self.assertEqual(release_meta_tool.format_post_version(1), "0001")
		self.assertEqual(release_meta_tool.format_post_version(12), "0012")
		v1 = {"addon_id": "bettertexture_ing", "base_version": "0.1.0", "post_version": 1}
		v2 = {"addon_id": "bettertexture_ing", "base_version": "0.1.0", "post_version": 2}
		v_next = {"addon_id": "bettertexture_ing", "base_version": "0.2.0", "post_version": 1}
		wrong_id = {"addon_id": "better_character", "base_version": "0.1.0", "post_version": 9}

		self.assertTrue(release_meta_tool.is_newer_release(v1, v2))
		self.assertFalse(release_meta_tool.is_newer_release(v2, v1))
		self.assertTrue(release_meta_tool.is_newer_release(v2, v_next))

		self.assertTrue(bt_updater.is_newer_post_release(v1, v2))
		self.assertFalse(bt_updater.is_newer_post_release(v1, wrong_id))
		self.assertTrue(bc_updater.is_newer_post_release(
			{"addon_id": "better_character", "base_version": "0.1.0", "post_version": 1},
			wrong_id,
		))

	def test_local_meta_fallback_reads_manifest_as_post_0001(self):
		bt_local = bt_updater.read_local_release_meta(BT_ROOT / "bettertexture_ing")
		self.assertEqual(bt_local["full_version"], "0.1.0-0001")
		self.assertEqual(bt_local["tag"], "bt-v0.1.0")

		bc_local = bc_updater.read_local_release_meta(REPO_ROOT / "better_character")
		self.assertEqual(bc_local["full_version"], "0.1.0-0001")
		self.assertEqual(bc_local["tag"], "v0.1.0-complete")


class UVRasterTests(unittest.TestCase):
	def test_rasterize_uv_template_draws_island_borders_and_keeps_bg_transparent(self):
		t1 = uv_analyzer.UVTriangle(0, ((0.1, 0.1), (0.5, 0.1), (0.5, 0.5)))
		t2 = uv_analyzer.UVTriangle(1, ((0.1, 0.1), (0.5, 0.5), (0.1, 0.5)))
		buf = uv_raster.rasterize_uv_template([t1, t2], resolution=128)
		self.assertEqual(buf.shape, (128, 128, 4))
		self.assertEqual(float(buf[120, 120, 3]), 0.0)
		self.assertGreater(float(buf[38, 38, 3]), 0.1)
		self.assertGreater(float(buf[13, 38, 3]), 0.9)


if __name__ == "__main__":
	unittest.main()
