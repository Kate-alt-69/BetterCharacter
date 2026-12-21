"""Blender UI panels integrated directly into the existing UV Editor and 3D Viewport."""

from __future__ import annotations

import bpy

from . import overlay
from . import scale_calc
from . import texture_ops
from . import uv_ops


class BetterTexturingSettings(bpy.types.PropertyGroup):
	"""Scene-level settings for BetterTexture-ing Auto-UV, Auto-Texture, and Overlays."""

	scale_mode: bpy.props.EnumProperty(
		name="Texture Scale",
		description="Pick texture scale automatically from mesh height/area, or force a tier",
		items=[
			("AUTO", "Auto (By Size)", "Automatically pick Low, Mid, or High from mesh height & area"),
			("LOW_512", "Low (512)", "512x512 · small props / retro / low-poly"),
			("LOW", "Low (1024)", "1024x1024 · compact props & accessories"),
			("MID", "Mid (2048)", "2048x2048 · standard characters & hero props"),
			("HIGH", "High (4096)", "4096x4096 · large meshes & close-up hero assets"),
		],
		default="AUTO",
	)

	fill_mode: bpy.props.EnumProperty(
		name="Default Fill",
		description="Starter texture fill created by Clean Auto-Texture",
		items=[
			("NEUTRAL_CLAY", "Neutral Clay", "Clean mid-tone paint-ready base"),
			("TEXEL_GRID", "Texel Grid", "Calibrated checker grid to verify zero UV stretching"),
		],
		default="NEUTRAL_CLAY",
	)

	base_color: bpy.props.FloatVectorProperty(
		name="Base Color",
		subtype="COLOR",
		size=3,
		min=0.0,
		max=1.0,
		default=(0.52, 0.54, 0.58),
		description="Starter color for Neutral Clay auto-texture",
	)

	seam_angle: bpy.props.FloatProperty(
		name="Seam Angle",
		description="Auto-seam angle threshold in degrees for Clean Auto-UV",
		default=60.0,
		min=15.0,
		max=160.0,
		subtype="ANGLE",
	)

	keep_user_seams: bpy.props.BoolProperty(
		name="Keep Existing Seams",
		description="Preserve manually marked UV seams when running Clean Auto-UV",
		default=True,
	)

	allow_udim: bpy.props.BoolProperty(
		name="UDIM-Safe Bounds",
		description="Treat UDIM tiles (1001+) as valid when checking out-of-bounds UVs",
		default=False,
	)


