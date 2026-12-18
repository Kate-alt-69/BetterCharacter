# BetterCharacter — Dynamic Pattern Engine (Confirmed-Front Canonical Space,
# Refined Body-Only Joint Extraction, Dedicated Hand/Foot Finger & Toe Generation,
# Entry/Exit Volume Centering, 6-Ray Tube Recentering & Pattern Memory).

import json
import math
import os
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

_PATTERNS_DIR = os.path.join(os.path.dirname(__file__), "user_patterns")


def build_combined_bvh(context, mesh_objects):
	"""Build a single world-space BVHTree and vertex cloud from one or more character meshes."""
	depsgraph = context.evaluated_depsgraph_get()
	bm = bmesh.new()
	world_verts = []

	for obj in mesh_objects:
		if obj is None or obj.type != 'MESH':
			continue
		eval_obj = obj.evaluated_get(depsgraph)
		mesh = eval_obj.to_mesh()
		if mesh is None:
			continue
		try:
			tmp = bmesh.new()
			tmp.from_mesh(mesh)
			bmesh.ops.transform(tmp, matrix=obj.matrix_world, verts=tmp.verts)
			for v in tmp.verts:
				world_verts.append(v.co.copy())
			v_map = {}
			for v in tmp.verts:
				v_map[v.index] = bm.verts.new(v.co)
			bm.verts.ensure_lookup_table()
			for f in tmp.faces:
				try:
					bm.faces.new([v_map[v.index] for v in f.verts])
				except ValueError:
					pass
			tmp.free()
		finally:
			eval_obj.to_mesh_clear()

	bmesh.ops.triangulate(bm, faces=bm.faces[:])
	bvh = BVHTree.FromBMesh(bm)
	bm.free()
	return bvh, world_verts


def raycast_volume_center(bvh, ray_origin, ray_dir, max_thickness=None):
	"""Cast a ray through the mesh and return the midpoint between front entry and back exit hits."""
	if bvh is None:
		return None
	rdir = ray_dir.normalized()
	hit_in, _, _, _ = bvh.ray_cast(ray_origin, rdir)
	if hit_in is None:
		return None

	eps = 1e-3
	cur_origin = hit_in + rdir * eps
	for _ in range(6):
		hit_out, norm_out, _, _ = bvh.ray_cast(cur_origin, rdir)
		if hit_out is None:
			break
		thickness = (hit_out - hit_in).length
		if max_thickness is not None and thickness > max_thickness:
			break
		if norm_out.dot(rdir) >= -0.05:
			return (hit_in + hit_out) * 0.5
		cur_origin = hit_out + rdir * eps

	return hit_in + rdir * 0.02


def recenter_inside_volume(bvh, point, max_radius=0.30):
	"""Fire 6 orthogonal rays (+-X, +-Y, +-Z) from inside a limb and nudge point to the local center."""
	if bvh is None:
		return point.copy()
	pt = point.copy()
	axes = (
		(Vector((1.0, 0.0, 0.0)), Vector((-1.0, 0.0, 0.0)), 0),
		(Vector((0.0, 1.0, 0.0)), Vector((0.0, -1.0, 0.0)), 1),
		(Vector((0.0, 0.0, 1.0)), Vector((0.0, 0.0, -1.0)), 2),
	)
	for d_pos, d_neg, axis_idx in axes:
		h_pos, _, _, _ = bvh.ray_cast(pt, d_pos, max_radius)
		h_neg, _, _, _ = bvh.ray_cast(pt, d_neg, max_radius)
		if h_pos is not None and h_neg is not None:
			if abs(h_pos[axis_idx] - h_neg[axis_idx]) <= max_radius * 1.6:
				pt[axis_idx] = 0.5 * (h_pos[axis_idx] + h_neg[axis_idx])
	return pt


def _mean_vec(verts, fallback):
	if not verts:
		return fallback.copy()
	acc = Vector((0.0, 0.0, 0.0))
	for v in verts:
		acc += v
	return acc / float(len(verts))


def _percentile(vals, q):
	if not vals:
		return 0.0
	s = sorted(vals)
	idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
	return s[idx]


