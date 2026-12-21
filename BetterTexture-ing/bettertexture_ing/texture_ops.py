"""Blank-canvas Auto-Texture, non-destructive Surface Look shaders, resize, and Ucupaint detection."""

from __future__ import annotations

import bpy
from bpy_extras.io_utils import ExportHelper
import numpy as np

from . import scale_calc
from . import uv_analyzer
from . import uv_ops
from . import uv_raster


SURFACE_LOOKS = ("BLANK", "CLAY", "PAPER", "METALLIC", "DOODLE")
_BT_SHADER_TAG = "BT_SHADER_NODE"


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
		# Clean flat blank canvas color (zero noise, zero baked shading).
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
	active_node = mat.node_tree.nodes.active
	if active_node is not None and active_node.type == "TEX_IMAGE" and active_node.image is not None:
		return active_node.image
	bt_node = mat.node_tree.nodes.get("BT_BaseColor")
	if bt_node is not None and bt_node.type == "TEX_IMAGE" and bt_node.image is not None:
		return bt_node.image
	for node in mat.node_tree.nodes:
		if node.type == "TEX_IMAGE" and node.image is not None:
			return node.image
	return None


def _set_input_if_exists(node, name: str, value) -> None:
	sock = node.inputs.get(name)
	if sock is not None:
		sock.default_value = value


def _clear_bt_shader_nodes(nt) -> None:
	"""Remove only BetterTexture-ing managed shader nodes, preserving the BaseColor image node."""
	for node in list(nt.nodes):
		if node.get(_BT_SHADER_TAG):
			nt.nodes.remove(node)