def _draw_panel_body(layout, context) -> None:
	"""Shared UI body rendered in both the UV Editor and 3D Viewport N-panels."""
	props = context.scene.better_texturing
	obj = context.active_object
	is_mesh = obj is not None and obj.type == "MESH"

	# 1. Live UV Overlap & Health Diagnostics
	box_diag = layout.box()
	row_hdr = box_diag.row(align=True)
	row_hdr.label(text="UV Overlap Lines", icon="UV")
	row_hdr.operator(
		uv_ops.BETTERTEX_OT_toggle_overlay.bl_idname,
		text="ON" if overlay.is_enabled() else "OFF",
		depress=overlay.is_enabled(),
		icon="HIDE_OFF" if overlay.is_enabled() else "HIDE_ON",
	)
	row_hdr.operator(uv_ops.BETTERTEX_OT_refresh_overlay.bl_idname, text="", icon="FILE_REFRESH")

	report = overlay.get_report()
	if not is_mesh:
		box_diag.label(text="Select a mesh object", icon="INFO")
	elif report.triangle_count == 0:
		box_diag.label(text="Click Scan or Auto-UV to inspect UVs", icon="INFO")
	elif report.is_clean:
		box_diag.label(text=f"Clean ({report.triangle_count} UV tris · 0 overlaps)", icon="CHECKMARK")
	else:
		col_err = box_diag.column(align=True)
		if report.overlapping_polys:
			col_err.label(
				text=f"Overlaps: {len(report.overlapping_polys)} faces ({report.overlap_pair_count} pairs)",
				icon="ERROR",
			)
		if report.inverted_polys:
			col_err.label(text=f"Flipped UVs: {len(report.inverted_polys)} faces", icon="ARROW_LEFTRIGHT")
		if report.oob_polys:
			col_err.label(text=f"Out of 0..1 Bounds: {len(report.oob_polys)} faces", icon="FULLSCREEN_ENTER")

	# 2. Scale-Aware Auto-UV & UV Editing Tools
	box_uv = layout.box()
	box_uv.label(text="Auto-UV & UV Tools", icon="UV_DATA")
	col_uv = box_uv.column(align=True)
	col_uv.use_property_split = True
	col_uv.use_property_decorate = False
	col_uv.prop(props, "scale_mode", text="Scale")

	if is_mesh and props.scale_mode == "AUTO":
		dims = obj.dimensions
		approx_h = max(float(dims.z), max(float(dims.x), float(dims.y)) * 0.5)
		preview = scale_calc.resolve_scale("AUTO", approx_h, approx_h * approx_h)
		box_uv.label(text=f"Auto target: {preview.label} ({preview.bleed_px}px margin)", icon="DRIVER_DISTANCE")

	row_opts = box_uv.row(align=True)
	row_opts.prop(props, "keep_user_seams", toggle=True)
	row_opts.prop(props, "allow_udim", toggle=True)

	row_auto = box_uv.row(align=True)
	row_auto.scale_y = 1.25
	row_auto.enabled = is_mesh
	row_auto.operator(uv_ops.BETTERTEX_OT_auto_uv.bl_idname, text="Clean Auto-UV", icon="MOD_UVPROJECT")

	col_tools = box_uv.column(align=True)
	col_tools.enabled = is_mesh
	col_tools.operator(uv_ops.BETTERTEX_OT_fix_overlaps.bl_idname, icon="BRUSH_DATA")
	row_t2 = col_tools.row(align=True)
	row_t2.operator(uv_ops.BETTERTEX_OT_select_problems.bl_idname, text="Select Problems", icon="RESTRICT_SELECT_OFF")
	row_t2.operator(uv_ops.BETTERTEX_OT_equalize_texels.bl_idname, text="Equalize", icon="UV_ISLANDSEL")
	col_tools.operator(uv_ops.BETTERTEX_OT_straighten_uv.bl_idname, icon="ALIGN_FLUSH")

	# 3. Clean Auto-Texture & Simple Painter Handoff
	box_tex = layout.box()
	box_tex.label(text="Auto-Texture & Paint", icon="TEXTURE")
	col_tx = box_tex.column(align=True)
	col_tx.use_property_split = True
	col_tx.use_property_decorate = False
	col_tx.prop(props, "fill_mode", text="Starter Fill")
	if props.fill_mode == "NEUTRAL_CLAY":
		col_tx.prop(props, "base_color", text="Base Color")

	col_btns = box_tex.column(align=True)
	col_btns.enabled = is_mesh
	row_tx = col_btns.row(align=True)
	row_tx.operator(texture_ops.BETTERTEX_OT_auto_texture.bl_idname, text="Auto-Texture", icon="IMAGE_DATA")
	row_tx.operator(texture_ops.BETTERTEX_OT_resize_texture.bl_idname, text="Resize", icon="FULLSCREEN_EXIT")

	row_paint = col_btns.row()
	row_paint.scale_y = 1.3
	row_paint.operator(texture_ops.BETTERTEX_OT_prepare_paint.bl_idname, icon="TPAINT_HLT")

	# 4. Ucupaint Read-Only Compatibility Status (when detected on active material)
	if is_mesh and obj.active_material is not None:
		ucu_layers = texture_ops.detect_ucupaint_layers(obj.active_material)
		if ucu_layers:
			box_ucu = layout.box()
			box_ucu.label(text=f"Ucupaint Linked ({len(ucu_layers)} layers)", icon="NODE_COMPOSITING")
			for layer in ucu_layers[:6]:
				icon = "HIDE_OFF" if layer["enabled"] else "HIDE_ON"
				box_ucu.label(text=f"{layer['name']} ({layer['type']})", icon=icon)


class BETTERTEX_PT_uv_editor(bpy.types.Panel):
	"""BetterTexture-ing tools inside Blender's existing UV / Image Editor sidebar."""

	bl_label = "BetterTexture-ing"
	bl_idname = "BETTERTEX_PT_uv_editor"
	bl_space_type = "IMAGE_EDITOR"
	bl_region_type = "UI"
	bl_category = "BetterTexture-ing"

	def draw(self, context):
		_draw_panel_body(self.layout, context)


class BETTERTEX_PT_view3d(bpy.types.Panel):
	"""BetterTexture-ing tools inside Blender's existing 3D Viewport sidebar."""

	bl_label = "BetterTexture-ing"
	bl_idname = "BETTERTEX_PT_view3d"
	bl_space_type = "VIEW_3D"
	bl_region_type = "UI"
	bl_category = "BetterTexture-ing"

	def draw(self, context):
		_draw_panel_body(self.layout, context)


CLASSES = (
	BetterTexturingSettings,
	BETTERTEX_PT_uv_editor,
	BETTERTEX_PT_view3d,
)