def _make_pointer(pid, label, ptype, side, parent_id, pos, pole_dir=None, extra_chain=False, group="BODY"):
	return {
		"id": pid,
		"label": label,
		"type": ptype,        # ROOT | CORE | JOINT | END
		"side": side,         # C | L | R | X (extra/radial)
		"parent": parent_id,
		"pos": Vector(pos),
		"pole_dir": Vector(pole_dir) if pole_dir is not None else None,
		"extra_chain": extra_chain,
		"group": group,       # BODY | FINGERS | TOES
	}


def compute_character_bounds(verts):
	"""Compute basic world-space center, height, and floor Z for Stage 1 Front Check."""
	if not verts:
		return {"height": 1.8, "floor_z": 0.0, "center": Vector((0.0, 0.0, 0.9)), "sym_x": 0.0, "mid_y": 0.0}
	xs = [v.x for v in verts]
	ys = [v.y for v in verts]
	zs = [v.z for v in verts]
	min_z, max_z = min(zs), max(zs)
	height = max(0.05, max_z - min_z)
	cx = 0.5 * (_percentile(xs, 0.05) + _percentile(xs, 0.95))
	cy = 0.5 * (_percentile(ys, 0.05) + _percentile(ys, 0.95))
	return {
		"height": height,
		"floor_z": min_z,
		"center": Vector((cx, cy, min_z + height * 0.5)),
		"sym_x": cx,
		"mid_y": cy,
	}


