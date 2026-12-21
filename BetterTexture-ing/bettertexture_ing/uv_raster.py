"""Pure Python + NumPy 2D UV-Shape Template rasterizer (Blockbench-style unfolded mesh overlay).

Generates crisp transparent RGBA overlays showing every UV island's unfolded 2D face fills,
interior edges, bold outer island boundaries, and vertex points at any texture resolution.
"""

from __future__ import annotations

from collections import Counter
from typing import Sequence

import numpy as np

from .uv_analyzer import UVTriangle


def _quantize_uv(pt: tuple[float, float], scale: int = 10000) -> tuple[int, int]:
	return (int(round(pt[0] * scale)), int(round(pt[1] * scale)))


def _draw_line(
	buf: np.ndarray,
	x0: int,
	y0: int,
	x1: int,
	y1: int,
	color: tuple[float, float, float, float],
	thickness: int = 1,
) -> None:
	"""Draw an anti-aliased-free crisp pixel line with optional thickness into an HxWx4 RGBA buffer."""
	h, w, _ = buf.shape
	dx = x1 - x0
	dy = y1 - y0
	steps = max(abs(dx), abs(dy))
	if steps == 0:
		if 0 <= x0 < w and 0 <= y0 < h:
			buf[y0, x0] = color
		return

	t = np.linspace(0.0, 1.0, steps + 1, dtype=np.float32)
	xs = np.rint(x0 + dx * t).astype(np.int32)
	ys = np.rint(y0 + dy * t).astype(np.int32)

	r = max(0, thickness // 2)
	for ox in range(-r, r + 1):
		for oy in range(-r, r + 1):
			px = xs + ox
			py = ys + oy
			mask = (px >= 0) & (px < w) & (py >= 0) & (py < h)
			if np.any(mask):
				buf[py[mask], px[mask]] = color


def _fill_triangle(
	buf: np.ndarray,
	p0: tuple[float, float],
	p1: tuple[float, float],
	p2: tuple[float, float],
	color: tuple[float, float, float, float],
) -> None:
	"""Rasterize a translucent 2D UV triangle fill into `buf` using vectorized NumPy barycentrics."""
	h, w, _ = buf.shape
	x0, y0 = p0
	x1, y1 = p1
	x2, y2 = p2

	min_x = max(0, int(np.floor(min(x0, x1, x2))))
	max_x = min(w - 1, int(np.ceil(max(x0, x1, x2))))
	min_y = max(0, int(np.floor(min(y0, y1, y2))))
	max_y = min(h - 1, int(np.ceil(max(y0, y1, y2))))
	if min_x > max_x or min_y > max_y:
		return

	denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
	if abs(denom) < 1e-6:
		return
	inv_d = 1.0 / denom

	yy, xx = np.mgrid[min_y : max_y + 1, min_x : max_x + 1]
	cx = xx.astype(np.float32) + 0.5
	cy = yy.astype(np.float32) + 0.5

	w0 = ((y1 - y2) * (cx - x2) + (x2 - x1) * (cy - y2)) * inv_d
	w1 = ((y2 - y0) * (cx - x2) + (x0 - x2) * (cy - y2)) * inv_d
	w2 = 1.0 - w0 - w1
	inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
	if np.any(inside):
		sub = buf[min_y : max_y + 1, min_x : max_x + 1]
		sub[inside] = color


def rasterize_uv_template(
	triangles: Sequence[UVTriangle],
	resolution: int = 1024,
	*,
	fill_islands: bool = True,
	draw_vertices: bool = True,
) -> np.ndarray:
	"""Rasterize an unfolded 2D UV-Shape Template into a `(H, W, 4)` float32 RGBA array.

	- Outer UV island borders are drawn bold in crisp cyan/white.
	- Interior mesh edges are drawn thinner so faces stay readable without visual noise.
	- Vertex points are marked cleanly at UV corners.
	"""
	res = max(64, int(resolution))
	buf = np.zeros((res, res, 4), dtype=np.float32)
	if not triangles:
		return buf

	fill_rgba = (0.28, 0.56, 0.92, 0.16)
	inner_edge_rgba = (0.82, 0.88, 0.96, 0.48)
	border_edge_rgba = (0.18, 0.92, 1.0, 0.95)
	vert_rgba = (1.0, 0.95, 0.35, 0.95)

	# Count undirected quantized UV edges so island boundary edges (count == 1) stand out bold.
	edge_counts: Counter[tuple[tuple[int, int], tuple[int, int]]] = Counter()
	edge_coords: dict[
		tuple[tuple[int, int], tuple[int, int]],
		tuple[tuple[float, float], tuple[float, float]],
	] = {}
	vert_pixels: set[tuple[int, int]] = set()

	scale = float(res - 1)
	for tri in triangles:
		p0 = (tri.uv[0][0] * scale, tri.uv[0][1] * scale)
		p1 = (tri.uv[1][0] * scale, tri.uv[1][1] * scale)
		p2 = (tri.uv[2][0] * scale, tri.uv[2][1] * scale)

		if fill_islands:
			_fill_triangle(buf, p0, p1, p2, fill_rgba)

		pts = (tri.uv[0], tri.uv[1], tri.uv[2])
		pxs = (p0, p1, p2)
		for i in range(3):
			qa = _quantize_uv(pts[i])
			qb = _quantize_uv(pts[(i + 1) % 3])
			key = (qa, qb) if qa <= qb else (qb, qa)
			edge_counts[key] += 1
			if key not in edge_coords:
				edge_coords[key] = (pxs[i], pxs[(i + 1) % 3])
			vert_pixels.add((int(round(pxs[i][0])), int(round(pxs[i][1]))))

	border_thick = 3 if res >= 2048 else 2
	inner_thick = 1

	# Pass 1: subtle interior face edges.
	for key, count in edge_counts.items():
		if count > 1:
			a, b = edge_coords[key]
			_draw_line(
				buf,
				int(round(a[0])),
				int(round(a[1])),
				int(round(b[0])),
				int(round(b[1])),
				inner_edge_rgba,
				thickness=inner_thick,
			)

	# Pass 2: bold outer island silhouette boundaries.
	for key, count in edge_counts.items():
		if count == 1:
			a, b = edge_coords[key]
			_draw_line(
				buf,
				int(round(a[0])),
				int(round(a[1])),
				int(round(b[0])),
				int(round(b[1])),
				border_edge_rgba,
				thickness=border_thick,
			)

	# Pass 3: crisp vertex points.
	if draw_vertices:
		vr = 2 if res >= 2048 else 1
		for vx, vy in vert_pixels:
			x0, x1 = max(0, vx - vr), min(res, vx + vr + 1)
			y0, y1 = max(0, vy - vr), min(res, vy + vr + 1)
			if x0 < x1 and y0 < y1:
				buf[y0:y1, x0:x1] = vert_rgba

	return buf
