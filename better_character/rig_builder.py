# BetterCharacter — Atomic UNDO-Registered Rig Builder, Modular Controller Presets
# (Eye Aim Look-At Rig, Basic Face, Optional Twist Bones) & Automatic Heat-Weight Binding.

import math
import bpy
from mathutils import Vector

# Limb bones that can receive smooth Twist helper bones when enabled.
_TWIST_CANDIDATES = (
	"shoulder_l",
	"elbow_l",
	"shoulder_r",
	"elbow_r",
	"thigh_l",
	"knee_l",
	"thigh_r",
	"knee_r",
)


def _ensure_bone_collection(arm_data, name):
	col = arm_data.collections.get(name)
	if col is None:
		col = arm_data.collections.new(name)
	return col


def _create_bone_pair(edit_bones, name, head, tail, parent=None, deform=True, roll_axis=None):
	eb = edit_bones.new(name)
	eb.head = head.copy()
	vec = tail - head
	if vec.length < 1e-4:
		vec = Vector((0.0, 0.0, 0.08))
	eb.tail = eb.head + vec
	eb.use_deform = deform
	if parent is not None:
		eb.parent = parent
		eb.use_connect = (eb.head - parent.tail).length < 1e-3
	if roll_axis is not None and roll_axis.length > 1e-4:
		eb.align_roll(roll_axis)
	return eb