def detect_body_pointers(
	bvh,
	world_verts,
	facing_yaw_deg=0.0,
	archetype="AUTO",
	extra_arm_pairs=0,
	tentacle_count=0,
	tentacle_segments=5,
):
	"""Extract clean, non-overshooting BODY pointers in the user's confirmed Front orientation.

	Fingers and Toes are intentionally kept out of this stage and generated in Stage 3
	directly from the user's confirmed Wrist/HandTip and Ankle/ToeTip positions.
	"""
	if not world_verts:
		return [], {"archetype": "EMPTY", "height": 1.8, "sym_x": 0.0, "floor_z": 0.0, "facing_yaw": facing_yaw_deg}

	bounds = compute_character_bounds(world_verts)
	pivot = Vector((bounds["center"].x, bounds["center"].y, bounds["floor_z"]))
	rot_to_canon = Euler((0.0, 0.0, -math.radians(facing_yaw_deg)), 'XYZ').to_matrix()
	rot_to_world = rot_to_canon.transposed()

	def to_canon(v):
		return rot_to_canon @ (v - pivot)

	def to_world(v):
		return pivot + (rot_to_world @ v)

	def dir_to_world(d):
		return (rot_to_world @ Vector(d)).normalized()

	verts = [to_canon(v) for v in world_verts]
	zs = [v.z for v in verts]
	min_z, max_z = min(zs), max(zs)
	height = max(0.05, max_z - min_z)

	# Refine canonical symmetry X from central torso/legs (5th..95th percentile).
	xs = [v.x for v in verts]
	ys = [v.y for v in verts]
	sym_x = 0.5 * (_percentile(xs, 0.15) + _percentile(xs, 0.85))
	mid_y = 0.5 * (_percentile(ys, 0.10) + _percentile(ys, 0.90))

	n_slices = 44
	slices = [[] for _ in range(n_slices)]
	for v in verts:
		u = (v.z - min_z) / height
		idx = min(n_slices - 1, max(0, int(u * n_slices)))
		slices[idx].append(v)

	# 1. Measure lower-body leg envelope strictly in u in [0.06, 0.38] (well below hands!).
	low_verts = [v for v in verts if 0.06 <= (v.z - min_z) / height <= 0.38]
	low_abs_x = [abs(v.x - sym_x) for v in low_verts]
	leg_outer_x = min(_percentile(low_abs_x, 0.98) if low_abs_x else height * 0.12, height * 0.22)
	leg_outer_x = max(height * 0.05, leg_outer_x)

	# Crotch height: highest slice in [0.20, 0.56] with a clear center gap between the two legs.
	crotch_u = 0.46
	gap_eps = max(height * 0.006, leg_outer_x * 0.06)
	for i in range(int(n_slices * 0.18), int(n_slices * 0.56)):
		band = [v for v in slices[i] if abs(v.x - sym_x) <= leg_outer_x * 1.1]
		if len(band) < 6:
			continue
		in_gap = [v for v in band if abs(v.x - sym_x) < gap_eps]
		if len(in_gap) <= max(1, int(len(band) * 0.025)):
			crotch_u = min(0.56, (i + 1.0) / n_slices)

	# 2. Measure ribcage / torso half-width at waist-to-mid-chest (below shoulders, above hips)
	#    using inner-torso envelope so hanging A-Pose arms are excluded cleanly.
	torso_cap_x = max(leg_outer_x * 1.30, height * 0.125)
	waist_verts = [
		v for v in verts
		if (crotch_u + 0.08) * height <= (v.z - min_z) <= (crotch_u + 0.26) * height
		and abs(v.x - sym_x) <= torso_cap_x
	]
	rib_half_w = _percentile([abs(v.x - sym_x) for v in waist_verts], 0.92) if waist_verts else height * 0.095
	rib_half_w = max(height * 0.055, min(height * 0.15, rib_half_w))

	# Neck pinch: narrowest central slice between 74% and 91% height.
	neck_u = 0.84
	best_neck_w = 1e9
	for i in range(int(n_slices * 0.74), int(n_slices * 0.91)):
		band = [v for v in slices[i] if abs(v.x - sym_x) <= rib_half_w * 1.25]
		if len(band) >= 4:
			bxs = [v.x for v in band]
			bw = max(bxs) - min(bxs)
			if bw < best_neck_w:
				best_neck_w = bw
				neck_u = (i + 0.5) / n_slices

	shoulder_u = max(crotch_u + 0.22, neck_u - 0.055)

	# 3. Core Spine centerline from actual central torso centroids.
	def _core_pt(u_target, half_band=0.022):
		z0 = min_z + (u_target - half_band) * height
		z1 = min_z + (u_target + half_band) * height
		cand = [v for v in verts if z0 <= v.z <= z1 and abs(v.x - sym_x) <= rib_half_w * 0.85]
		c = _mean_vec(cand, Vector((sym_x, mid_y, min_z + u_target * height)))
		return Vector((sym_x, c.y, min_z + u_target * height))

	hips_u = min(0.60, crotch_u + 0.035)
	spine_u = hips_u + (shoulder_u - hips_u) * 0.40
	chest_u = hips_u + (shoulder_u - hips_u) * 0.76
	head_u = min(0.95, neck_u + (1.0 - neck_u) * 0.44)

	p_root = Vector((sym_x, _core_pt(0.08).y, min_z))
	p_hips = _core_pt(hips_u)
	p_spine = _core_pt(spine_u)
	p_chest = _core_pt(chest_u)
	p_neck = _core_pt(neck_u)
	p_head = _core_pt(head_u)
	p_head_tip = Vector((sym_x, p_head.y, max_z - height * 0.015))

	# 4. Left Leg joints directly from Left-side lower-body vertex slices (clamped inside leg!).
	def _leg_pt_l(u_target, half_band=0.025):
		z0 = min_z + (u_target - half_band) * height
		z1 = min_z + (u_target + half_band) * height
		cand = [v for v in verts if z0 <= v.z <= z1 and 0.002 < (v.x - sym_x) <= leg_outer_x * 1.05]
		if not cand:
			return Vector((sym_x + leg_outer_x * 0.52, p_hips.y, min_z + u_target * height))
		c = _mean_vec(cand, Vector((sym_x + leg_outer_x * 0.52, p_hips.y, min_z + u_target * height)))
		return Vector((c.x, c.y, min_z + u_target * height))

	thigh_u = max(0.24, crotch_u - 0.012)
	knee_u = crotch_u * 0.53
	ankle_u = max(0.036, crotch_u * 0.105)

	p_thigh_l = _leg_pt_l(thigh_u)
	p_knee_l = _leg_pt_l(knee_u)
	p_ankle_l = _leg_pt_l(ankle_u)

	foot_verts_l = [
		v for v in verts
		if (v.z - min_z) <= height * 0.065 and 0.002 < (v.x - sym_x) <= leg_outer_x * 1.15
	]
	if foot_verts_l:
		front_y = _percentile([v.y for v in foot_verts_l], 0.05)
		p_foot_tip_l = Vector((p_ankle_l.x, front_y, min_z + height * 0.015))
	else:
		p_foot_tip_l = Vector((p_ankle_l.x, p_ankle_l.y - height * 0.075, min_z + height * 0.015))

	# 5. Left Arm joints directly along the real Arm geometry (no overshooting!).
	#    Only vertices clearly outside the ribcage (x - sym_x > rib_half_w * 1.05) belong to the arm.
	arm_gate_x = rib_half_w * 1.05
	left_arm_verts = [
		v for v in verts
		if (v.x - sym_x) > arm_gate_x and (v.z - min_z) >= (crotch_u - 0.14) * height
	]

	sh_z = min_z + shoulder_u * height
	if len(left_arm_verts) >= 8:
		# Shoulder sits cleanly inside the shoulder socket right at the ribcage boundary.
		sh_cand = [
			v for v in left_arm_verts
			if (v.x - sym_x) <= arm_gate_x + height * 0.045
			and abs((v.z - min_z) / height - shoulder_u) <= 0.055
		]
		sh_raw = _mean_vec(sh_cand, Vector((sym_x + arm_gate_x, p_chest.y, sh_z)))
		p_sh_l = Vector((sym_x + rib_half_w * 0.96, sh_raw.y, sh_raw.z))

		# Furthest arm vertex (fingertip) — use 98th percentile distance to avoid stray spikes.
		arm_dists = sorted(((v - p_sh_l).length, v) for v in left_arm_verts)
		tip_idx = min(len(arm_dists) - 1, int(len(arm_dists) * 0.98))
		tip_v = arm_dists[tip_idx][1]
		arm_vec = tip_v - p_sh_l
		arm_len = max(1e-4, arm_vec.length)
		arm_dir = arm_vec / arm_len

		def _arm_band(t_frac, half_w=0.05):
			t0 = (t_frac - half_w) * arm_len
			t1 = (t_frac + half_w) * arm_len
			band = [v for v in left_arm_verts if t0 <= (v - p_sh_l).dot(arm_dir) <= t1]
			return _mean_vec(band, p_sh_l + arm_dir * (t_frac * arm_len))

		p_el_l = _arm_band(0.42, half_w=0.05)
		p_wr_l = _arm_band(0.79, half_w=0.04)
		p_hand_tip_l = _arm_band(0.96, half_w=0.04)
	else:
		p_sh_l = Vector((sym_x + rib_half_w * 0.96, p_chest.y, sh_z))
		p_el_l = Vector((sym_x + height * 0.20, p_chest.y + height * 0.01, sh_z - height * 0.11))
		p_wr_l = Vector((sym_x + height * 0.28, p_chest.y, sh_z - height * 0.22))
		p_hand_tip_l = Vector((sym_x + height * 0.33, p_chest.y, sh_z - height * 0.27))

	resolved_arch = archetype
	if archetype == "AUTO":
		if extra_arm_pairs > 0:
			resolved_arch = "MULTI_ARM"
		elif tentacle_count > 0:
			resolved_arch = "RADIAL"
		else:
			resolved_arch = "HUMANOID"

	def _mirror_canon(v):
		return Vector((2.0 * sym_x - v.x, v.y, v.z))

	pointers = [
		_make_pointer("root", "Root", "ROOT", "C", None, to_world(p_root)),
		_make_pointer("hips", "Hips", "CORE", "C", "root", to_world(p_hips)),
		_make_pointer("spine", "Spine", "CORE", "C", "hips", to_world(p_spine)),
		_make_pointer("chest", "Chest", "CORE", "C", "spine", to_world(p_chest)),
		_make_pointer("neck", "Neck", "CORE", "C", "chest", to_world(p_neck)),
		_make_pointer("head", "Head", "CORE", "C", "neck", to_world(p_head)),
		_make_pointer("head_tip", "Head Tip", "END", "C", "head", to_world(p_head_tip)),
	]

	for side, fn in (("L", lambda v: v.copy()), ("R", _mirror_canon)):
		s = side.lower()
		pointers.extend([
			_make_pointer(f"shoulder_{s}", f"Shoulder.{side}", "JOINT", side, "chest", to_world(fn(p_sh_l))),
			_make_pointer(f"elbow_{s}", f"Elbow.{side}", "JOINT", side, f"shoulder_{s}", to_world(fn(p_el_l)), pole_dir=dir_to_world((0.0, 1.0, 0.0))),
			_make_pointer(f"wrist_{s}", f"Wrist.{side}", "JOINT", side, f"elbow_{s}", to_world(fn(p_wr_l))),
			_make_pointer(f"hand_tip_{s}", f"HandTip.{side}", "END", side, f"wrist_{s}", to_world(fn(p_hand_tip_l))),
			_make_pointer(f"thigh_{s}", f"Thigh.{side}", "JOINT", side, "hips", to_world(fn(p_thigh_l))),
			_make_pointer(f"knee_{s}", f"Knee.{side}", "JOINT", side, f"thigh_{s}", to_world(fn(p_knee_l)), pole_dir=dir_to_world((0.0, -1.0, 0.0))),
			_make_pointer(f"ankle_{s}", f"Ankle.{side}", "JOINT", side, f"knee_{s}", to_world(fn(p_ankle_l))),
			_make_pointer(f"foot_tip_{s}", f"ToeTip.{side}", "END", side, f"ankle_{s}", to_world(fn(p_foot_tip_l))),
		])

	for pair_idx in range(1, max(0, int(extra_arm_pairs)) + 1):
		dz = -height * 0.09 * pair_idx
		for side, fn in (("L", lambda v: v.copy()), ("R", _mirror_canon)):
			s = side.lower()
			pfx = f"arm{pair_idx + 1}_{s}"
			pointers.extend([
				_make_pointer(f"{pfx}_sh", f"Arm{pair_idx + 1}_Shoulder.{side}", "JOINT", side, "spine", to_world(fn(p_sh_l) + Vector((0, 0, dz))), extra_chain=True),
				_make_pointer(f"{pfx}_el", f"Arm{pair_idx + 1}_Elbow.{side}", "JOINT", side, f"{pfx}_sh", to_world(fn(p_el_l) + Vector((0, 0, dz))), pole_dir=dir_to_world((0.0, 1.0, 0.0)), extra_chain=True),
				_make_pointer(f"{pfx}_wr", f"Arm{pair_idx + 1}_Wrist.{side}", "JOINT", side, f"{pfx}_el", to_world(fn(p_wr_l) + Vector((0, 0, dz))), extra_chain=True),
				_make_pointer(f"{pfx}_tip", f"Arm{pair_idx + 1}_Tip.{side}", "END", side, f"{pfx}_wr", to_world(fn(p_hand_tip_l) + Vector((0, 0, dz))), extra_chain=True),
			])

	n_tent = max(0, int(tentacle_count))
	n_seg = max(2, int(tentacle_segments))
	for ti in range(n_tent):
		angle = (2.0 * math.pi * ti / n_tent) + (math.pi * 0.5 if n_tent == 1 else 0.0)
		dir_xy = Vector((math.cos(angle), math.sin(angle), 0.0))
		parent_id = "hips"
		for si in range(n_seg):
			frac = (si + 1) / float(n_seg)
			pt = p_hips + dir_xy * (height * 0.34 * frac) + Vector((0.0, 0.0, -height * 0.16 * (frac ** 1.4)))
			is_end = (si == n_seg - 1)
			pid = f"tentacle_{ti + 1}_{'tip' if is_end else si + 1}"
			lbl = f"Tentacle{ti + 1}_{'Tip' if is_end else si + 1}"
			pointers.append(_make_pointer(pid, lbl, "END" if is_end else "JOINT", "X", parent_id, to_world(pt), extra_chain=True))
			parent_id = pid

	meta = {
		"archetype": resolved_arch,
		"height": height,
		"sym_x": bounds["center"].x,
		"floor_z": bounds["floor_z"],
		"mid_y": bounds["center"].y,
		"center": bounds["center"].copy(),
		"facing_yaw": facing_yaw_deg,
		"pivot": pivot,
		"rot_to_canon": rot_to_canon,
		"rot_to_world": rot_to_world,
		"canon_sym_x": sym_x,
	}
	return pointers, meta