def apply_surface_look(obj, look: str) -> str:
	"""Rebuild ONLY the display shader for `look` without touching a single pixel of the PNG.

	Supported looks:
	- BLANK: Flat unlit 1:1 blank canvas (zero specular, zero metallic, zero triangle shading lines)
	- CLAY: Soft matte sculpted clay
	- PAPER: Matte fibrous paper with subtle procedural grain bump
	- METALLIC: Clean brushed/polished metal shader
	- DOODLE: Stepped 2-band cel/toon ink-shaded look
	"""
	if obj is None or obj.type != "MESH":
		raise ValueError("Select a mesh object first")

	mat = obj.active_material
	if mat is None or not mat.use_nodes or mat.node_tree is None:
		raise ValueError("Run Clean Auto-Texture first to create a canvas material")
	if detect_ucupaint_layers(mat):
		raise RuntimeError("Active material uses Ucupaint; edit its shader inside Ucupaint")

	nt = mat.node_tree
	nodes = nt.nodes
	links = nt.links

	tex_node = nodes.get("BT_BaseColor") or next((n for n in nodes if n.type == "TEX_IMAGE"), None)
	if tex_node is None:
		raise ValueError("No Image Texture node found on active material")

	output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
	if output is None:
		output = nodes.new("ShaderNodeOutputMaterial")
		output.location = (520, 0)

	# Remove old BetterTexture-ing display nodes and unlink any stale shader from Output Surface.
	_clear_bt_shader_nodes(nt)
	for link in list(output.inputs["Surface"].links):
		links.remove(link)

	mode = (look or "BLANK").upper()
	if mode not in SURFACE_LOOKS:
		mode = "BLANK"

	def _tag(node):
		node[_BT_SHADER_TAG] = True
		return node

	# If the non-destructive UV-Shape Guide overlay is active, mix it cleanly over BaseColor.
	color_socket = tex_node.outputs["Color"]
	guide_img_name = mat.get("bt_uv_guide_image", "")
	if mat.get("bt_uv_guide_enabled", False) and guide_img_name:
		guide_img = bpy.data.images.get(guide_img_name)
		if guide_img is not None:
			guide_tex = _tag(nodes.new("ShaderNodeTexImage"))
			guide_tex.name = "BT_UVGuide_Tex"
			guide_tex.label = "UV-Shape Guide (Non-Destructive)"
			guide_tex.location = (-340, -280)
			guide_tex.image = guide_img

			guide_mix = _tag(nodes.new("ShaderNodeMix"))
			guide_mix.data_type = "RGBA"
			guide_mix.blend_type = "MIX"
			guide_mix.name = "BT_UVGuide_Mix"
			guide_mix.location = (-40, 40)
			links.new(guide_tex.outputs["Alpha"], guide_mix.inputs["Factor"])
			links.new(tex_node.outputs["Color"], guide_mix.inputs["A"])
			links.new(guide_tex.outputs["Color"], guide_mix.inputs["B"])
			color_socket = guide_mix.outputs["Result"]

	if mode == "BLANK":
		# Pure unlit flat canvas: shows exact painted PNG pixels with zero lighting/specular artifacts.
		emit = _tag(nodes.new("ShaderNodeEmission"))
		emit.name = "BT_Look_Blank"
		emit.location = (180, 0)
		emit.inputs["Strength"].default_value = 1.0
		links.new(color_socket, emit.inputs["Color"])
		links.new(emit.outputs["Emission"], output.inputs["Surface"])

	elif mode == "CLAY":
		bsdf = _tag(nodes.new("ShaderNodeBsdfPrincipled"))
		bsdf.name = "BT_Look_Clay"
		bsdf.location = (180, 0)
		_set_input_if_exists(bsdf, "Metallic", 0.0)
		_set_input_if_exists(bsdf, "Roughness", 0.86)
		_set_input_if_exists(bsdf, "Specular IOR Level", 0.14)
		_set_input_if_exists(bsdf, "Coat Weight", 0.0)
		links.new(color_socket, bsdf.inputs["Base Color"])
		links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

	elif mode == "PAPER":
		bsdf = _tag(nodes.new("ShaderNodeBsdfPrincipled"))
		bsdf.name = "BT_Look_Paper"
		bsdf.location = (220, 0)
		_set_input_if_exists(bsdf, "Metallic", 0.0)
		_set_input_if_exists(bsdf, "Roughness", 0.95)
		_set_input_if_exists(bsdf, "Specular IOR Level", 0.06)

		tex_coord = _tag(nodes.new("ShaderNodeTexCoord"))
		tex_coord.location = (-420, -240)
		noise = _tag(nodes.new("ShaderNodeTexNoise"))
		noise.location = (-200, -240)
		_set_input_if_exists(noise, "Scale", 160.0)
		_set_input_if_exists(noise, "Detail", 8.0)
		_set_input_if_exists(noise, "Roughness", 0.72)

		bump = _tag(nodes.new("ShaderNodeBump"))
		bump.location = (20, -240)
		_set_input_if_exists(bump, "Strength", 0.14)
		_set_input_if_exists(bump, "Distance", 0.004)

		links.new(tex_coord.outputs["UV"], noise.inputs["Vector"])
		links.new(noise.outputs["Fac"], bump.inputs["Height"])
		links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
		links.new(color_socket, bsdf.inputs["Base Color"])
		links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

	elif mode == "METALLIC":
		bsdf = _tag(nodes.new("ShaderNodeBsdfPrincipled"))
		bsdf.name = "BT_Look_Metallic"
		bsdf.location = (180, 0)
		_set_input_if_exists(bsdf, "Metallic", 0.92)
		_set_input_if_exists(bsdf, "Roughness", 0.24)
		_set_input_if_exists(bsdf, "Specular IOR Level", 0.65)
		links.new(color_socket, bsdf.inputs["Base Color"])
		links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

	elif mode == "DOODLE":
		# Crisp 2-band cel/toon shader: preserves painted PNG color while adding flat doodle shading.
		diffuse = _tag(nodes.new("ShaderNodeBsdfDiffuse"))
		diffuse.location = (-160, -180)
		diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)

		s2rgb = _tag(nodes.new("ShaderNodeShaderToRGB"))
		s2rgb.location = (20, -180)

		ramp = _tag(nodes.new("ShaderNodeValToRGB"))
		ramp.location = (180, -180)
		ramp.color_ramp.interpolation = "CONSTANT"
		ramp.color_ramp.elements[0].position = 0.0
		ramp.color_ramp.elements[0].color = (0.62, 0.62, 0.68, 1.0)
		ramp.color_ramp.elements[1].position = 0.42
		ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)

		mix = _tag(nodes.new("ShaderNodeMix"))
		mix.data_type = "RGBA"
		mix.blend_type = "MULTIPLY"
		mix.location = (360, 0)
		mix.inputs["Factor"].default_value = 1.0

		emit = _tag(nodes.new("ShaderNodeEmission"))
		emit.location = (360, -160)
		emit.inputs["Strength"].default_value = 1.0

		links.new(diffuse.outputs["BSDF"], s2rgb.inputs["Shader"])
		links.new(s2rgb.outputs["Color"], ramp.inputs["Fac"])
		links.new(color_socket, mix.inputs["A"])
		links.new(ramp.outputs["Color"], mix.inputs["B"])
		links.new(mix.outputs["Result"], emit.inputs["Color"])
		links.new(emit.outputs["Emission"], output.inputs["Surface"])

	nodes.active = tex_node
	mat["bt_surface_look"] = mode
	return mode


