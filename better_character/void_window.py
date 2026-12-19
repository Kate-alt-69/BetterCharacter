# BetterCharacter — 4-Stage Dedicated Floating Character Stage Window.
# Stage 1 (FRONT):     "Is this the Front?" + Rotate 90° / Flip 180° + Half centerline.
# Stage 2 (BODY):      Clean Body-only 5-Pointer placement with fixed floating-window picking,
#                      hover highlight, Volume-Centered dragging, and Live Mirror X.
# Stage 3 (HANDS):     Dedicated Finger & Toe attachment stage anchored to confirmed Wrists/Ankles.
# Stage 4 (POST_EDIT): Live native Edit Bones / Test Pose / Reset Pose / Re-Bind Weights inside the Stage.

import math
import blf
import bpy
import gpu
from bpy_extras.view3d_utils import (
	location_3d_to_region_2d,
	region_2d_to_origin_3d,
	region_2d_to_vector_3d,
)
from gpu_extras.batch import batch_for_shader
from mathutils import Euler, Vector

from . import pattern_engine as pat
from . import rig_builder as builder

# 5-Pointer Color Palette
_COL_LINE = (0.98, 0.85, 0.24, 0.92)     # Front Half Centerline
_COL_ROOT = (1.00, 0.84, 0.22, 1.00)     # Gold Diamond
_COL_CORE = (0.94, 0.96, 1.00, 1.00)     # White
_COL_LEFT = (0.26, 0.80, 1.00, 1.00)     # Cyan
_COL_RIGHT = (1.00, 0.56, 0.24, 1.00)    # Orange
_COL_EXTRA = (0.76, 0.44, 1.00, 1.00)    # Purple (Extra/Tentacles)
_COL_END = (0.24, 0.96, 0.56, 1.00)      # Bright Green Ring (End-Joint / Tip)
_COL_POLE = (1.00, 0.92, 0.28, 0.92)     # Yellow Bend-Direction Chevron
_COL_SEL = (1.00, 1.00, 1.00, 1.00)
_COL_HOVER = (1.00, 0.95, 0.55, 0.95)
_COL_BONE = (0.82, 0.89, 0.98, 0.82)
_COL_BONE_SEL = (1.00, 0.94, 0.45, 0.98)

_ACTIVE_STAGE = None
_ORIG_HEADER_DRAW = None


def is_stage_window(window):
	return _ACTIVE_STAGE is not None and window is not None and window == _ACTIVE_STAGE._void_win


def _add_btn(layout, action_id, text, icon='NONE', depress=False):
	op = layout.operator(BETTERCHAR_OT_stage_action.bl_idname, text=text, icon=icon, depress=depress)
	op.action = action_id


