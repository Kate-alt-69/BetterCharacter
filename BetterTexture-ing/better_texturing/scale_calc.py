"""Scale-aware texture resolution and UV margin calculator for BetterTexture-ing.

Computes Low / Mid / High texture scale from a mesh's physical height and 3D surface
area in meters, plus pixel-exact UV pack margins so mipmaps never bleed across islands.
"""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class ScalePreset:
	"""Resolved texture resolution, target texel density, and pixel bleed margin."""

	tier: str
	label: str
	resolution: int
	target_px_per_meter: float
	bleed_px: int

	@property
	def uv_margin(self) -> float:
		"""Normalized UV space island margin corresponding to `bleed_px` pixels."""
		return float(self.bleed_px) / float(self.resolution)


PRESETS: dict[str, ScalePreset] = {
	"LOW_512": ScalePreset("LOW_512", "Low (512)", 512, 256.0, 6),
	"LOW": ScalePreset("LOW", "Low (1024)", 1024, 512.0, 8),
	"MID": ScalePreset("MID", "Mid (2048)", 2048, 1024.0, 8),
	"HIGH": ScalePreset("HIGH", "High (4096)", 4096, 2048.0, 12),
}


def resolve_scale(
	mode: str,
	height_m: float,
	surface_area_m2: float,
) -> ScalePreset:
	"""Pick Low / Mid / High scale either explicitly or from physical mesh dimensions.

	Auto-detection combines bounding height and 3D surface area so small props get
	compact Low-Scale maps, standard characters get Mid-Scale (2048), and large or
	high-area hero meshes get High-Scale (4096).
	"""
	key = (mode or "AUTO").upper()
	if key in PRESETS:
		return PRESETS[key]

	height = max(0.0, float(height_m))
	area = max(0.0, float(surface_area_m2))
	# Equivalent side length of the unwrapped surface in meters.
	area_span = math.sqrt(area) if area > 0.0 else 0.0
	metric = max(height, area_span)

	if metric < 0.35:
		return PRESETS["LOW_512"]
	if metric < 1.10:
		return PRESETS["LOW"]
	if metric < 2.60:
		return PRESETS["MID"]
	return PRESETS["HIGH"]


def estimate_texel_density(
	uv_area: float,
	surface_area_m2: float,
	resolution: int,
) -> float:
	"""Return average texel density in pixels per meter for the given UV/3D areas."""
	if surface_area_m2 <= 1e-9 or uv_area <= 1e-12 or resolution <= 0:
		return 0.0
	return math.sqrt(uv_area / surface_area_m2) * float(resolution)


def compute_mesh_dimensions(obj) -> tuple[float, float]:
	"""Measure world-space bounding height (meters) and total 3D surface area (m^2)."""
	import bmesh

	if obj is None or obj.type != "MESH" or obj.data is None:
		return 0.0, 0.0

	dims = obj.dimensions
	height_m = float(max(dims.z, max(dims.x, dims.y) * 0.5))

	bm = bmesh.new()
	try:
		bm.from_mesh(obj.data)
		bm.transform(obj.matrix_world)
		area_m2 = float(sum(face.calc_area() for face in bm.faces))
	finally:
		bm.free()

	return height_m, area_m2