def run_auto_texture(
	context,
	obj,
	*,
	scale_mode: str = "AUTO",
	fill_mode: str = "BLANK_CANVAS",
	base_color: tuple[float, float, float] = (0.92, 0.92, 0.92),
	surface_look: str = "BLANK",
):
	"""Create a clean blank-canvas material + image at the resolved scale (zero stray shader props)."""
	if obj is None or obj.type != "MESH":
		raise ValueError("Select a mesh object first")

	height_m, area_m2 = scale_calc.compute_mesh_dimensions(obj)
	preset = scale_calc.resolve_scale(scale_mode, height_m, area_m2)

	# Respect existing Ucupaint stacks instead of overwriting them.
	if obj.active_material is not None and detect_ucupaint_layers(obj.active_material):
		raise RuntimeError(
			"Active material already uses a Ucupaint layer stack; edit layers in Ucupaint or add a new material slot."
		)

	# Create or reuse a dedicated clean BT material so old metallic/normal shaders never bleed through.
	mat_name = f"BT_{obj.name}_Canvas"
	mat = bpy.data.materials.get(mat_name)
	if mat is None:
		mat = bpy.data.materials.new(name=mat_name)

	if obj.data.materials:
		obj.data.materials[obj.active_material_index] = mat
	else:
		obj.data.materials.append(mat)

	mat.use_nodes = True
	nt = mat.node_tree
	nt.nodes.clear()

	output = nt.nodes.new("ShaderNodeOutputMaterial")
	output.location = (520, 0)

	img_name = f"BT_{obj.name}_Canvas_{preset.resolution}"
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

	tex_node = nt.nodes.new("ShaderNodeTexImage")
	tex_node.name = "BT_BaseColor"
	tex_node.label = "BetterTexture-ing Canvas"
	tex_node.location = (-340, 0)
	tex_node.image = image
	nt.nodes.active = tex_node

	apply_surface_look(obj, surface_look)
	return preset, image


