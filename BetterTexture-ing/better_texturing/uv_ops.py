"""Clean Auto-UV, overlap repair, and practical UV editing operators."""

from __future__ import annotations

import math
import bmesh
import bpy

from . import overlay
from . import scale_calc


def _ensure_active_uv(mesh) -> None:
	if not mesh.uv_layers:
		mesh.uv_layers.new(name="UVMap")


def _mark_auto_seams(obj, angle_deg: float, keep_existing: bool) -> int:
	"""Mark clean UV seams along sharp edges and high-dihedral angles."""
	bm = bmesh.new()
	seams_marked = 0
	angle_rad = math.radians(max(10.0, min(170.0, angle_deg)))
	try:
		bm.from_mesh(obj.data)
		bm.edges.ensure_lookup_table()
		for edge in bm.edges:
			if not keep_existing:
				edge.seam = False
			if len(edge.link_faces) == 2:
				if not edge.smooth or edge.calc_face_angle(0.0) >= angle_rad:
					edge.seam = True
					seams_marked += 1
			elif len(edge.link_faces) == 1:
				edge.seam = True
		bm.to_mesh(obj.data)
	finally:
		bm.free()
	obj.data.update()
	return seams_marked


def _flip_inverted_uv_faces(obj) -> int:
	"""Flip any negative-winding UV faces horizontally around their centroid."""
	bm = bmesh.new()
	flipped = 0
	try:
		bm.from_mesh(obj.data)
		uv_layer = bm.loops.layers.uv.active
		if uv_layer is None:
			return 0
		for face in bm.faces:
			loops = face.loops
			if len(loops) < 3:
				continue
			# Shoelace signed area in UV space.
			area2 = 0.0
			for idx in range(len(loops)):
				u0, v0 = loops[idx][uv_layer].uv
				u1, v1 = loops[(idx + 1) % len(loops)][uv_layer].uv
				area2 += u0 * v1 - u1 * v0
			if area2 < -1e-9:
				cx = sum(loop[uv_layer].uv.x for loop in loops) / len(loops)
				for loop in loops:
					loop[uv_layer].uv.x = 2.0 * cx - loop[uv_layer].uv.x
				flipped += 1
		bm.to_mesh(obj.data)
	finally:
		bm.free()
	obj.data.update()
	return flipped


def run_auto_uv(
	context,
	obj,
	*,
	scale_mode: str = "AUTO",
	seam_angle: float = 60.0,
	keep_existing_seams: bool = True,
	allow_udim: bool = False,
):
	"""Execute scale-aware Auto-UV: seam mark, unwrap, equalize scale, and pixel-margin pack."""
	if obj is None or obj.type != "MESH":
		raise ValueError("Select a mesh object first")

	_ensure_active_uv(obj.data)
	height_m, area_m2 = scale_calc.compute_mesh_dimensions(obj)
	preset = scale_calc.resolve_scale(scale_mode, height_m, area_m2)

	prev_mode = obj.mode
	if prev_mode != "OBJECT":
		bpy.ops.object.mode_set(mode="OBJECT")

	_mark_auto_seams(obj, angle_deg=seam_angle, keep_existing=keep_existing_seams)

	bpy.context.view_layer.objects.active = obj
	bpy.ops.object.mode_set(mode="EDIT")
	bpy.ops.mesh.select_all(action="SELECT")
	bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=preset.uv_margin)
	bpy.ops.uv.average_islands_scale()
	bpy.ops.uv.pack_islands(rotate=True, margin=preset.uv_margin)
	bpy.ops.object.mode_set(mode="OBJECT")

	flipped = _flip_inverted_uv_faces(obj)
	if flipped > 0:
		bpy.ops.object.mode_set(mode="EDIT")
		bpy.ops.mesh.select_all(action="SELECT")
		bpy.ops.uv.pack_islands(rotate=True, margin=preset.uv_margin)
		bpy.ops.object.mode_set(mode="OBJECT")

	if prev_mode in {"EDIT", "TEXTURE_PAINT"}:
		bpy.ops.object.mode_set(mode=prev_mode)

	report = overlay.refresh(obj, allow_udim=allow_udim)
	return preset, report


class BETTERTEX_OT_auto_uv(bpy.types.Operator):
	"""Map UV coordinates cleanly onto Low, Mid, or High texture scale based on mesh size."""

	bl_idname = "better_texturing.auto_uv"
	bl_label = "Clean Auto-UV"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		props = context.scene.better_texturing
		try:
			preset, report = run_auto_uv(
				context,
				obj,
				scale_mode=props.scale_mode,
				seam_angle=props.seam_angle,
				keep_existing_seams=props.keep_user_seams,
				allow_udim=props.allow_udim,
			)
		except Exception as exc:
			self.report({"ERROR"}, str(exc))
			return {"CANCELLED"}

		self.report(
			{"INFO"},
			f"Auto-UV ({preset.label}, {preset.bleed_px}px margin): {len(report.overlapping_polys)} overlapping faces",
		)
		return {"FINISHED"}