def draw_native_stage_header(layout, context):
	"""Draw a 100% native Blender bottom header bar tailored to the current Stage (1..4)."""
	stage = _ACTIVE_STAGE
	if stage is None:
		return

	st = stage._stage

	if st == "FRONT":
		layout.label(text=f"1/4 · Is this the Front? ({int(stage._facing_yaw)}°)", icon='ORIENTATION_VIEW')
		layout.separator_spacer()
		row = layout.row(align=True)
		_add_btn(row, "ROT90", "Rotate 90°", icon='LOOP_FORWARDS')
		_add_btn(row, "FLIP180", "Flip 180°", icon='ARROW_LEFTRIGHT')
		layout.separator_spacer()
		row_r = layout.row(align=True)
		_add_btn(row_r, "CANCEL", "Cancel", icon='X')
		_add_btn(row_r, "NEXT_BODY", "Yes, Next: Body", icon='FORWARD', depress=True)

	elif st == "BODY":
		layout.label(text="2/4 · Body Joints", icon='ARMATURE_DATA')
		layout.separator_spacer()
		row = layout.row(align=True)
		_add_btn(row, "MIRROR", "Mirror X", icon='MOD_MIRROR', depress=stage._mirror_x)
		_add_btn(row, "XRAY", "X-Ray", icon='XRAY', depress=stage._xray_on)
		_add_btn(row, "RECENTER", "Recenter", icon='PIVOT_MEDIAN')
		_add_btn(row, "SAVE_PAT", "Save Pattern", icon='FILE_TICK')
		layout.separator_spacer()
		row_r = layout.row(align=True)
		_add_btn(row_r, "BACK_FRONT", "Back", icon='BACK')
		if stage._wants_hands_stage():
			_add_btn(row_r, "NEXT_HANDS", "Next: Fingers/Toes", icon='FORWARD', depress=True)
		else:
			_add_btn(row_r, "BUILD_POST", "Build & Post-Edit", icon='CHECKMARK', depress=True)

	elif st == "HANDS":
		layout.label(text="3/4 · Fingers & Toes", icon='VIEW_PAN')
		layout.separator_spacer()
		row = layout.row(align=True)
		_add_btn(row, "MIRROR", "Mirror X", icon='MOD_MIRROR', depress=stage._mirror_x)
		_add_btn(row, "XRAY", "X-Ray", icon='XRAY', depress=stage._xray_on)
		_add_btn(row, "FRAME_HAND", "Focus Hand", icon='ZOOM_IN')
		_add_btn(row, "FRAME_FOOT", "Focus Foot", icon='ZOOM_IN')
		_add_btn(row, "FRAME_BODY", "Full Body", icon='VIEWZOOM')
		layout.separator_spacer()
		row_r = layout.row(align=True)
		_add_btn(row_r, "BACK_BODY", "Back", icon='BACK')
		_add_btn(row_r, "BUILD_POST", "Build & Post-Edit", icon='CHECKMARK', depress=True)

	elif st == "POST_EDIT":
		mode = context.mode
		layout.label(text="4/4 · Post-Edit Rig", icon='OUTLINER_OB_ARMATURE')
		layout.separator_spacer()
		row = layout.row(align=True)
		_add_btn(row, "MODE_EDIT", "Edit Bones", icon='EDITMODE_HLT', depress=(mode == 'EDIT_ARMATURE'))
		_add_btn(row, "MODE_POSE", "Test Pose", icon='POSE_HLT', depress=(mode == 'POSE'))
		_add_btn(row, "RESET_POSE", "Reset Pose", icon='LOOP_BACK')
		_add_btn(row, "REBIND", "Re-Bind Weights", icon='MOD_ARMATURE')
		layout.separator_spacer()
		row_r = layout.row(align=True)
		_add_btn(row_r, "BACK_POINTERS", "Redo Pointers", icon='BACK')
		_add_btn(row_r, "FINISH", "Finish", icon='CHECKMARK', depress=True)


def _wrapped_header_draw(self, context):
	if is_stage_window(context.window):
		draw_native_stage_header(self.layout, context)
		return
	if _ORIG_HEADER_DRAW is not None:
		_ORIG_HEADER_DRAW(self, context)


def install_header_hook():
	global _ORIG_HEADER_DRAW
	if _ORIG_HEADER_DRAW is None:
		_ORIG_HEADER_DRAW = bpy.types.VIEW3D_HT_header.draw
		bpy.types.VIEW3D_HT_header.draw = _wrapped_header_draw


def uninstall_header_hook():
	global _ORIG_HEADER_DRAW
	if _ORIG_HEADER_DRAW is not None:
		bpy.types.VIEW3D_HT_header.draw = _ORIG_HEADER_DRAW
		_ORIG_HEADER_DRAW = None


def _pointer_color(p):
	ptype = p["type"]
	if ptype == "ROOT":
		return _COL_ROOT
	if ptype == "END":
		return _COL_END
	if ptype == "CORE":
		return _COL_CORE
	side = p["side"]
	if side == "L":
		return _COL_LEFT
	if side == "R":
		return _COL_RIGHT
	return _COL_EXTRA


def _draw_circle_2d(shader, cx, cy, r, color, segs=16):
	verts = [(cx, cy)]
	for i in range(segs + 1):
		a = (2.0 * math.pi * i) / segs
		verts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
	indices = [(0, i, i + 1) for i in range(1, segs + 1)]
	batch = batch_for_shader(shader, 'TRIS', {"pos": verts}, indices=indices)
	shader.bind()
	shader.uniform_float("color", color)
	batch.draw(shader)


def _draw_diamond_2d(shader, cx, cy, r, color):
	verts = ((cx, cy + r), (cx + r, cy), (cx, cy - r), (cx - r, cy))
	batch = batch_for_shader(shader, 'TRIS', {"pos": verts}, indices=((0, 1, 2), (0, 2, 3)))
	shader.bind()
	shader.uniform_float("color", color)
	batch.draw(shader)


def _draw_ring_2d(shader, cx, cy, r, color, segs=18):
	verts = []
	for i in range(segs):
		a0 = (2.0 * math.pi * i) / segs
		a1 = (2.0 * math.pi * (i + 1)) / segs
		verts.append((cx + math.cos(a0) * r, cy + math.sin(a0) * r))
		verts.append((cx + math.cos(a1) * r, cy + math.sin(a1) * r))
	gpu.state.line_width_set(2.0)
	batch = batch_for_shader(shader, 'LINES', {"pos": verts})
	shader.bind()
	shader.uniform_float("color", color)
	batch.draw(shader)
	gpu.state.line_width_set(1.0)