def generate_hand_foot_pointers(body_pointers, meta, include_fingers=True, include_toes=False):
	"""Stage 3: Generate Finger and/or Toe pointers anchored cleanly to confirmed Wrist/Ankle joints."""
	by_id = {p["id"]: p for p in body_pointers}
	h = meta["height"]
	rot_to_world = meta["rot_to_world"]
	fwd = (rot_to_world @ Vector((0.0, -1.0, 0.0))).normalized()
	out_ptrs = []

	if include_fingers:
		for side in ("L", "R"):
			s = side.lower()
			wr = by_id.get(f"wrist_{s}")
			ht = by_id.get(f"hand_tip_{s}")
			if wr is None or ht is None:
				continue
			hand_vec = ht["pos"] - wr["pos"]
			f_len = max(h * 0.045, hand_vec.length)
			f_dir = hand_vec.normalized() if hand_vec.length > 1e-4 else (rot_to_world @ Vector((1.0 if side == "L" else -1.0, 0.0, 0.0)))
			for fi, fname in enumerate(("Thumb", "Index", "Middle", "Ring", "Pinky")):
				spread = (fi - 2) * (h * 0.008)
				base = wr["pos"] + f_dir * (f_len * 0.45) + fwd * (-spread)
				mid = base + f_dir * (f_len * 0.30)
				tip = mid + f_dir * (f_len * 0.25)
				fid = f"finger_{fname.lower()}_{s}"
				out_ptrs.extend([
					_make_pointer(f"{fid}_1", f"{fname}1.{side}", "JOINT", side, f"wrist_{s}", base, group="FINGERS"),
					_make_pointer(f"{fid}_2", f"{fname}2.{side}", "JOINT", side, f"{fid}_1", mid, group="FINGERS"),
					_make_pointer(f"{fid}_tip", f"{fname}Tip.{side}", "END", side, f"{fid}_2", tip, group="FINGERS"),
				])

	if include_toes:
		side_axis = (rot_to_world @ Vector((1.0, 0.0, 0.0))).normalized()
		for side in ("L", "R"):
			s = side.lower()
			ak = by_id.get(f"ankle_{s}")
			ft = by_id.get(f"foot_tip_{s}")
			if ak is None or ft is None:
				continue
			toe_base = ak["pos"].lerp(ft["pos"], 0.65)
			sign = 1.0 if side == "L" else -1.0
			for ti, tname in enumerate(("BigToe", "MidToe", "PinkyToe")):
				off = side_axis * ((ti - 1) * (h * 0.010) * sign)
				tb = toe_base + off
				tt = tb + fwd * (h * 0.026)
				tid = f"toe_{tname.lower()}_{s}"
				out_ptrs.extend([
					_make_pointer(f"{tid}_1", f"{tname}.{side}", "JOINT", side, f"ankle_{s}", tb, group="TOES"),
					_make_pointer(f"{tid}_tip", f"{tname}Tip.{side}", "END", side, f"{tid}_1", tt, group="TOES"),
				])

	return out_ptrs