class BETTERTEX_OT_fix_overlaps(bpy.types.Operator):
	"""Flip inverted UVs, equalize texel density, and repack islands with bleed-safe margin."""

	bl_idname = "better_texturing.fix_overlaps"
	bl_label = "Fix Overlaps & Repack"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		if obj is None or obj.type != "MESH":
			self.report({"ERROR"}, "Select a mesh object first")
			return {"CANCELLED"}

		props = context.scene.better_texturing
		_ensure_active_uv(obj.data)
		height_m, area_m2 = scale_calc.compute_mesh_dimensions(obj)
		preset = scale_calc.resolve_scale(props.scale_mode, height_m, area_m2)

		prev_mode = obj.mode
		if prev_mode != "OBJECT":
			bpy.ops.object.mode_set(mode="OBJECT")

		flipped = _flip_inverted_uv_faces(obj)

		bpy.ops.object.mode_set(mode="EDIT")
		bpy.ops.mesh.select_all(action="SELECT")
		bpy.ops.uv.average_islands_scale()
		bpy.ops.uv.pack_islands(rotate=True, margin=preset.uv_margin)
		bpy.ops.object.mode_set(mode="OBJECT")

		if prev_mode in {"EDIT", "TEXTURE_PAINT"}:
			bpy.ops.object.mode_set(mode=prev_mode)

		report = overlay.refresh(obj, allow_udim=props.allow_udim)
		self.report(
			{"INFO"},
			f"Repacked ({preset.label}, flipped {flipped}): {len(report.overlapping_polys)} overlaps left",
		)
		return {"FINISHED"}


class BETTERTEX_OT_select_problems(bpy.types.Operator):
	"""Switch to Edit Mode with only overlapping, inverted, or out-of-bounds UV faces selected."""

	bl_idname = "better_texturing.select_problems"
	bl_label = "Select Problem Faces"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		if obj is None or obj.type != "MESH":
			self.report({"ERROR"}, "Select a mesh object first")
			return {"CANCELLED"}

		props = context.scene.better_texturing
		if obj.mode != "OBJECT":
			bpy.ops.object.mode_set(mode="OBJECT")

		report = overlay.refresh(obj, allow_udim=props.allow_udim)
		problem_polys = report.overlapping_polys | report.inverted_polys | report.oob_polys

		mesh = obj.data
		for poly in mesh.polygons:
			poly.select = poly.index in problem_polys
		mesh.update()

		bpy.ops.object.mode_set(mode="EDIT")
		bpy.ops.mesh.select_mode(type="FACE")

		if not problem_polys:
			self.report({"INFO"}, "UV map is clean — 0 problem faces found")
		else:
			self.report({"INFO"}, f"Selected {len(problem_polys)} problem faces")
		return {"FINISHED"}


class BETTERTEX_OT_equalize_texels(bpy.types.Operator):
	"""Normalize UV island scale so all faces share uniform texel density."""

	bl_idname = "better_texturing.equalize_texels"
	bl_label = "Equalize Texel Density"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		if obj is None or obj.type != "MESH":
			self.report({"ERROR"}, "Select a mesh object first")
			return {"CANCELLED"}

		props = context.scene.better_texturing
		_ensure_active_uv(obj.data)
		prev_mode = obj.mode
		if prev_mode != "EDIT":
			bpy.ops.object.mode_set(mode="EDIT")
		bpy.ops.mesh.select_all(action="SELECT")
		bpy.ops.uv.average_islands_scale()
		if prev_mode != "EDIT":
			bpy.ops.object.mode_set(mode=prev_mode)

		overlay.refresh(obj, allow_udim=props.allow_udim)
		self.report({"INFO"}, "Equalized UV island texel density")
		return {"FINISHED"}


class BETTERTEX_OT_straighten_uv(bpy.types.Operator):
	"""Align selected UV edges or islands cleanly to the nearest UV axis."""

	bl_idname = "better_texturing.straighten_uv"
	bl_label = "Straighten Selected UVs"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		if obj is None or obj.type != "MESH":
			self.report({"ERROR"}, "Select a mesh object first")
			return {"CANCELLED"}
		if obj.mode != "EDIT":
			self.report({"WARNING"}, "Switch to Edit Mode and select UV faces or edges first")
			return {"CANCELLED"}

		try:
			bpy.ops.uv.align(axis="ALIGN_AUTO")
		except Exception:
			bpy.ops.uv.align_rotation(method="AUTO")

		overlay.refresh(obj, allow_udim=context.scene.better_texturing.allow_udim)
		self.report({"INFO"}, "Aligned selected UVs")
		return {"FINISHED"}


class BETTERTEX_OT_toggle_overlay(bpy.types.Operator):
	"""Toggle live red UV overlap lines in the UV Editor and 3D Viewport."""

	bl_idname = "better_texturing.toggle_overlay"
	bl_label = "Toggle Overlap Lines"
	bl_options = {"REGISTER"}

	def execute(self, context):
		props = context.scene.better_texturing
		if overlay.is_enabled():
			overlay.disable()
			self.report({"INFO"}, "UV overlap lines hidden")
		else:
			report = overlay.enable(context.active_object, allow_udim=props.allow_udim)
			self.report(
				{"INFO"},
				f"UV overlap lines ON ({len(report.overlapping_polys)} overlapping, {len(report.inverted_polys)} flipped)",
			)
		return {"FINISHED"}


class BETTERTEX_OT_refresh_overlay(bpy.types.Operator):
	"""Re-scan the active mesh UV map and update overlap line counts."""

	bl_idname = "better_texturing.refresh_overlay"
	bl_label = "Scan UV Overlaps"
	bl_options = {"REGISTER"}

	def execute(self, context):
		props = context.scene.better_texturing
		report = overlay.refresh(context.active_object, allow_udim=props.allow_udim)
		self.report(
			{"INFO"},
			f"Scanned {report.triangle_count} UV tris: {len(report.overlapping_polys)} overlap, "
			f"{len(report.inverted_polys)} flipped, {len(report.oob_polys)} out-of-bounds",
		)
		return {"FINISHED"}


CLASSES = (
	BETTERTEX_OT_auto_uv,
	BETTERTEX_OT_fix_overlaps,
	BETTERTEX_OT_select_problems,
	BETTERTEX_OT_equalize_texels,
	BETTERTEX_OT_straighten_uv,
	BETTERTEX_OT_toggle_overlay,
	BETTERTEX_OT_refresh_overlay,
)
