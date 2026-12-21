"""Scale-aware Auto-Texture, texture resize, Simple Painter handoff, and Ucupaint detection."""

from __future__ import annotations

import bpy
import numpy as np

from . import overlay
from . import scale_calc
from . import uv_ops


def detect_ucupaint_layers(mat) -> list[dict[str, object]]:
	"""Inspect a Blender material for an existing Ucupaint layer stack without modifying it."""
	if mat is None or not mat.use_nodes or mat.node_tree is None:
		return []
	layers: list[dict[str, object]] = []
	for node in mat.node_tree.nodes:
		if node.type != "GROUP" or node.node_tree is None:
			continue
		yp = getattr(node.node_tree, "yp", None)
		if yp is None or not getattr(yp, "is_ypaint_node", False):
			continue
		for idx, layer in enumerate(getattr(yp, "layers", ())):
			layers.append(
				{
					"index": idx,
					"name": getattr(layer, "name", f"Layer {idx + 1}"),
					"enabled": bool(getattr(layer, "enable", True)),
					"type": str(getattr(layer, "type", "IMAGE")),
				}
			)
	return layers


def _fill_image_pixels(image, fill_mode: str, base_color: tuple[float, float, float]) -> None:
	"""Fill a Blender image buffer using vectorized NumPy (instant even at 4096x4096)."""
	w, h = int(image.size[0]), int(image.size[1])
	pixels = np.empty((h, w, 4), dtype=np.float32)

	if fill_mode == "TEXEL_GRID":
		# Crisp calibrated checker + 4x4 subgrid so stretching is immediately visible.
		cell = max(16, w // 16)
		yy, xx = np.indices((h, w))
		checker = ((xx // cell) + (yy // cell)) % 2
		border = ((xx % cell) < 2) | ((yy % cell) < 2)

		pixels[..., 0] = np.where(checker == 0, 0.24, 0.34)
		pixels[..., 1] = np.where(checker == 0, 0.27, 0.37)
		pixels[..., 2] = np.where(checker == 0, 0.32, 0.43)
		pixels[border, 0] = 0.72
		pixels[border, 1] = 0.78
		pixels[border, 2] = 0.88
		pixels[..., 3] = 1.0
	else:
		# Clean neutral paint-ready clay base.
		pixels[..., 0] = float(base_color[0])
		pixels[..., 1] = float(base_color[1])
		pixels[..., 2] = float(base_color[2])
		pixels[..., 3] = 1.0

	image.pixels.foreach_set(pixels.ravel())
	image.update()
	try:
		image.pack()
	except Exception:
		pass


def _find_active_base_image(obj):
	if obj is None or obj.type != "MESH" or not obj.data.materials:
		return None
	mat = obj.active_material or obj.data.materials[0]
	if mat is None or not mat.use_nodes or mat.node_tree is None:
		return None
	# Prefer the active image texture node if selected.
	active_node = mat.node_tree.nodes.active
	if active_node is not None and active_node.type == "TEX_IMAGE" and active_node.image is not None:
		return active_node.image
	for node in mat.node_tree.nodes:
		if node.type == "TEX_IMAGE" and node.image is not None:
			return node.image
	return None


def run_auto_texture(
	context,
	obj,
	*,
	scale_mode: str = "AUTO",
	fill_mode: str = "NEUTRAL_CLAY",
	base_color: tuple[float, float, float] = (0.52, 0.54, 0.58),
):
	"""Create or update a clean Principled BSDF material with a scale-matched paint image."""
	if obj is None or obj.type != "MESH":
		raise ValueError("Select a mesh object first")

	height_m, area_m2 = scale_calc.compute_mesh_dimensions(obj)
	preset = scale_calc.resolve_scale(scale_mode, height_m, area_m2)

	mat_name = f"BT_{obj.name}_Mat"
	mat = obj.active_material
	if mat is None:
		mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(name=mat_name)
		if obj.data.materials:
			obj.data.materials[0] = mat
		else:
			obj.data.materials.append(mat)

	# Respect existing Ucupaint stacks instead of overwriting them.
	if detect_ucupaint_layers(mat):
		raise RuntimeError(
			"Active material already uses a Ucupaint layer stack; edit layers in Ucupaint or add a new material slot."
		)

	mat.use_nodes = True
	nt = mat.node_tree
	nodes = nt.nodes
	links = nt.links

	bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
	if bsdf is None:
		bsdf = nodes.new("ShaderNodeBsdfPrincipled")
		bsdf.location = (0, 0)
	output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
	if output is None:
		output = nodes.new("ShaderNodeOutputMaterial")
		output.location = (300, 0)
	if not output.inputs["Surface"].is_linked:
		links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

	img_name = f"BT_{obj.name}_BaseColor_{preset.resolution}"
	image = bpy.data.images.get(img_name)
	if image is None or image.size[0] != preset.resolution or image.size[1] != preset.resolution:
		image = bpy.data.images.new(
			name=img_name,
			width=preset.resolution,
			height=preset.resolution,
			alpha=True,
			float_buffer=False,
		)
	_fill_image_pixels(image, fill_mode, base_color)

	tex_node = next((n for n in nodes if n.type == "TEX_IMAGE" and n.name == "BT_BaseColor"), None)
	if tex_node is None:
		tex_node = nodes.new("ShaderNodeTexImage")
		tex_node.name = "BT_BaseColor"
		tex_node.label = "BetterTexture-ing Base Color"
		tex_node.location = (-340, 0)
	tex_node.image = image
	nodes.active = tex_node

	for link in list(bsdf.inputs["Base Color"].links):
		links.remove(link)
	links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])

	return preset, image


def prepare_mesh_for_painting(
	context,
	obj=None,
	*,
	scale_mode: str = "AUTO",
	fill_mode: str = "NEUTRAL_CLAY",
	enter_paint_mode: bool = True,
):
	"""One-shot bridge API: clean Auto-UV + Auto-Texture + overlap check + Texture Paint handoff."""
	target = obj or context.active_object
	if target is None or target.type != "MESH":
		raise ValueError("Select a mesh object to prepare for painting")

	props = getattr(context.scene, "better_texturing", None)
	seam_angle = props.seam_angle if props else 60.0
	keep_seams = props.keep_user_seams if props else True
	allow_udim = props.allow_udim if props else False
	base_color = tuple(props.base_color) if props else (0.52, 0.54, 0.58)

	preset, report = uv_ops.run_auto_uv(
		context,
		target,
		scale_mode=scale_mode,
		seam_angle=seam_angle,
		keep_existing_seams=keep_seams,
		allow_udim=allow_udim,
	)

	image = _find_active_base_image(target)
	mat = target.active_material
	if not (mat and detect_ucupaint_layers(mat)):
		preset, image = run_auto_texture(
			context,
			target,
			scale_mode=scale_mode,
			fill_mode=fill_mode,
			base_color=base_color,
		)

	if enter_paint_mode:
		context.view_layer.objects.active = target
		if target.mode != "TEXTURE_PAINT":
			bpy.ops.object.mode_set(mode="TEXTURE_PAINT")

	return {
		"preset": preset.label,
		"resolution": preset.resolution,
		"image_name": image.name if image else "",
		"overlaps": len(report.overlapping_polys),
		"flipped": len(report.inverted_polys),
	}


class BETTERTEX_OT_auto_texture(bpy.types.Operator):
	"""Create a clean Principled BSDF material and default paint-ready texture at the chosen scale."""

	bl_idname = "better_texturing.auto_texture"
	bl_label = "Clean Auto-Texture"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		props = context.scene.better_texturing
		try:
			preset, image = run_auto_texture(
				context,
				obj,
				scale_mode=props.scale_mode,
				fill_mode=props.fill_mode,
				base_color=tuple(props.base_color),
			)
		except Exception as exc:
			self.report({"ERROR"}, str(exc))
			return {"CANCELLED"}

		self.report({"INFO"}, f"Created {image.name} ({preset.label})")
		return {"FINISHED"}


class BETTERTEX_OT_resize_texture(bpy.types.Operator):
	"""Scale the active paint image up or down to the selected Low/Mid/High resolution."""

	bl_idname = "better_texturing.resize_texture"
	bl_label = "Resize Active Texture"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		image = _find_active_base_image(obj)
		if image is None:
			self.report({"ERROR"}, "No active image texture found on this object")
			return {"CANCELLED"}

		props = context.scene.better_texturing
		height_m, area_m2 = scale_calc.compute_mesh_dimensions(obj)
		preset = scale_calc.resolve_scale(props.scale_mode, height_m, area_m2)
		image.scale(preset.resolution, preset.resolution)
		image.update()
		self.report({"INFO"}, f"Resized {image.name} to {preset.resolution}x{preset.resolution}")
		return {"FINISHED"}


class BETTERTEX_OT_prepare_paint(bpy.types.Operator):
	"""Run Auto-UV + Auto-Texture, verify overlaps, and enter Texture Paint mode."""

	bl_idname = "better_texturing.prepare_paint"
	bl_label = "Prepare Mesh for Painting"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		props = context.scene.better_texturing
		try:
			result = prepare_mesh_for_painting(
				context,
				context.active_object,
				scale_mode=props.scale_mode,
				fill_mode=props.fill_mode,
				enter_paint_mode=True,
			)
		except Exception as exc:
			self.report({"ERROR"}, str(exc))
			return {"CANCELLED"}

		self.report(
			{"INFO"},
			f"Ready to paint ({result['preset']} · {result['overlaps']} overlaps)",
		)
		return {"FINISHED"}


CLASSES = (
	BETTERTEX_OT_auto_texture,
	BETTERTEX_OT_resize_texture,
	BETTERTEX_OT_prepare_paint,
)