def mirror_world_point(pos, meta):
	"""Mirror a world-space point cleanly across the character's confirmed symmetry plane."""
	pivot = meta["pivot"]
	r_c = meta["rot_to_canon"]
	r_w = meta["rot_to_world"]
	csx = meta["canon_sym_x"]
	local_p = r_c @ (pos - pivot)
	mir_local = Vector((2.0 * csx - local_p.x, local_p.y, local_p.z))
	return pivot + (r_w @ mir_local)


def save_pattern_memory(name, pointers, meta):
	"""Save normalized topological pointer ratios to JSON so future similar characters snap accurately."""
	os.makedirs(_PATTERNS_DIR, exist_ok=True)
	safe = "".join(c if c.isalnum() or c in "_-" else "_" for c in name.strip()) or "CustomPattern"
	h = max(1e-4, float(meta.get("height", 1.0)))
	pivot = meta["pivot"]
	r_c = meta["rot_to_canon"]

	data = {
		"name": name,
		"archetype": meta.get("archetype", "HUMANOID"),
		"pointers": [
			{
				"id": p["id"],
				"label": p["label"],
				"type": p["type"],
				"side": p["side"],
				"parent": p["parent"],
				"group": p.get("group", "BODY"),
				"rel": list((r_c @ (p["pos"] - pivot)) / h),
				"pole_dir": list(p["pole_dir"]) if p["pole_dir"] is not None else None,
				"extra_chain": bool(p.get("extra_chain", False)),
			}
			for p in pointers
		],
	}
	path = os.path.join(_PATTERNS_DIR, f"{safe}.json")
	with open(path, "w", encoding="utf-8") as fh:
		json.dump(data, fh, indent=2)
	return path