def prepare_mesh_for_painting(
	context,
	obj=None,
	*,
	scale_mode: str = "AUTO",
	fill_mode: str = "BLANK_CANVAS",
	enter_paint_mode: bool = True,
):
	"""One-shot bridge API: clean Auto-UV + Blank Canvas Auto-Texture + Texture Paint handoff."""
	target = obj or context.active_object
	if target is None or target.type != "MESH":
		raise ValueError("Select a mesh object to prepare for painting")

	props = getattr(context.scene, "bettertexture_ing", None)
	seam_angle = props.seam_angle if props else 60.0
	keep_seams = props.keep_user_seams if props else True
	allow_udim = props.allow_udim if props else False
	base_color = tuple(props.base_color) if props else (0.92, 0.92, 0.92)
	surface_look = props.surface_look if props else "BLANK"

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
			surface_look=surface_look,
		)

	# Set paint bleed margin so brush strokes never leave hairline cracks along UV seams.
	img_paint = getattr(getattr(context.scene, "tool_settings", None), "image_paint", None)
	if img_paint is not None and hasattr(img_paint, "seam_bleed"):
		img_paint.seam_bleed = max(4, preset.bleed_px // 2)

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
	"""Create a clean blank-canvas texture with zero stray material properties."""

	bl_idname = "bettertexture_ing.auto_texture"
	bl_label = "Clean Auto-Texture"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		props = context.scene.bettertexture_ing
		try:
			preset, image = run_auto_texture(
				context,
				obj,
				scale_mode=props.scale_mode,
				fill_mode=props.fill_mode,
				base_color=tuple(props.base_color),
				surface_look=props.surface_look,
			)
		except Exception as exc:
			self.report({"ERROR"}, str(exc))
			return {"CANCELLED"}

		self.report({"INFO"}, f"Created blank canvas {image.name} ({preset.label})")
		return {"FINISHED"}


class BETTERTEX_OT_apply_surface_look(bpy.types.Operator):
	"""Apply a non-destructive shader look (Blank Canvas, Clay, Paper, Metallic, Doodle) without touching PNG pixels."""

	bl_idname = "bettertexture_ing.apply_surface_look"
	bl_label = "Apply Surface Look"
	bl_options = {"REGISTER", "UNDO"}

	look: bpy.props.StringProperty(default="")

	def execute(self, context):
		obj = context.active_object
		props = context.scene.bettertexture_ing
		chosen = self.look or props.surface_look
		try:
			applied = apply_surface_look(obj, chosen)
		except Exception as exc:
			self.report({"ERROR"}, str(exc))
			return {"CANCELLED"}

		if self.look and self.look != props.surface_look:
			props.surface_look = applied
		self.report({"INFO"}, f"Surface look set to {applied.title()} (PNG untouched)")
		return {"FINISHED"}


class BETTERTEX_OT_resize_texture(bpy.types.Operator):
	"""Scale the active paint image up or down to the selected Low/Mid/High resolution."""

	bl_idname = "bettertexture_ing.resize_texture"
	bl_label = "Resize Active Texture"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		image = _find_active_base_image(obj)
		if image is None:
			self.report({"ERROR"}, "No active image texture found on this object")
			return {"CANCELLED"}

		props = context.scene.bettertexture_ing
		height_m, area_m2 = scale_calc.compute_mesh_dimensions(obj)
		preset = scale_calc.resolve_scale(props.scale_mode, height_m, area_m2)
		image.scale(preset.resolution, preset.resolution)
		image.update()
		self.report({"INFO"}, f"Resized {image.name} to {preset.resolution}x{preset.resolution}")
		return {"FINISHED"}


class BETTERTEX_OT_prepare_paint(bpy.types.Operator):
	"""Run Auto-UV + Blank Canvas Auto-Texture, verify overlaps, and enter Texture Paint mode."""

	bl_idname = "bettertexture_ing.prepare_paint"
	bl_label = "Prepare Mesh for Painting"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		props = context.scene.bettertexture_ing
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



def is_uv_guide_enabled(obj) -> bool:
	if obj is None or obj.type != "MESH" or obj.active_material is None:
		return False
	return bool(obj.active_material.get("bt_uv_guide_enabled", False))


def build_uv_guide_image(obj, resolution: int, *, fill_islands: bool = True, draw_vertices: bool = True):
	"""Rasterize the active mesh's 2D unfolded UV-Shape template into a Blender Image."""
	tris = uv_analyzer.extract_mesh_uv_triangles(obj)
	if not tris:
		raise ValueError("Object has no UV map — run Clean Auto-UV first")
	buf = uv_raster.rasterize_uv_template(
		tris,
		resolution=resolution,
		fill_islands=fill_islands,
		draw_vertices=draw_vertices,
	)
	img_name = f"BT_{obj.name}_UVGuide_{resolution}"
	image = bpy.data.images.get(img_name)
	if image is None or image.size[0] != resolution or image.size[1] != resolution:
		image = bpy.data.images.new(name=img_name, width=resolution, height=resolution, alpha=True)
	image.pixels.foreach_set(buf.ravel())
	image.update()
	try:
		image.pack()
	except Exception:
		pass
	return image


class BETTERTEX_OT_toggle_uv_guide(bpy.types.Operator):
	"""Toggle a non-destructive Blockbench-style 2D unfolded UV-Shape overlay on the texture."""

	bl_idname = "bettertexture_ing.toggle_uv_guide"
	bl_label = "UV-Shape Guide"
	bl_options = {"REGISTER", "UNDO"}

	def execute(self, context):
		obj = context.active_object
		if obj is None or obj.type != "MESH":
			self.report({"ERROR"}, "Select a mesh object first")
			return {"CANCELLED"}
		if obj.active_material is None:
			self.report({"ERROR"}, "Run Blank Auto-Texture first")
			return {"CANCELLED"}

		mat = obj.active_material
		props = context.scene.bettertexture_ing
		next_state = not bool(mat.get("bt_uv_guide_enabled", False))

		try:
			if next_state:
				base_img = _find_active_base_image(obj)
				if base_img is not None and base_img.size[0] >= 64:
					res = int(base_img.size[0])
				else:
					h_m, a_m2 = scale_calc.compute_mesh_dimensions(obj)
					res = scale_calc.resolve_scale(props.scale_mode, h_m, a_m2).resolution
				guide_img = build_uv_guide_image(obj, res)
				mat["bt_uv_guide_image"] = guide_img.name
			mat["bt_uv_guide_enabled"] = next_state
			apply_surface_look(obj, props.surface_look)
		except Exception as exc:
			self.report({"ERROR"}, str(exc))
			return {"CANCELLED"}

		self.report({"INFO"}, f"UV-Shape Guide {'ON (non-destructive)' if next_state else 'OFF'}")
		return {"FINISHED"}


class BETTERTEX_OT_export_uv_shapes(bpy.types.Operator, ExportHelper):
	"""Export a transparent 2D unfolded UV-Shape Template PNG (edges, faces, vertices, island borders)."""

	bl_idname = "bettertexture_ing.export_uv_shapes"
	bl_label = "Export UV-Shape PNG"
	bl_options = {"REGISTER"}

	filename_ext = ".png"
	filter_glob: bpy.props.StringProperty(default="*.png", options={"HIDDEN"})

	def execute(self, context):
		obj = context.active_object
		if obj is None or obj.type != "MESH":
			self.report({"ERROR"}, "Select a mesh object first")
			return {"CANCELLED"}

		props = context.scene.bettertexture_ing
		base_img = _find_active_base_image(obj)
		if base_img is not None and base_img.size[0] >= 64:
			res = int(base_img.size[0])
		else:
			h_m, a_m2 = scale_calc.compute_mesh_dimensions(obj)
			res = scale_calc.resolve_scale(props.scale_mode, h_m, a_m2).resolution

		try:
			guide_img = build_uv_guide_image(obj, res)
			guide_img.filepath_raw = self.filepath
			guide_img.file_format = "PNG"
			guide_img.save()
		except Exception as exc:
			self.report({"ERROR"}, f"Could not export UV-Shape PNG: {exc}")
			return {"CANCELLED"}

		self.report({"INFO"}, f"Exported {res}x{res} UV-Shape PNG to {self.filepath}")
		return {"FINISHED"}


CLASSES = (
	BETTERTEX_OT_auto_texture,
	BETTERTEX_OT_apply_surface_look,
	BETTERTEX_OT_resize_texture,
	BETTERTEX_OT_toggle_uv_guide,
	BETTERTEX_OT_export_uv_shapes,
	BETTERTEX_OT_prepare_paint,
)