def _draw_text(x, y, text, size=12, color=(0.94, 0.96, 0.99, 1.0)):
	blf.size(0, size)
	blf.color(0, *color)
	blf.position(0, x, y, 0)
	blf.draw(0, text)


def _find_mirror_pointer(pointers, p):
	pid = p["id"]
	if pid.endswith("_l"):
		target_id = pid[:-2] + "_r"
	elif pid.endswith("_r"):
		target_id = pid[:-2] + "_l"
	elif "_l_" in pid:
		target_id = pid.replace("_l_", "_r_")
	elif "_r_" in pid:
		target_id = pid.replace("_r_", "_l_")
	else:
		return None
	return next((q for q in pointers if q["id"] == target_id), None)


class BETTERCHAR_OT_stage_action(bpy.types.Operator):
	"""Native Blender header button handler for the 4-stage Dedicated Character Stage."""

	bl_idname = "better_character.stage_action"
	bl_label = "Character Stage Action"
	bl_options = {'INTERNAL'}

	action: bpy.props.StringProperty(default="")

	def execute(self, context):
		stage = _ACTIVE_STAGE
		if stage is None:
			return {'CANCELLED'}
		stage.trigger_action(context, self.action)
		return {'FINISHED'}


class BETTERCHAR_OT_character_stage(bpy.types.Operator):
	"""Open the 4-Stage Dedicated Floating Character Stage Window (Front -> Body -> Fingers -> Post-Edit)."""

	bl_idname = "better_character.character_stage"
	bl_label = "Character Stage (Auto-Rig)"
	bl_description = "Open the 4-stage Character Stage Window (Front Check, Body Joints, Fingers/Toes, Post-Edit)"
	bl_options = {'REGISTER', 'UNDO'}

	def invoke(self, context, event):
		global _ACTIVE_STAGE
		props = context.scene.better_character
		meshes = []
		if props.target_mesh is not None and props.target_mesh.type == 'MESH':
			meshes = [props.target_mesh]
		else:
			meshes = [o for o in context.selected_objects if o.type == 'MESH']
		if not meshes:
			self.report({'WARNING'}, "Select at least one Character Mesh (or pick Character Mesh in the panel)")
			return {'CANCELLED'}

		self._main_win = context.window
		self._mesh_objs = meshes
		self._mesh_names = [o.name for o in meshes]
		self._bvh, self._world_verts = pat.build_combined_bvh(context, meshes)
		if not self._world_verts:
			self.report({'WARNING'}, "Selected mesh has no geometry to analyze")
			return {'CANCELLED'}

		self._bounds = pat.compute_character_bounds(self._world_verts)
		self._stage = "FRONT"      # FRONT | BODY | HANDS | POST_EDIT
		self._facing_yaw = 0.0
		self._mirror_x = True
		self._xray_on = True
		self._body_pointers = []
		self._hand_pointers = []
		self._meta = dict(self._bounds)
		self._selected_id = None
		self._hover_id = None
		self._dragging = False
		self._built_arm = None
		self._pending_exit = None
		self._handle_3d = None
		self._handle_2d = None
		self._void_win = None
		self._area = None
		self._region = None
		self._space = None
		self._rv3d = None

		if not self._open_dedicated_window(context):
			self.report({'ERROR'}, "Could not open Dedicated Character Stage window")
			return {'CANCELLED'}

		_ACTIVE_STAGE = self
		self._isolate_character(context)
		self._frame_front()

		self._handle_3d = bpy.types.SpaceView3D.draw_handler_add(
			self._draw_3d, (context,), 'WINDOW', 'POST_VIEW'
		)
		self._handle_2d = bpy.types.SpaceView3D.draw_handler_add(
			self._draw_2d, (context,), 'WINDOW', 'POST_PIXEL'
		)
		context.window_manager.modal_handler_add(self)
		self._area.tag_redraw()
		return {'RUNNING_MODAL'}

	def _wants_hands_stage(self):
		props = bpy.context.scene.better_character
		return bool(props.include_fingers or props.include_toes)

	def _active_pointers(self):
		if self._stage == "BODY":
			return self._body_pointers
		if self._stage == "HANDS":
			return self._body_pointers + self._hand_pointers
		return []

	def _editable_pointers(self):
		if self._stage == "BODY":
			return self._body_pointers
		if self._stage == "HANDS":
			return self._hand_pointers
		return []

	def _open_dedicated_window(self, context):
		wm = context.window_manager
		before = set(wm.windows)
		bpy.ops.wm.window_new()
		after = [w for w in wm.windows if w not in before]
		if not after:
			return False

		new_win = after[-1]
		self._void_win = new_win

		areas = list(new_win.screen.areas)
		if not areas:
			return False
		best = max(areas, key=lambda a: a.width * a.height)
		best.type = 'VIEW_3D'

		if len(new_win.screen.areas) > 1:
			with context.temp_override(window=new_win, screen=new_win.screen, area=best):
				try:
					bpy.ops.screen.screen_full_area(use_hide_panels=True)
				except Exception:
					pass

		v3d_area = next((a for a in new_win.screen.areas if a.type == 'VIEW_3D'), best)
		self._area = v3d_area
		self._region = next((r for r in v3d_area.regions if r.type == 'WINDOW'), None)
		self._space = v3d_area.spaces.active
		self._rv3d = self._space.region_3d

		sp = self._space
		sp.show_region_header = True
		sp.show_region_toolbar = False
		sp.show_region_ui = False
		sp.show_region_hud = False
		sp.show_gizmo = False

		hdr_reg = next((r for r in v3d_area.regions if r.type == 'HEADER'), None)
		if hdr_reg is not None and hdr_reg.alignment == 'TOP':
			with context.temp_override(window=new_win, screen=new_win.screen, area=v3d_area, region=hdr_reg):
				try:
					bpy.ops.screen.region_flip()
				except Exception:
					pass

		sh = sp.shading
		sh.type = 'SOLID'
		sh.background_type = 'VIEWPORT'
		sh.background_color = (0.045, 0.050, 0.060)
		sh.show_xray = False
		sh.xray_alpha = 0.65

		ov = sp.overlay
		ov.show_floor = False
		ov.show_axis_x = False
		ov.show_axis_y = False
		ov.show_axis_z = False
		ov.show_text = False
		ov.show_extras = False
		ov.show_relationship_lines = False
		ov.show_cursor = False
		ov.show_bones = False
		return self._region is not None

	def _isolate_character(self, context):
		keep = set(self._mesh_objs)
		self._saved_hide = {}
		for obj in context.view_layer.objects:
			self._saved_hide[obj.name] = obj.hide_viewport
			obj.hide_viewport = obj not in keep

	def _frame_front(self):
		"""Aim at the confirmed front and fit the isolated character to this viewport."""
		rv = self._rv3d
		rv.view_perspective = 'PERSP'
		rv.view_rotation = Euler(
			(math.radians(90.0), 0.0, math.radians(self._facing_yaw)),
			'XYZ',
		).to_quaternion()

		# The Stage has isolated the character meshes, so Frame All fits only those
		# meshes (and the generated rig in Post-Edit). Blender calculates the
		# distance from the viewport's real dimensions and the visible bounds.
		try:
			with self._void_override(bpy.context):
				result = bpy.ops.view3d.view_all(use_all_regions=False, center=True)
			if 'FINISHED' in result:
				return
		except (RuntimeError, TypeError):
			pass

		# Keep a useful fallback for unusual Blender contexts where the operator
		# cannot run. Unlike the old height-only fit, include width and depth too.
		if self._world_verts:
			mins = Vector((
				min(v.x for v in self._world_verts),
				min(v.y for v in self._world_verts),
				min(v.z for v in self._world_verts),
			))
			maxs = Vector((
				max(v.x for v in self._world_verts),
				max(v.y for v in self._world_verts),
				max(v.z for v in self._world_verts),
			))
			rv.view_location = (mins + maxs) * 0.5
			rv.view_distance = max(0.8, max(maxs - mins) * 1.55)
		else:
			rv.view_location = self._bounds["center"].copy()
			rv.view_distance = max(0.8, self._bounds["height"] * 1.55)

	def _frame_point(self, target_pos, dist_factor=0.35):
		rv = self._rv3d
		rv.view_location = target_pos.copy()
		rv.view_distance = max(0.18, self._bounds["height"] * dist_factor)

	def _void_override(self, context):
		return context.temp_override(
			window=self._void_win,
			screen=self._void_win.screen,
			area=self._area,
			region=self._region,
		)

	def _enter_body_stage(self, context):
		props = context.scene.better_character
		self._body_pointers, self._meta = pat.detect_body_pointers(
			self._bvh,
			self._world_verts,
			facing_yaw_deg=self._facing_yaw,
			archetype=props.archetype,
			extra_arm_pairs=props.extra_arm_pairs,
			tentacle_count=props.tentacle_count,
			tentacle_segments=props.tentacle_segments,
		)
		self._hand_pointers = []
		self._selected_id = None
		self._hover_id = None
		self._stage = "BODY"
		self._xray_on = True
		self._space.shading.show_xray = True
		self._space.overlay.show_bones = False
		self._frame_front()

	def _enter_hands_stage(self, context):
		props = context.scene.better_character
		self._hand_pointers = pat.generate_hand_foot_pointers(
			self._body_pointers,
			self._meta,
			include_fingers=props.include_fingers,
			include_toes=props.include_toes,
		)
		self._selected_id = None
		self._hover_id = None
		self._stage = "HANDS"
		wr_l = next((p for p in self._body_pointers if p["id"] == "wrist_l"), None)
		if props.include_fingers and wr_l is not None:
			self._frame_point(wr_l["pos"], 0.30)
		else:
			ak_l = next((p for p in self._body_pointers if p["id"] == "ankle_l"), None)
			if ak_l is not None:
				self._frame_point(ak_l["pos"], 0.30)

	def _enter_post_edit(self, context):
		props = context.scene.better_character
		base_name = self._mesh_names[0] if self._mesh_names else "Character"
		all_ptrs = self._body_pointers + self._hand_pointers
		with self._void_override(context):
			arm_obj, count = builder.build_rig_from_pointers(
				context,
				self._mesh_objs,
				all_ptrs,
				rig_name=f"{base_name}_Rig",
				add_twist=props.add_twist_bones,
				add_eye_aim=props.add_eye_aim,
				add_basic_face=props.add_basic_face,
				auto_bind=props.auto_bind_weights,
			)
		self._built_arm = arm_obj
		self._stage = "POST_EDIT"
		self._selected_id = None
		self._hover_id = None
		self._space.overlay.show_bones = True
		self._space.show_gizmo = True
		self._space.shading.show_xray = False
		if arm_obj is not None:
			with self._void_override(context):
				bpy.ops.object.select_all(action='DESELECT')
				arm_obj.select_set(True)
				context.view_layer.objects.active = arm_obj
				bpy.ops.object.mode_set(mode='POSE')
			self.report({'INFO'}, f"Built '{arm_obj.name}' ({count} bones) — Post-Edit active")
		self._frame_front()

	def _reset_test_pose(self):
		if self._built_arm is None:
			return
		for pb in self._built_arm.pose.bones:
			pb.location = (0.0, 0.0, 0.0)
			pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
			pb.rotation_euler = (0.0, 0.0, 0.0)
			pb.scale = (1.0, 1.0, 1.0)

	def _rebind_weights(self, context):
		if self._built_arm is None or not self._mesh_objs:
			return
		with self._void_override(context):
			try:
				bpy.ops.object.mode_set(mode='OBJECT')
			except Exception:
				pass
			bpy.ops.object.select_all(action='DESELECT')
			for mobj in self._mesh_objs:
				mobj.select_set(True)
			self._built_arm.select_set(True)
			context.view_layer.objects.active = self._built_arm
			try:
				bpy.ops.object.parent_set(type='ARMATURE_AUTO')
				self.report({'INFO'}, "Re-bound mesh with Automatic Heat Weights")
			except RuntimeError:
				bpy.ops.object.parent_set(type='ARMATURE_NAME')
				self.report({'WARNING'}, "Heat weights fallback: bound with empty groups")
			bpy.ops.object.mode_set(mode='POSE')

	def _discard_built_rig(self, context):
		if self._built_arm is None:
			return
		with self._void_override(context):
			try:
				bpy.ops.object.mode_set(mode='OBJECT')
			except Exception:
				pass
			for mobj in self._mesh_objs:
				if mobj.parent == self._built_arm:
					mobj.parent = None
				for mod in list(mobj.modifiers):
					if mod.type == 'ARMATURE' and mod.object == self._built_arm:
						mobj.modifiers.remove(mod)
			arm_data = self._built_arm.data
			bpy.data.objects.remove(self._built_arm, do_unlink=True)
			if arm_data and arm_data.users == 0:
				bpy.data.armatures.remove(arm_data)
		self._built_arm = None

	def trigger_action(self, context, action_id):
		if action_id == "ROT90":
			self._facing_yaw = (self._facing_yaw + 90.0) % 360.0
			self._frame_front()
		elif action_id == "FLIP180":
			self._facing_yaw = (self._facing_yaw + 180.0) % 360.0
			self._frame_front()
		elif action_id == "NEXT_BODY":
			self._enter_body_stage(context)
		elif action_id == "BACK_FRONT":
			self._stage = "FRONT"
			self._space.shading.show_xray = False
			self._frame_front()
		elif action_id == "NEXT_HANDS":
			self._enter_hands_stage(context)
		elif action_id == "BACK_BODY":
			self._stage = "BODY"
			self._selected_id = None
			self._frame_front()
		elif action_id == "FRAME_HAND":
			wr = next((p for p in self._body_pointers if p["id"] == "wrist_l"), None)
			if wr is not None:
				self._frame_point(wr["pos"], 0.28)
		elif action_id == "FRAME_FOOT":
			ak = next((p for p in self._body_pointers if p["id"] == "ankle_l"), None)
			if ak is not None:
				self._frame_point(ak["pos"], 0.28)
		elif action_id == "FRAME_BODY":
			self._frame_front()
		elif action_id == "MIRROR":
			self._mirror_x = not self._mirror_x
		elif action_id == "XRAY":
			self._xray_on = not self._xray_on
			self._space.shading.show_xray = self._xray_on
		elif action_id == "RECENTER":
			for p in self._editable_pointers():
				if p["type"] not in {"ROOT", "END"}:
					p["pos"] = pat.recenter_inside_volume(self._bvh, p["pos"], max_radius=self._meta["height"] * 0.14)
		elif action_id == "SAVE_PAT":
			name = self._mesh_names[0] if self._mesh_names else "Custom"
			pat.save_pattern_memory(name, self._body_pointers + self._hand_pointers, self._meta)
			self.report({'INFO'}, f"Saved Pattern Memory '{name}'")
		elif action_id == "BUILD_POST":
			self._enter_post_edit(context)
		elif action_id == "MODE_EDIT" and self._built_arm is not None:
			with self._void_override(context):
				bpy.ops.object.mode_set(mode='EDIT')
		elif action_id == "MODE_POSE" and self._built_arm is not None:
			with self._void_override(context):
				bpy.ops.object.mode_set(mode='POSE')
		elif action_id == "RESET_POSE":
			self._reset_test_pose()
		elif action_id == "REBIND":
			self._rebind_weights(context)
		elif action_id == "BACK_POINTERS":
			self._discard_built_rig(context)
			self._space.overlay.show_bones = False
			self._space.show_gizmo = False
			self._space.shading.show_xray = self._xray_on
			self._stage = "BODY"
			self._frame_front()
		elif action_id == "FINISH":
			self._pending_exit = "FINISH"
		elif action_id == "CANCEL":
			self._pending_exit = "CANCEL"

		if self._area:
			self._area.tag_redraw()

	def _cleanup_and_close(self, context, keep_rig=True):
		global _ACTIVE_STAGE
		_ACTIVE_STAGE = None
		if self._handle_3d is not None:
			bpy.types.SpaceView3D.draw_handler_remove(self._handle_3d, 'WINDOW')
			self._handle_3d = None
		if self._handle_2d is not None:
			bpy.types.SpaceView3D.draw_handler_remove(self._handle_2d, 'WINDOW')
			self._handle_2d = None

		if not keep_rig:
			self._discard_built_rig(context)
		elif self._built_arm is not None:
			self._reset_test_pose()
			with self._void_override(context):
				try:
					bpy.ops.object.mode_set(mode='OBJECT')
				except Exception:
					pass

		for name, was_hidden in getattr(self, "_saved_hide", {}).items():
			obj = context.view_layer.objects.get(name)
			if obj is not None:
				obj.hide_viewport = was_hidden

		wm = context.window_manager
		if self._void_win is not None and any(w == self._void_win for w in wm.windows) and len(wm.windows) > 1:
			with context.temp_override(window=self._void_win):
				try:
					bpy.ops.wm.window_close()
				except Exception:
					pass
		self._void_win = None

	def _region_mouse(self, event):
		"""Compute accurate region-local mouse coordinates inside the floating Character Stage window."""
		return (event.mouse_x - self._region.x, event.mouse_y - self._region.y)

	def _pick_pointer_2d(self, mx, my, radius=20.0):
		best_p = None
		best_d = radius
		for p in self._editable_pointers():
			p2d = location_3d_to_region_2d(self._region, self._rv3d, p["pos"])
			if p2d is None:
				continue
			d = math.hypot(p2d.x - mx, p2d.y - my)
			if d < best_d:
				best_d = d
				best_p = p
		return best_p

	def _drag_selected_pointer(self, event, mx, my):
		ptrs = self._editable_pointers()
		sel = next((p for p in ptrs if p["id"] == self._selected_id), None)
		if sel is None or self._region is None:
			return

		coord = (mx, my)
		ray_origin = region_2d_to_origin_3d(self._region, self._rv3d, coord)
		ray_dir = region_2d_to_vector_3d(self._region, self._rv3d, coord)

		new_pos = None
		if not event.shift and self._bvh is not None:
			new_pos = pat.raycast_volume_center(
				self._bvh,
				ray_origin,
				ray_dir,
				max_thickness=self._meta["height"] * 0.38,
			)

		if new_pos is None:
			view_dir = self._rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))
			denom = ray_dir.dot(view_dir)
			if abs(denom) > 1e-5:
				t = (sel["pos"] - ray_origin).dot(view_dir) / denom
				new_pos = ray_origin + ray_dir * t

		if new_pos is not None:
			sel["pos"] = new_pos
			if self._mirror_x:
				mir = _find_mirror_pointer(ptrs, sel)
				if mir is not None:
					mir["pos"] = pat.mirror_world_point(new_pos, self._meta)

	def modal(self, context, event):
		if self._void_win is None or not any(w == self._void_win for w in context.window_manager.windows):
			self._cleanup_and_close(context, keep_rig=(self._stage == "POST_EDIT"))
			return {'FINISHED'} if self._stage == "POST_EDIT" else {'CANCELLED'}

		if self._pending_exit == "FINISH":
			self._cleanup_and_close(context, keep_rig=True)
			return {'FINISHED'}
		if self._pending_exit == "CANCEL":
			self._cleanup_and_close(context, keep_rig=False)
			return {'CANCELLED'}

		if context.window != self._void_win:
			return {'PASS_THROUGH'}

		mx, my = self._region_mouse(event)
		in_win_reg = (0 <= mx <= self._region.width and 0 <= my <= self._region.height)
		if not in_win_reg and not self._dragging:
			return {'PASS_THROUGH'}

		# In Stage 4 (Post-Edit), pass ALL viewport/bone tools natively to Blender!
		if self._stage == "POST_EDIT":
			if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
				self._cleanup_and_close(context, keep_rig=True)
				return {'FINISHED'}
			return {'PASS_THROUGH'}

		if event.type in {
			'MIDDLEMOUSE',
			'WHEELUPMOUSE',
			'WHEELDOWNMOUSE',
			'TRACKPADPAN',
			'TRACKPADZOOM',
			'NUMPAD_1',
			'NUMPAD_3',
			'NUMPAD_7',
			'NUMPAD_5',
			'NUMPAD_PERIOD',
		}:
			return {'PASS_THROUGH'}

		if event.type == 'ESC' and event.value == 'PRESS':
			self._cleanup_and_close(context, keep_rig=False)
			self.report({'INFO'}, "Character Stage cancelled")
			return {'CANCELLED'}

		if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
			if self._stage == "FRONT":
				self.trigger_action(context, "NEXT_BODY")
			elif self._stage == "BODY":
				self.trigger_action(context, "NEXT_HANDS" if self._wants_hands_stage() else "BUILD_POST")
			elif self._stage == "HANDS":
				self.trigger_action(context, "BUILD_POST")
			return {'RUNNING_MODAL'}

		if self._stage == "FRONT":
			if event.type == 'R' and event.value == 'PRESS':
				self.trigger_action(context, "ROT90")
				return {'RUNNING_MODAL'}
			if event.type == 'F' and event.value == 'PRESS':
				self.trigger_action(context, "FLIP180")
				return {'RUNNING_MODAL'}
			return {'PASS_THROUGH'}

		if event.type == 'M' and event.value == 'PRESS':
			self.trigger_action(context, "MIRROR")
			return {'RUNNING_MODAL'}

		if event.type == 'X' and event.value == 'PRESS':
			self.trigger_action(context, "XRAY")
			return {'RUNNING_MODAL'}

		if event.type == 'C' and event.value == 'PRESS':
			ptrs = self._editable_pointers()
			sel = next((p for p in ptrs if p["id"] == self._selected_id), None)
			if sel is not None and self._bvh is not None:
				sel["pos"] = pat.recenter_inside_volume(self._bvh, sel["pos"], max_radius=self._meta["height"] * 0.14)
				if self._mirror_x:
					mir = _find_mirror_pointer(ptrs, sel)
					if mir is not None:
						mir["pos"] = pat.mirror_world_point(sel["pos"], self._meta)
				self._area.tag_redraw()
			return {'RUNNING_MODAL'}

		if event.type == 'LEFTMOUSE':
			if event.value == 'PRESS':
				hit_p = self._pick_pointer_2d(mx, my, radius=20.0)
				if hit_p is not None:
					self._selected_id = hit_p["id"]
					self._dragging = True
					self._area.tag_redraw()
					return {'RUNNING_MODAL'}
				self._selected_id = None
				self._area.tag_redraw()
				return {'PASS_THROUGH'}

			elif event.value == 'RELEASE' and self._dragging:
				self._dragging = False
				self._area.tag_redraw()
				return {'RUNNING_MODAL'}

		if event.type == 'MOUSEMOVE':
			if self._dragging:
				self._drag_selected_pointer(event, mx, my)
				self._area.tag_redraw()
				return {'RUNNING_MODAL'}
			hit_h = self._pick_pointer_2d(mx, my, radius=20.0)
			new_hover = hit_h["id"] if hit_h is not None else None
			if new_hover != self._hover_id:
				self._hover_id = new_hover
				self._area.tag_redraw()

		return {'PASS_THROUGH'}

	def _draw_3d(self, context):
		if context.area != self._area or self._stage == "POST_EDIT":
			return
		shader = gpu.shader.from_builtin('UNIFORM_COLOR')
		gpu.state.blend_set('ALPHA')
		gpu.state.depth_test_set('NONE')

		if self._stage == "FRONT":
			c = self._bounds["center"]
			h = self._bounds["height"]
			p0 = Vector((c.x, c.y, self._bounds["floor_z"] - h * 0.05))
			p1 = Vector((c.x, c.y, self._bounds["floor_z"] + h * 1.05))
			gpu.state.line_width_set(2.2)
			batch = batch_for_shader(shader, 'LINES', {"pos": (p0, p1)})
			shader.bind()
			shader.uniform_float("color", _COL_LINE)
			batch.draw(shader)
			gpu.state.line_width_set(1.0)
			gpu.state.blend_set('NONE')
			return

		ptrs = self._active_pointers()
		ptr_by_id = {p["id"]: p for p in ptrs}
		norm_verts = []
		sel_verts = []
		pole_verts = []
		pole_len = self._meta["height"] * 0.045

		for p in ptrs:
			pid = p["parent"]
			if pid and pid in ptr_by_id:
				is_sel = (p["id"] == self._selected_id or pid == self._selected_id)
				dst = sel_verts if is_sel else norm_verts
				dst.append(ptr_by_id[pid]["pos"])
				dst.append(p["pos"])
			if p.get("pole_dir") is not None and self._stage == "BODY":
				d = p["pole_dir"].normalized()
				pole_verts.append(p["pos"])
				pole_verts.append(p["pos"] + d * pole_len)

		if norm_verts:
			gpu.state.line_width_set(2.0)
			batch = batch_for_shader(shader, 'LINES', {"pos": norm_verts})
			shader.bind()
			shader.uniform_float("color", _COL_BONE)
			batch.draw(shader)

		if sel_verts:
			gpu.state.line_width_set(2.8)
			batch_s = batch_for_shader(shader, 'LINES', {"pos": sel_verts})
			shader.bind()
			shader.uniform_float("color", _COL_BONE_SEL)
			batch_s.draw(shader)

		if pole_verts:
			gpu.state.line_width_set(2.0)
			batch_p = batch_for_shader(shader, 'LINES', {"pos": pole_verts})
			shader.bind()
			shader.uniform_float("color", _COL_POLE)
			batch_p.draw(shader)

		gpu.state.line_width_set(1.0)
		gpu.state.blend_set('NONE')

	def _draw_2d(self, context):
		if context.area != self._area or self._region is None or self._stage in {"FRONT", "POST_EDIT"}:
			return
		shader = gpu.shader.from_builtin('UNIFORM_COLOR')
		gpu.state.blend_set('ALPHA')

		editable_ids = {p["id"] for p in self._editable_pointers()}
		for p in self._active_pointers():
			p2d = location_3d_to_region_2d(self._region, self._rv3d, p["pos"])
			if p2d is None:
				continue
			is_edit = p["id"] in editable_ids
			col = _pointer_color(p)
			if not is_edit:
				col = (col[0], col[1], col[2], 0.35)
			is_sel = (p["id"] == self._selected_id)
			is_hov = (p["id"] == self._hover_id)

			if p["type"] == "ROOT":
				_draw_diamond_2d(shader, p2d.x, p2d.y, 8.0 if (is_sel or is_hov) else 6.0, col)
			elif p["type"] == "END":
				_draw_ring_2d(shader, p2d.x, p2d.y, 7.0 if (is_sel or is_hov) else 5.2, col)
			else:
				_draw_circle_2d(shader, p2d.x, p2d.y, 6.8 if (is_sel or is_hov) else 5.0, col)

			if is_sel or is_hov:
				_draw_ring_2d(shader, p2d.x, p2d.y, 11.0, _COL_SEL if is_sel else _COL_HOVER)
				_draw_text(p2d.x + 14, p2d.y + 4, p["label"], size=12, color=_COL_SEL)

		gpu.state.blend_set('NONE')
