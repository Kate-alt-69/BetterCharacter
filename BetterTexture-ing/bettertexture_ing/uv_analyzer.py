"""Exact 2D UV overlap, inverted-face, and out-of-bounds analyzer.

Pure Python + NumPy core (zero Blender dependency in the math functions) so every
geometric check is fast on real meshes and fully unit-testable outside Blender.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import math
from typing import Iterable, Sequence

try:
	import numpy as np
except ImportError:  # pragma: no cover - Blender always ships NumPy
	np = None


_EPS = 1e-6


@dataclass
class UVTriangle:
	"""Single triangulated face with its 2D UV coordinates and optional 3D world corners."""

	poly_index: int
	uv: tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
	v3d: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]] | None = None


@dataclass
class UVAnalysisReport:
	"""Result of inspecting a UV map for overlaps, flipped faces, and bounds issues."""

	triangle_count: int = 0
	overlap_pair_count: int = 0
	overlapping_polys: set[int] = field(default_factory=set)
	inverted_polys: set[int] = field(default_factory=set)
	oob_polys: set[int] = field(default_factory=set)
	uv_area_total: float = 0.0
	# Line segments [(u0, v0), (u1, v1), ...] for SpaceImageEditor GPU LINES batch.
	overlap_lines_2d: list[tuple[float, float]] = field(default_factory=list)
	# Line segments [(x0, y0, z0), (x1, y1, z1), ...] for SpaceView3D GPU LINES batch.
	overlap_lines_3d: list[tuple[float, float, float]] = field(default_factory=list)
	inverted_lines_2d: list[tuple[float, float]] = field(default_factory=list)
	inverted_lines_3d: list[tuple[float, float, float]] = field(default_factory=list)

	@property
	def is_clean(self) -> bool:
		return not self.overlapping_polys and not self.inverted_polys and not self.oob_polys


def _signed_area_2d(
	a: tuple[float, float],
	b: tuple[float, float],
	c: tuple[float, float],
) -> float:
	return 0.5 * ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))


def _point_close(a: tuple[float, float], b: tuple[float, float], eps: float = 1e-5) -> bool:
	return abs(a[0] - b[0]) <= eps and abs(a[1] - b[1]) <= eps


def _segments_strictly_intersect(
	p1: tuple[float, float],
	p2: tuple[float, float],
	q1: tuple[float, float],
	q2: tuple[float, float],
) -> bool:
	"""Return True if open segments (p1, p2) and (q1, q2) cross strictly inside."""
	# Fast AABB rejection.
	if max(p1[0], p2[0]) <= min(q1[0], q2[0]) + _EPS:
		return False
	if max(q1[0], q2[0]) <= min(p1[0], p2[0]) + _EPS:
		return False
	if max(p1[1], p2[1]) <= min(q1[1], q2[1]) + _EPS:
		return False
	if max(q1[1], q2[1]) <= min(p1[1], p2[1]) + _EPS:
		return False

	# Ignore shared endpoints (adjacent UV faces legitimately touch at vertices/edges).
	if (
		_point_close(p1, q1)
		or _point_close(p1, q2)
		or _point_close(p2, q1)
		or _point_close(p2, q2)
	):
		return False

	def orient(a, b, c) -> float:
		return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

	o1 = orient(p1, p2, q1)
	o2 = orient(p1, p2, q2)
	o3 = orient(q1, q2, p1)
	o4 = orient(q1, q2, p2)

	return (o1 * o2 < -1e-10) and (o3 * o4 < -1e-10)


def _point_strictly_in_triangle(
	pt: tuple[float, float],
	tri: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> bool:
	"""Return True if `pt` lies strictly inside `tri` (not on its boundary)."""
	a, b, c = tri
	v0x, v0y = c[0] - a[0], c[1] - a[1]
	v1x, v1y = b[0] - a[0], b[1] - a[1]
	v2x, v2y = pt[0] - a[0], pt[1] - a[1]

	dot00 = v0x * v0x + v0y * v0y
	dot01 = v0x * v1x + v0y * v1y
	dot02 = v0x * v2x + v0y * v2y
	dot11 = v1x * v1x + v1y * v1y
	dot12 = v1x * v2x + v1y * v2y

	denom = dot00 * dot11 - dot01 * dot01
	if abs(denom) < 1e-12:
		return False
	inv = 1.0 / denom
	u = (dot11 * dot02 - dot01 * dot12) * inv
	v = (dot00 * dot12 - dot01 * dot02) * inv
	return u > 1e-4 and v > 1e-4 and (u + v) < (1.0 - 1e-4)


def triangles_overlap_2d(
	t1: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
	t2: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> bool:
	"""Return True if two 2D UV triangles overlap with non-zero interior area."""
	# 1. Any strict edge-edge crossing implies interior overlap.
	for i in range(3):
		p1, p2 = t1[i], t1[(i + 1) % 3]
		for j in range(3):
			q1, q2 = t2[j], t2[(j + 1) % 3]
			if _segments_strictly_intersect(p1, p2, q1, q2):
				return True

	# 2. One triangle's centroid or vertex strictly inside the other handles
	#    coincident / nested triangles (e.g., stacked mirrored UV islands).
	c1 = ((t1[0][0] + t1[1][0] + t1[2][0]) / 3.0, (t1[0][1] + t1[1][1] + t1[2][1]) / 3.0)
	c2 = ((t2[0][0] + t2[1][0] + t2[2][0]) / 3.0, (t2[0][1] + t2[1][1] + t2[2][1]) / 3.0)
	if _point_strictly_in_triangle(c1, t2) or _point_strictly_in_triangle(c2, t1):
		return True

	for p in t1:
		if _point_strictly_in_triangle(p, t2):
			return True
	for q in t2:
		if _point_strictly_in_triangle(q, t1):
			return True

	return False


def _append_tri_edges_2d(
	out: list[tuple[float, float]],
	tri: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> None:
	out.extend((tri[0], tri[1], tri[1], tri[2], tri[2], tri[0]))


def _append_tri_edges_3d(
	out: list[tuple[float, float, float]],
	v3d: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]] | None,
) -> None:
	if v3d is not None:
		out.extend((v3d[0], v3d[1], v3d[1], v3d[2], v3d[2], v3d[0]))


def analyze_uv_triangles(
	triangles: Sequence[UVTriangle],
	*,
	allow_udim: bool = False,
	grid_cells: int = 32,
	max_overlap_pairs: int = 20000,
) -> UVAnalysisReport:
	"""Analyze UV triangles for overlaps, inverted winding, and out-of-bounds coords."""
	report = UVAnalysisReport(triangle_count=len(triangles))
	if not triangles:
		return report

	# Build AABBs and classify inverted / OOB faces in one pass.
	aabbs: list[tuple[float, float, float, float]] = []
	grid: dict[tuple[int, int], list[int]] = defaultdict(list)
	cell_scale = float(max(4, grid_cells))

	for idx, tri in enumerate(triangles):
		u0, v0 = tri.uv[0]
		u1, v1 = tri.uv[1]
		u2, v2 = tri.uv[2]

		area = _signed_area_2d(tri.uv[0], tri.uv[1], tri.uv[2])
		report.uv_area_total += abs(area)
		if area < -1e-9:
			report.inverted_polys.add(tri.poly_index)
			_append_tri_edges_2d(report.inverted_lines_2d, tri.uv)
			_append_tri_edges_3d(report.inverted_lines_3d, tri.v3d)

		min_u = min(u0, u1, u2)
		max_u = max(u0, u1, u2)
		min_v = min(v0, v1, v2)
		max_v = max(v0, v1, v2)
		aabbs.append((min_u, min_v, max_u, max_v))

		if allow_udim:
			if min_u < -1e-4 or min_v < -1e-4 or max_u > 10.0 + 1e-4:
				report.oob_polys.add(tri.poly_index)
		else:
			if min_u < -1e-4 or min_v < -1e-4 or max_u > 1.0 + 1e-4 or max_v > 1.0 + 1e-4:
				report.oob_polys.add(tri.poly_index)

		# Skip degenerate zero-area triangles in overlap tests.
		if abs(area) < 1e-10:
			continue

		gx0 = int(math.floor(min_u * cell_scale))
		gx1 = int(math.floor(max_u * cell_scale))
		gy0 = int(math.floor(min_v * cell_scale))
		gy1 = int(math.floor(max_v * cell_scale))
		# Guard against pathological extreme UV coordinates blowing up grid buckets.
		if (gx1 - gx0) > 64 or (gy1 - gy0) > 64:
			gx0, gx1 = max(gx0, -32), min(gx1, 32)
			gy0, gy1 = max(gy0, -32), min(gy1, 32)

		for gx in range(gx0, gx1 + 1):
			for gy in range(gy0, gy1 + 1):
				grid[(gx, gy)].append(idx)

	# Broad-phase cell pairing + narrow-phase exact 2D triangle overlap.
	tested_pairs: set[tuple[int, int]] = set()
	overlapped_tri_indices: set[int] = set()

	for bucket in grid.values():
		n = len(bucket)
		if n < 2:
			continue
		for a_pos in range(n):
			i = bucket[a_pos]
			ti = triangles[i]
			ai_min_u, ai_min_v, ai_max_u, ai_max_v = aabbs[i]
			for b_pos in range(a_pos + 1, n):
				j = bucket[b_pos]
				tj = triangles[j]
				# Never flag two triangles from the same n-gon / quad polygon.
				if ti.poly_index == tj.poly_index:
					continue
				pair = (i, j) if i < j else (j, i)
				if pair in tested_pairs:
					continue
				tested_pairs.add(pair)

				aj_min_u, aj_min_v, aj_max_u, aj_max_v = aabbs[j]
				if (
					ai_max_u <= aj_min_u + _EPS
					or aj_max_u <= ai_min_u + _EPS
					or ai_max_v <= aj_min_v + _EPS
					or aj_max_v <= ai_min_v + _EPS
				):
					continue

				if triangles_overlap_2d(ti.uv, tj.uv):
					report.overlap_pair_count += 1
					report.overlapping_polys.add(ti.poly_index)
					report.overlapping_polys.add(tj.poly_index)
					overlapped_tri_indices.add(i)
					overlapped_tri_indices.add(j)
					if report.overlap_pair_count >= max_overlap_pairs:
						break
			if report.overlap_pair_count >= max_overlap_pairs:
				break
		if report.overlap_pair_count >= max_overlap_pairs:
			break

	# Emit clean non-duplicated edges for all overlapping triangles.
	for tri_idx in sorted(overlapped_tri_indices):
		tri = triangles[tri_idx]
		_append_tri_edges_2d(report.overlap_lines_2d, tri.uv)
		_append_tri_edges_3d(report.overlap_lines_3d, tri.v3d)

	return report


def extract_mesh_uv_triangles(obj) -> list[UVTriangle]:
	"""Extract triangulated UV + world-space 3D coordinates in both Object and Edit Mode."""
	if obj is None or obj.type != "MESH" or obj.data is None:
		return []

	mesh = obj.data
	mw = obj.matrix_world

	# In Edit Mode, mesh.uv_layers.active.data is empty (size 0); read from live BMesh instead.
	if getattr(obj, "mode", "OBJECT") == "EDIT":
		import bmesh

		bm = bmesh.from_edit_mesh(mesh)
		uv_layer = bm.loops.layers.uv.active
		if uv_layer is None:
			return []
		bm.faces.ensure_lookup_table()
		tris: list[UVTriangle] = []
		for face in bm.faces:
			loops = face.loops
			if len(loops) < 3:
				continue
			l0 = loops[0]
			uv0 = l0[uv_layer].uv
			v0 = mw @ l0.vert.co
			for i in range(1, len(loops) - 1):
				l1 = loops[i]
				l2 = loops[i + 1]
				uv1 = l1[uv_layer].uv
				uv2 = l2[uv_layer].uv
				v1 = mw @ l1.vert.co
				v2 = mw @ l2.vert.co
				tris.append(
					UVTriangle(
						poly_index=face.index,
						uv=((float(uv0.x), float(uv0.y)), (float(uv1.x), float(uv1.y)), (float(uv2.x), float(uv2.y))),
						v3d=((float(v0.x), float(v0.y), float(v0.z)), (float(v1.x), float(v1.y), float(v1.z)), (float(v2.x), float(v2.y), float(v2.z))),
					)
				)
		return tris

	uv_layer = mesh.uv_layers.active
	if uv_layer is None:
		return []

	uv_data = uv_layer.data
	uv_len = len(uv_data)
	if uv_len == 0:
		return []

	mesh.calc_loop_triangles()
	verts = mesh.vertices
	tris = []
	for lt in mesh.loop_triangles:
		l0, l1, l2 = lt.loops[0], lt.loops[1], lt.loops[2]
		if l0 >= uv_len or l1 >= uv_len or l2 >= uv_len:
			continue
		uv0 = uv_data[l0].uv
		uv1 = uv_data[l1].uv
		uv2 = uv_data[l2].uv

		v0 = mw @ verts[lt.vertices[0]].co
		v1 = mw @ verts[lt.vertices[1]].co
		v2 = mw @ verts[lt.vertices[2]].co

		tris.append(
			UVTriangle(
				poly_index=lt.polygon_index,
				uv=((float(uv0.x), float(uv0.y)), (float(uv1.x), float(uv1.y)), (float(uv2.x), float(uv2.y))),
				v3d=((float(v0.x), float(v0.y), float(v0.z)), (float(v1.x), float(v1.y), float(v1.z)), (float(v2.x), float(v2.y), float(v2.z))),
			)
		)
	return tris


def analyze_blender_object(obj, *, allow_udim: bool = False) -> UVAnalysisReport:
	"""Convenience wrapper: analyze the active UV layer of a Blender mesh object."""
	return analyze_uv_triangles(extract_mesh_uv_triangles(obj), allow_udim=allow_udim)