def build_rig_from_pointers(
	context,
	mesh_objects,
	pointers,
	rig_name="BetterCharacter_Rig",
	add_twist=True,
	add_eye_aim=True,
	add_basic_face=False,
	auto_bind=True,
):
	"""Generate a clean retarget-ready Armature with Deform/Controller collections and optional weight binding."""
	if not pointers:
		return None, 0

	ptr_by_id = {p["id"]: p for p in pointers}
	children_map = {}
	for p in pointers:
		pid = p["parent"]
		if pid:
			children_map.setdefault(pid, []).append(p)

	arm_data = bpy.data.armatures.new(rig_name)
	arm_obj = bpy.data.objects.new(rig_name, arm_data)
	context.scene.collection.objects.link(arm_obj)
	arm_obj.show_in_front = True

	col_def = _ensure_bone_collection(arm_data, "Deform")
	col_ctrl = _ensure_bone_collection(arm_data, "Controllers")

	# Enter Edit Mode on the new Armature to construct bones cleanly.
	bpy.ops.object.select_all(action='DESELECT')
	arm_obj.select_set(True)
	context.view_layer.objects.active = arm_obj
	bpy.ops.object.mode_set(mode='EDIT')

	ebones = arm_data.edit_bones
	created = {}

	# 1. Dedicated RootBone at floor pointer.
	p_root = ptr_by_id.get("root")
	root_pos = p_root["pos"] if p_root else Vector((0.0, 0.0, 0.0))
	root_eb = _create_bone_pair(
		ebones,
		"RootBone",
		root_pos,
		root_pos + Vector((0.0, 0.35, 0.0)),
		parent=None,
		deform=False,
	)
	col_def.assign(root_eb)
	created["root"] = root_eb

	# 2. Traverse pointer graph top-down to create Deform bones.
	def _build_node(p):
		pid = p["id"]
		if pid == "root" or p["type"] == "END":
			return
		kids = children_map.get(pid, [])
		if not kids:
			return

		parent_eb = created.get(p["parent"])
		# Choose primary child for this bone's tail (prefer non-extra child on same side or centerline).
		primary_kid = None
		for k in kids:
			if k["side"] == p["side"] and not k.get("extra_chain"):
				primary_kid = k
				break
		if primary_kid is None:
			primary_kid = kids[0]

		# Hips bone points up toward Spine; Chest points toward Neck.
		if pid == "hips":
			primary_kid = ptr_by_id.get("spine", primary_kid)
		elif pid == "chest":
			primary_kid = ptr_by_id.get("neck", primary_kid)

		roll_hint = p.get("pole_dir")
		eb = _create_bone_pair(
			ebones,
			p["label"],
			p["pos"],
			primary_kid["pos"],
			parent=parent_eb,
			deform=True,
			roll_axis=roll_hint,
		)
		col_def.assign(eb)
		created[pid] = eb

		# Optional Twist helper bone on primary upper/lower limb segments.
		if add_twist and pid in _TWIST_CANDIDATES:
			mid_pt = p["pos"].lerp(primary_kid["pos"], 0.5)
			tw_eb = _create_bone_pair(
				ebones,
				f"{p['label']}_Twist",
				mid_pt,
				primary_kid["pos"],
				parent=eb,
				deform=True,
				roll_axis=roll_hint,
			)
			col_def.assign(tw_eb)

		for k in kids:
			_build_node(k)

	for root_child in children_map.get("root", []):
		_build_node(root_child)

	# 3. Optional Basic Face (Jaw) & Eye Aim Look-At Controller Preset.
	head_eb = created.get("head")
	eye_bone_names = []
	if head_eb is not None and (add_eye_aim or add_basic_face):
		h_pos = head_eb.head
		h_len = max(0.08, head_eb.length)

		if add_basic_face:
			jaw_head = h_pos + Vector((0.0, -h_len * 0.18, h_len * 0.10))
			jaw_tail = jaw_head + Vector((0.0, -h_len * 0.32, -h_len * 0.08))
			jaw_eb = _create_bone_pair(ebones, "Jaw", jaw_head, jaw_tail, parent=head_eb, deform=True)
			col_def.assign(jaw_eb)

		if add_eye_aim:
			eye_z = h_pos.z + h_len * 0.42
			eye_y = h_pos.y - h_len * 0.28
			eye_sep = h_len * 0.18
			aim_dist = h_len * 2.2

			master_pos = Vector((h_pos.x, eye_y - aim_dist, eye_z))
			master_eb = _create_bone_pair(
				ebones,
				"CTRL_EyeAim_Master",
				master_pos,
				master_pos + Vector((0.0, 0.0, h_len * 0.22)),
				parent=head_eb,
				deform=False,
			)
			col_ctrl.assign(master_eb)

			for side, sign in (("L", 1.0), ("R", -1.0)):
				ep = Vector((h_pos.x + sign * eye_sep, eye_y, eye_z))
				eb_eye = _create_bone_pair(
					ebones,
					f"Eye.{side}",
					ep,
					ep + Vector((0.0, -h_len * 0.22, 0.0)),
					parent=head_eb,
					deform=True,
				)
				col_def.assign(eb_eye)
				eye_bone_names.append((f"Eye.{side}", f"CTRL_EyeAim.{side}"))

				tp = Vector((h_pos.x + sign * eye_sep, eye_y - aim_dist, eye_z))
				eb_tgt = _create_bone_pair(
					ebones,
					f"CTRL_EyeAim.{side}",
					tp,
					tp + Vector((0.0, 0.0, h_len * 0.14)),
					parent=master_eb,
					deform=False,
				)
				col_ctrl.assign(eb_tgt)

	bone_count = len(ebones)
	bpy.ops.object.mode_set(mode='OBJECT')

	# 4. Wire Damped Track constraints for Eye Aim Look-At controllers in Pose Mode.
	if eye_bone_names:
		for eye_name, tgt_name in eye_bone_names:
			pb = arm_obj.pose.bones.get(eye_name)
			if pb is not None:
				con = pb.constraints.new('DAMPED_TRACK')
				con.target = arm_obj
				con.subtarget = tgt_name
				con.track_axis = 'TRACK_Y'

	# 5. Bind character meshes with Blender's native Automatic Heat Diffusion Weights.
	if auto_bind and mesh_objects:
		bpy.ops.object.select_all(action='DESELECT')
		for mobj in mesh_objects:
			if mobj is not None and mobj.type == 'MESH':
				mobj.select_set(True)
		arm_obj.select_set(True)
		context.view_layer.objects.active = arm_obj
		try:
			bpy.ops.object.parent_set(type='ARMATURE_AUTO')
		except RuntimeError:
			# Fallback to empty groups if mesh has non-manifold heat-weight issues.
			bpy.ops.object.parent_set(type='ARMATURE_NAME')

	return arm_obj, bone_count
