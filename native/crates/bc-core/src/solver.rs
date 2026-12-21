//! Dynamic Pattern Auto-Rigger solver in native Rust.
//!
//! Performs canonical-space orientation normalization, body-only joint seeding,
//! Stage 3 finger/toe chain generation, live X-symmetry mirroring, pattern memory
//! persistence, and full Blender-ready `RigSpec` construction.

use crate::math3d::Vec3;
use bc_ipc::{
	Archetype, BoneSpec, CharacterMeta, ConstraintSpec, MeshData, PointerGroup, PointerKind,
	PointerSide, RigConfig, RigPointer, RigSpec,
};
use std::collections::HashMap;
use std::f32::consts::PI;
use std::path::PathBuf;

/// Limb pointer IDs eligible for smooth midpoint Twist helper bones.
const TWIST_CANDIDATES: &[&str] = &[
	"shoulder_l",
	"elbow_l",
	"shoulder_r",
	"elbow_r",
	"thigh_l",
	"knee_l",
	"thigh_r",
	"knee_r",
];

/// Compute a quantile in `[0.0, 1.0]` from a slice of floats without mutating the caller's data.
fn percentile(values: &[f32], q: f32) -> f32 {
	if values.is_empty() {
		return 0.0;
	}
	let mut sorted = values.to_vec();
	sorted.sort_by(|a, b| a.total_cmp(b));
	let idx = (((sorted.len() - 1) as f32) * q).round() as usize;
	sorted[idx.min(sorted.len() - 1)]
}

/// Mean of a slice of vectors, returning `fallback` when empty.
fn mean_vec(verts: &[Vec3], fallback: Vec3) -> Vec3 {
	if verts.is_empty() {
		return fallback;
	}
	let mut acc = Vec3::ZERO;
	for &v in verts {
		acc = acc + v;
	}
	acc / (verts.len() as f32)
}

/// Construct a `RigPointer` with clean defaults.
#[allow(clippy::too_many_arguments)]
fn make_pointer(
	id: impl Into<String>,
	label: impl Into<String>,
	kind: PointerKind,
	side: PointerSide,
	parent: Option<&str>,
	pos: Vec3,
	pole_dir: Option<Vec3>,
	extra_chain: bool,
	group: PointerGroup,
) -> RigPointer {
	RigPointer {
		id: id.into(),
		label: label.into(),
		kind,
		side,
		parent: parent.map(str::to_string),
		pos: pos.to_array(),
		pole_dir: pole_dir.map(Vec3::to_array),
		extra_chain,
		group,
	}
}

/// Compute basic world-space bounds for Stage 1 Front Check and framing.
pub fn compute_bounds(vertices: &[[f32; 3]]) -> (f32, f32, Vec3) {
	if vertices.is_empty() {
		return (1.8, 0.0, Vec3::new(0.0, 0.0, 0.9));
	}
	let mut xs = Vec::with_capacity(vertices.len());
	let mut ys = Vec::with_capacity(vertices.len());
	let mut min_z = f32::INFINITY;
	let mut max_z = f32::NEG_INFINITY;
	for &[x, y, z] in vertices {
		xs.push(x);
		ys.push(y);
		if z < min_z {
			min_z = z;
		}
		if z > max_z {
			max_z = z;
		}
	}
	let height = (max_z - min_z).max(0.05);
	let cx = 0.5 * (percentile(&xs, 0.05) + percentile(&xs, 0.95));
	let cy = 0.5 * (percentile(&ys, 0.05) + percentile(&ys, 0.95));
	(height, min_z, Vec3::new(cx, cy, min_z + height * 0.5))
}

/// Extract clean, non-overshooting Stage 2 Body pointers in the confirmed Front orientation.
pub fn detect_body_pointers(
	vertices: &[[f32; 3]],
	facing_yaw_deg: f32,
	config: &RigConfig,
) -> (Vec<RigPointer>, CharacterMeta) {
	if vertices.is_empty() {
		return (Vec::new(), CharacterMeta::default());
	}

	let (bounds_h, bounds_floor_z, bounds_center) = compute_bounds(vertices);
	let pivot = Vec3::new(bounds_center.x, bounds_center.y, bounds_floor_z);
	let yaw_rad = facing_yaw_deg.to_radians();

	let to_canon = |v: Vec3| -> Vec3 { (v - pivot).rotate_z(-yaw_rad) };
	let to_world = |v: Vec3| -> Vec3 { pivot + v.rotate_z(yaw_rad) };
	let dir_to_world = |d: Vec3| -> Vec3 { d.rotate_z(yaw_rad).normalized() };

	let verts: Vec<Vec3> = vertices
		.iter()
		.map(|&a| to_canon(Vec3::from_array(a)))
		.collect();

	let mut min_z = f32::INFINITY;
	let mut max_z = f32::NEG_INFINITY;
	let mut xs = Vec::with_capacity(verts.len());
	let mut ys = Vec::with_capacity(verts.len());
	for &v in &verts {
		xs.push(v.x);
		ys.push(v.y);
		min_z = min_z.min(v.z);
		max_z = max_z.max(v.z);
	}
	let height = (max_z - min_z).max(0.05);
	let sym_x = 0.5 * (percentile(&xs, 0.15) + percentile(&xs, 0.85));
	let mid_y = 0.5 * (percentile(&ys, 0.10) + percentile(&ys, 0.90));

	// Partition vertices into 44 horizontal height slices for crotch/neck detection.
	const N_SLICES: usize = 44;
	let mut slices: Vec<Vec<Vec3>> = vec![Vec::new(); N_SLICES];
	for &v in &verts {
		let u = (v.z - min_z) / height;
		let idx = ((u * N_SLICES as f32) as isize).clamp(0, (N_SLICES - 1) as isize) as usize;
		slices[idx].push(v);
	}

	// 1. Lower-body leg envelope in u in [0.06, 0.38] (well below hands).
	let low_abs_x: Vec<f32> = verts
		.iter()
		.filter(|v| {
			let u = (v.z - min_z) / height;
			(0.06..=0.38).contains(&u)
		})
		.map(|v| (v.x - sym_x).abs())
		.collect();
	let leg_outer_x = if low_abs_x.is_empty() {
		height * 0.12
	} else {
		percentile(&low_abs_x, 0.98).min(height * 0.22)
	}
	.max(height * 0.05);

	// Crotch height: highest slice in [0.18, 0.56] with a clear center gap between legs.
	let mut crotch_u: f32 = 0.46;
	let gap_eps = (height * 0.006).max(leg_outer_x * 0.06);
	let start_slice = (N_SLICES as f32 * 0.18) as usize;
	let end_slice = (N_SLICES as f32 * 0.56) as usize;
	for (i, slice) in slices.iter().enumerate().take(end_slice).skip(start_slice) {
		let band: Vec<Vec3> = slice
			.iter()
			.copied()
			.filter(|v| (v.x - sym_x).abs() <= leg_outer_x * 1.1)
			.collect();
		if band.len() < 6 {
			continue;
		}
		let in_gap = band
			.iter()
			.filter(|v| (v.x - sym_x).abs() < gap_eps)
			.count();
		if in_gap <= ((band.len() as f32 * 0.025) as usize).max(1) {
			crotch_u = ((i as f32 + 1.0) / N_SLICES as f32).min(0.56);
		}
	}

	// 2. Ribcage / torso half-width between waist and mid-chest.
	let torso_cap_x = (leg_outer_x * 1.30).max(height * 0.125);
	let waist_abs_x: Vec<f32> = verts
		.iter()
		.filter(|v| {
			let u = (v.z - min_z) / height;
			u >= crotch_u + 0.08 && u <= crotch_u + 0.26 && (v.x - sym_x).abs() <= torso_cap_x
		})
		.map(|v| (v.x - sym_x).abs())
		.collect();
	let rib_half_w = if waist_abs_x.is_empty() {
		height * 0.095
	} else {
		percentile(&waist_abs_x, 0.92)
	}
	.clamp(height * 0.055, height * 0.15);

	// Neck pinch: narrowest central slice between 74% and 91% height.
	let mut neck_u: f32 = 0.84;
	let mut best_neck_w = f32::INFINITY;
	let neck_lo = (N_SLICES as f32 * 0.74) as usize;
	let neck_hi = (N_SLICES as f32 * 0.91) as usize;
	for (i, slice) in slices.iter().enumerate().take(neck_hi).skip(neck_lo) {
		let mut min_bx = f32::INFINITY;
		let mut max_bx = f32::NEG_INFINITY;
		let mut count = 0usize;
		for v in slice {
			if (v.x - sym_x).abs() <= rib_half_w * 1.25 {
				min_bx = min_bx.min(v.x);
				max_bx = max_bx.max(v.x);
				count += 1;
			}
		}
		if count >= 4 {
			let bw = max_bx - min_bx;
			if bw < best_neck_w {
				best_neck_w = bw;
				neck_u = (i as f32 + 0.5) / N_SLICES as f32;
			}
		}
	}
	let shoulder_u = (neck_u - 0.055).max(crotch_u + 0.22);

	// 3. Core Spine centerline from central torso centroids.
	let core_pt = |u_target: f32, half_band: f32| -> Vec3 {
		let z0 = min_z + (u_target - half_band) * height;
		let z1 = min_z + (u_target + half_band) * height;
		let cand: Vec<Vec3> = verts
			.iter()
			.copied()
			.filter(|v| v.z >= z0 && v.z <= z1 && (v.x - sym_x).abs() <= rib_half_w * 0.85)
			.collect();
		let c = mean_vec(&cand, Vec3::new(sym_x, mid_y, min_z + u_target * height));
		Vec3::new(sym_x, c.y, min_z + u_target * height)
	};

	let hips_u = (crotch_u + 0.035).min(0.60);
	let spine_u = hips_u + (shoulder_u - hips_u) * 0.40;
	let chest_u = hips_u + (shoulder_u - hips_u) * 0.76;
	let head_u = (neck_u + (1.0 - neck_u) * 0.44).min(0.95);

	let p_root = Vec3::new(sym_x, core_pt(0.08, 0.022).y, min_z);
	let p_hips = core_pt(hips_u, 0.022);
	let p_spine = core_pt(spine_u, 0.022);
	let p_chest = core_pt(chest_u, 0.022);
	let p_neck = core_pt(neck_u, 0.022);
	let p_head = core_pt(head_u, 0.022);
	let p_head_tip = Vec3::new(sym_x, p_head.y, max_z - height * 0.015);

	// 4. Left Leg joints from left-side lower-body vertex slices.
	let leg_pt_l = |u_target: f32| -> Vec3 {
		let z0 = min_z + (u_target - 0.025) * height;
		let z1 = min_z + (u_target + 0.025) * height;
		let cand: Vec<Vec3> = verts
			.iter()
			.copied()
			.filter(|v| {
				v.z >= z0
					&& v.z <= z1
					&& (v.x - sym_x) > 0.002
					&& (v.x - sym_x) <= leg_outer_x * 1.05
			})
			.collect();
		let fallback = Vec3::new(
			sym_x + leg_outer_x * 0.52,
			p_hips.y,
			min_z + u_target * height,
		);
		let c = mean_vec(&cand, fallback);
		Vec3::new(c.x, c.y, min_z + u_target * height)
	};

	let thigh_u = (crotch_u - 0.012).max(0.24);
	let knee_u = crotch_u * 0.53;
	let ankle_u = (crotch_u * 0.105).max(0.036);

	let p_thigh_l = leg_pt_l(thigh_u);
	let p_knee_l = leg_pt_l(knee_u);
	let p_ankle_l = leg_pt_l(ankle_u);

	let foot_ys: Vec<f32> = verts
		.iter()
		.filter(|v| {
			(v.z - min_z) <= height * 0.065
				&& (v.x - sym_x) > 0.002
				&& (v.x - sym_x) <= leg_outer_x * 1.15
		})
		.map(|v| v.y)
		.collect();
	let p_foot_tip_l = if !foot_ys.is_empty() {
		Vec3::new(
			p_ankle_l.x,
			percentile(&foot_ys, 0.05),
			min_z + height * 0.015,
		)
	} else {
		Vec3::new(
			p_ankle_l.x,
			p_ankle_l.y - height * 0.075,
			min_z + height * 0.015,
		)
	};

	// 5. Left Arm joints directly along arm geometry outside the ribcage.
	let arm_gate_x = rib_half_w * 1.05;
	let left_arm_verts: Vec<Vec3> = verts
		.iter()
		.copied()
		.filter(|v| (v.x - sym_x) > arm_gate_x && (v.z - min_z) >= (crotch_u - 0.14) * height)
		.collect();

	let sh_z = min_z + shoulder_u * height;
	let (p_sh_l, p_el_l, p_wr_l, p_hand_tip_l) = if left_arm_verts.len() >= 8 {
		let sh_cand: Vec<Vec3> = left_arm_verts
			.iter()
			.copied()
			.filter(|v| {
				(v.x - sym_x) <= arm_gate_x + height * 0.045
					&& ((v.z - min_z) / height - shoulder_u).abs() <= 0.055
			})
			.collect();
		let sh_raw = mean_vec(&sh_cand, Vec3::new(sym_x + arm_gate_x, p_chest.y, sh_z));
		let sh = Vec3::new(sym_x + rib_half_w * 0.96, sh_raw.y, sh_raw.z);

		let mut arm_dists: Vec<(f32, Vec3)> = left_arm_verts
			.iter()
			.map(|&v| ((v - sh).length(), v))
			.collect();
		arm_dists.sort_by(|a, b| a.0.total_cmp(&b.0));
		let tip_idx = ((arm_dists.len() as f32 * 0.98) as usize).min(arm_dists.len() - 1);
		let tip_v = arm_dists[tip_idx].1;
		let arm_vec = tip_v - sh;
		let arm_len = arm_vec.length().max(1e-4);
		let arm_dir = arm_vec / arm_len;

		let arm_band = |t_frac: f32, half_w: f32| -> Vec3 {
			let t0 = (t_frac - half_w) * arm_len;
			let t1 = (t_frac + half_w) * arm_len;
			let band: Vec<Vec3> = left_arm_verts
				.iter()
				.copied()
				.filter(|&v| {
					let proj = (v - sh).dot(arm_dir);
					proj >= t0 && proj <= t1
				})
				.collect();
			mean_vec(&band, sh + arm_dir * (t_frac * arm_len))
		};

		(
			sh,
			arm_band(0.42, 0.05),
			arm_band(0.79, 0.04),
			arm_band(0.96, 0.04),
		)
	} else {
		(
			Vec3::new(sym_x + rib_half_w * 0.96, p_chest.y, sh_z),
			Vec3::new(
				sym_x + height * 0.20,
				p_chest.y + height * 0.01,
				sh_z - height * 0.11,
			),
			Vec3::new(sym_x + height * 0.28, p_chest.y, sh_z - height * 0.22),
			Vec3::new(sym_x + height * 0.33, p_chest.y, sh_z - height * 0.27),
		)
	};

	let resolved_archetype = match config.archetype {
		Archetype::Auto => {
			if config.extra_arm_pairs > 0 {
				Archetype::MultiArm
			} else if config.tentacle_count > 0 {
				Archetype::Radial
			} else {
				Archetype::Humanoid
			}
		}
		explicit => explicit,
	};

	let mirror_canon = |v: Vec3| -> Vec3 { Vec3::new(2.0 * sym_x - v.x, v.y, v.z) };

	let mut pointers = vec![
		make_pointer(
			"root",
			"Root",
			PointerKind::Root,
			PointerSide::C,
			None,
			to_world(p_root),
			None,
			false,
			PointerGroup::Body,
		),
		make_pointer(
			"hips",
			"Hips",
			PointerKind::Core,
			PointerSide::C,
			Some("root"),
			to_world(p_hips),
			None,
			false,
			PointerGroup::Body,
		),
		make_pointer(
			"spine",
			"Spine",
			PointerKind::Core,
			PointerSide::C,
			Some("hips"),
			to_world(p_spine),
			None,
			false,
			PointerGroup::Body,
		),
		make_pointer(
			"chest",
			"Chest",
			PointerKind::Core,
			PointerSide::C,
			Some("spine"),
			to_world(p_chest),
			None,
			false,
			PointerGroup::Body,
		),
		make_pointer(
			"neck",
			"Neck",
			PointerKind::Core,
			PointerSide::C,
			Some("chest"),
			to_world(p_neck),
			None,
			false,
			PointerGroup::Body,
		),
		make_pointer(
			"head",
			"Head",
			PointerKind::Core,
			PointerSide::C,
			Some("neck"),
			to_world(p_head),
			None,
			false,
			PointerGroup::Body,
		),
		make_pointer(
			"head_tip",
			"Head Tip",
			PointerKind::End,
			PointerSide::C,
			Some("head"),
			to_world(p_head_tip),
			None,
			false,
			PointerGroup::Body,
		),
	];

	for (side, s_upper, s_lower, mirror) in [
		(PointerSide::L, "L", "l", false),
		(PointerSide::R, "R", "r", true),
	] {
		let map_pt = |v: Vec3| {
			if mirror {
				to_world(mirror_canon(v))
			} else {
				to_world(v)
			}
		};
		pointers.extend([
			make_pointer(
				format!("shoulder_{s_lower}"),
				format!("Shoulder.{s_upper}"),
				PointerKind::Joint,
				side,
				Some("chest"),
				map_pt(p_sh_l),
				None,
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("elbow_{s_lower}"),
				format!("Elbow.{s_upper}"),
				PointerKind::Joint,
				side,
				Some(&format!("shoulder_{s_lower}")),
				map_pt(p_el_l),
				Some(dir_to_world(Vec3::new(0.0, 1.0, 0.0))),
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("wrist_{s_lower}"),
				format!("Wrist.{s_upper}"),
				PointerKind::Joint,
				side,
				Some(&format!("elbow_{s_lower}")),
				map_pt(p_wr_l),
				None,
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("hand_tip_{s_lower}"),
				format!("HandTip.{s_upper}"),
				PointerKind::End,
				side,
				Some(&format!("wrist_{s_lower}")),
				map_pt(p_hand_tip_l),
				None,
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("thigh_{s_lower}"),
				format!("Thigh.{s_upper}"),
				PointerKind::Joint,
				side,
				Some("hips"),
				map_pt(p_thigh_l),
				None,
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("knee_{s_lower}"),
				format!("Knee.{s_upper}"),
				PointerKind::Joint,
				side,
				Some(&format!("thigh_{s_lower}")),
				map_pt(p_knee_l),
				Some(dir_to_world(Vec3::new(0.0, -1.0, 0.0))),
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("ankle_{s_lower}"),
				format!("Ankle.{s_upper}"),
				PointerKind::Joint,
				side,
				Some(&format!("knee_{s_lower}")),
				map_pt(p_ankle_l),
				None,
				false,
				PointerGroup::Body,
			),
			make_pointer(
				format!("foot_tip_{s_lower}"),
				format!("ToeTip.{s_upper}"),
				PointerKind::End,
				side,
				Some(&format!("ankle_{s_lower}")),
				map_pt(p_foot_tip_l),
				None,
				false,
				PointerGroup::Body,
			),
		]);
	}

	// Optional extra arm pairs (Multi-Arm archetype).
	for pair_idx in 1..=config.extra_arm_pairs {
		let dz = -height * 0.09 * (pair_idx as f32);
		for (side, s_upper, s_lower, mirror) in [
			(PointerSide::L, "L", "l", false),
			(PointerSide::R, "R", "r", true),
		] {
			let pfx = format!("arm{}_{s_lower}", pair_idx + 1);
			let map_pt = |v: Vec3| {
				let base = if mirror { mirror_canon(v) } else { v };
				to_world(base + Vec3::new(0.0, 0.0, dz))
			};
			pointers.extend([
				make_pointer(
					format!("{pfx}_sh"),
					format!("Arm{}_Shoulder.{s_upper}", pair_idx + 1),
					PointerKind::Joint,
					side,
					Some("spine"),
					map_pt(p_sh_l),
					None,
					true,
					PointerGroup::Body,
				),
				make_pointer(
					format!("{pfx}_el"),
					format!("Arm{}_Elbow.{s_upper}", pair_idx + 1),
					PointerKind::Joint,
					side,
					Some(&format!("{pfx}_sh")),
					map_pt(p_el_l),
					Some(dir_to_world(Vec3::new(0.0, 1.0, 0.0))),
					true,
					PointerGroup::Body,
				),
				make_pointer(
					format!("{pfx}_wr"),
					format!("Arm{}_Wrist.{s_upper}", pair_idx + 1),
					PointerKind::Joint,
					side,
					Some(&format!("{pfx}_el")),
					map_pt(p_wr_l),
					None,
					true,
					PointerGroup::Body,
				),
				make_pointer(
					format!("{pfx}_tip"),
					format!("Arm{}_Tip.{s_upper}", pair_idx + 1),
					PointerKind::End,
					side,
					Some(&format!("{pfx}_wr")),
					map_pt(p_hand_tip_l),
					None,
					true,
					PointerGroup::Body,
				),
			]);
		}
	}

	// Optional tentacles / tails (Radial archetype).
	let n_tent = config.tentacle_count as usize;
	let n_seg = (config.tentacle_segments as usize).max(2);
	for ti in 0..n_tent {
		let angle =
			(2.0 * PI * (ti as f32) / (n_tent as f32)) + if n_tent == 1 { PI * 0.5 } else { 0.0 };
		let dir_xy = Vec3::new(angle.cos(), angle.sin(), 0.0);
		let mut parent_id = String::from("hips");
		for si in 0..n_seg {
			let frac = (si + 1) as f32 / (n_seg as f32);
			let pt = p_hips
				+ dir_xy * (height * 0.34 * frac)
				+ Vec3::new(0.0, 0.0, -height * 0.16 * frac.powf(1.4));
			let is_end = si == n_seg - 1;
			let suffix = if is_end {
				"tip".to_string()
			} else {
				(si + 1).to_string()
			};
			let pid = format!("tentacle_{}_{suffix}", ti + 1);
			let lbl = format!(
				"Tentacle{}_{}",
				ti + 1,
				if is_end {
					"Tip".to_string()
				} else {
					(si + 1).to_string()
				}
			);
			pointers.push(make_pointer(
				pid.clone(),
				lbl,
				if is_end {
					PointerKind::End
				} else {
					PointerKind::Joint
				},
				PointerSide::X,
				Some(&parent_id),
				to_world(pt),
				None,
				true,
				PointerGroup::Body,
			));
			parent_id = pid;
		}
	}

	let meta = CharacterMeta {
		resolved_archetype,
		height: bounds_h,
		floor_z: bounds_floor_z,
		center: bounds_center.to_array(),
		facing_yaw: facing_yaw_deg,
		canon_sym_x: sym_x,
	};
	(pointers, meta)
}

/// Stage 3: Generate Finger and/or Toe pointers anchored to confirmed Wrist/Ankle joints.
pub fn generate_hand_foot_pointers(
	body_pointers: &[RigPointer],
	meta: &CharacterMeta,
	include_fingers: bool,
	include_toes: bool,
) -> Vec<RigPointer> {
	let by_id: HashMap<&str, &RigPointer> =
		body_pointers.iter().map(|p| (p.id.as_str(), p)).collect();
	let h = meta.height;
	let yaw_rad = meta.facing_yaw.to_radians();
	let fwd = Vec3::new(0.0, -1.0, 0.0).rotate_z(yaw_rad).normalized();
	let side_axis = Vec3::new(1.0, 0.0, 0.0).rotate_z(yaw_rad).normalized();
	let mut out = Vec::new();

	if include_fingers {
		for (side, s_upper, s_lower, sign) in [
			(PointerSide::L, "L", "l", 1.0f32),
			(PointerSide::R, "R", "r", -1.0f32),
		] {
			let (Some(wr), Some(ht)) = (
				by_id.get(format!("wrist_{s_lower}").as_str()),
				by_id.get(format!("hand_tip_{s_lower}").as_str()),
			) else {
				continue;
			};
			let wr_pos = Vec3::from_array(wr.pos);
			let ht_pos = Vec3::from_array(ht.pos);
			let hand_vec = ht_pos - wr_pos;
			let f_len = hand_vec.length().max(h * 0.045);
			let f_dir = if hand_vec.length() > 1e-4 {
				hand_vec.normalized()
			} else {
				side_axis * sign
			};
			for (fi, fname) in ["Thumb", "Index", "Middle", "Ring", "Pinky"]
				.iter()
				.enumerate()
			{
				let spread = (fi as f32 - 2.0) * (h * 0.008);
				let base = wr_pos + f_dir * (f_len * 0.45) + fwd * (-spread);
				let mid = base + f_dir * (f_len * 0.30);
				let tip = mid + f_dir * (f_len * 0.25);
				let fid = format!("finger_{}_{s_lower}", fname.to_ascii_lowercase());
				let wr_id = format!("wrist_{s_lower}");
				out.extend([
					make_pointer(
						format!("{fid}_1"),
						format!("{fname}1.{s_upper}"),
						PointerKind::Joint,
						side,
						Some(&wr_id),
						base,
						None,
						false,
						PointerGroup::Fingers,
					),
					make_pointer(
						format!("{fid}_2"),
						format!("{fname}2.{s_upper}"),
						PointerKind::Joint,
						side,
						Some(&format!("{fid}_1")),
						mid,
						None,
						false,
						PointerGroup::Fingers,
					),
					make_pointer(
						format!("{fid}_tip"),
						format!("{fname}Tip.{s_upper}"),
						PointerKind::End,
						side,
						Some(&format!("{fid}_2")),
						tip,
						None,
						false,
						PointerGroup::Fingers,
					),
				]);
			}
		}
	}

	if include_toes {
		for (side, s_upper, s_lower, sign) in [
			(PointerSide::L, "L", "l", 1.0f32),
			(PointerSide::R, "R", "r", -1.0f32),
		] {
			let (Some(ak), Some(ft)) = (
				by_id.get(format!("ankle_{s_lower}").as_str()),
				by_id.get(format!("foot_tip_{s_lower}").as_str()),
			) else {
				continue;
			};
			let ak_pos = Vec3::from_array(ak.pos);
			let ft_pos = Vec3::from_array(ft.pos);
			let toe_base = ak_pos.lerp(ft_pos, 0.65);
			for (ti, tname) in ["BigToe", "MidToe", "PinkyToe"].iter().enumerate() {
				let off = side_axis * ((ti as f32 - 1.0) * (h * 0.010) * sign);
				let tb = toe_base + off;
				let tt = tb + fwd * (h * 0.026);
				let tid = format!("toe_{}_{s_lower}", tname.to_ascii_lowercase());
				let ak_id = format!("ankle_{s_lower}");
				out.extend([
					make_pointer(
						format!("{tid}_1"),
						format!("{tname}.{s_upper}"),
						PointerKind::Joint,
						side,
						Some(&ak_id),
						tb,
						None,
						false,
						PointerGroup::Toes,
					),
					make_pointer(
						format!("{tid}_tip"),
						format!("{tname}Tip.{s_upper}"),
						PointerKind::End,
						side,
						Some(&format!("{tid}_1")),
						tt,
						None,
						false,
						PointerGroup::Toes,
					),
				]);
			}
		}
	}

	out
}

/// Mirror a world-space point across the character's confirmed symmetry plane.
pub fn mirror_world_point(pos: Vec3, meta: &CharacterMeta) -> Vec3 {
	let pivot = Vec3::new(meta.center[0], meta.center[1], meta.floor_z);
	let yaw_rad = meta.facing_yaw.to_radians();
	let local = (pos - pivot).rotate_z(-yaw_rad);
	let mirrored = Vec3::new(2.0 * meta.canon_sym_x - local.x, local.y, local.z);
	pivot + mirrored.rotate_z(yaw_rad)
}

/// Find the paired L/R mirror pointer ID for a given pointer ID.
pub fn mirror_pointer_id(id: &str) -> Option<String> {
	if let Some(stem) = id.strip_suffix("_l") {
		return Some(format!("{stem}_r"));
	}
	if let Some(stem) = id.strip_suffix("_r") {
		return Some(format!("{stem}_l"));
	}
	if id.contains("_l_") {
		return Some(id.replacen("_l_", "_r_", 1));
	}
	if id.contains("_r_") {
		return Some(id.replacen("_r_", "_l_", 1));
	}
	None
}

/// Build the complete Blender-ready `RigSpec` from the active pointers and config.
pub fn build_rig_spec(pointers: &[RigPointer], config: &RigConfig, rig_name: &str) -> RigSpec {
	if pointers.is_empty() {
		return RigSpec {
			rig_name: rig_name.to_string(),
			auto_bind_weights: config.auto_bind_weights,
			bones: Vec::new(),
			constraints: Vec::new(),
		};
	}

	let by_id: HashMap<&str, &RigPointer> = pointers.iter().map(|p| (p.id.as_str(), p)).collect();
	let mut children_map: HashMap<&str, Vec<&RigPointer>> = HashMap::new();
	for p in pointers {
		if let Some(pid) = p.parent.as_deref() {
			children_map.entry(pid).or_default().push(p);
		}
	}

	let mut bones: Vec<BoneSpec> = Vec::new();
	let mut constraints: Vec<ConstraintSpec> = Vec::new();
	let mut created_name: HashMap<String, String> = HashMap::new();

	// 1. Dedicated RootBone at the floor pointer.
	let root_pos = by_id
		.get("root")
		.map(|p| Vec3::from_array(p.pos))
		.unwrap_or(Vec3::ZERO);
	bones.push(BoneSpec {
		name: "RootBone".to_string(),
		head: root_pos.to_array(),
		tail: (root_pos + Vec3::new(0.0, 0.35, 0.0)).to_array(),
		parent: None,
		deform: false,
		roll_axis: None,
		collection: "Deform".to_string(),
	});
	created_name.insert("root".to_string(), "RootBone".to_string());

	// 2. Recursive top-down traversal to generate Deform + optional Twist bones.
	#[allow(clippy::too_many_arguments)]
	fn visit(
		p: &RigPointer,
		by_id: &HashMap<&str, &RigPointer>,
		children_map: &HashMap<&str, Vec<&RigPointer>>,
		config: &RigConfig,
		bones: &mut Vec<BoneSpec>,
		created_name: &mut HashMap<String, String>,
	) {
		if p.id == "root" || p.kind == PointerKind::End {
			return;
		}
		let Some(kids) = children_map.get(p.id.as_str()) else {
			return;
		};
		if kids.is_empty() {
			return;
		}

		let parent_bone = p
			.parent
			.as_deref()
			.and_then(|pid| created_name.get(pid))
			.cloned();

		let mut primary_kid = kids
			.iter()
			.copied()
			.find(|k| k.side == p.side && !k.extra_chain)
			.unwrap_or(kids[0]);
		if p.id == "hips" {
			if let Some(&sp) = by_id.get("spine") {
				primary_kid = sp;
			}
		} else if p.id == "chest" {
			if let Some(&nk) = by_id.get("neck") {
				primary_kid = nk;
			}
		}

		let head = Vec3::from_array(p.pos);
		let mut tail = Vec3::from_array(primary_kid.pos);
		if (tail - head).length() < 1e-4 {
			tail = head + Vec3::new(0.0, 0.0, 0.08);
		}

		bones.push(BoneSpec {
			name: p.label.clone(),
			head: head.to_array(),
			tail: tail.to_array(),
			parent: parent_bone,
			deform: true,
			roll_axis: p.pole_dir,
			collection: "Deform".to_string(),
		});
		created_name.insert(p.id.clone(), p.label.clone());

		if config.add_twist_bones && TWIST_CANDIDATES.contains(&p.id.as_str()) {
			let mid = head.lerp(tail, 0.5);
			bones.push(BoneSpec {
				name: format!("{}_Twist", p.label),
				head: mid.to_array(),
				tail: tail.to_array(),
				parent: Some(p.label.clone()),
				deform: true,
				roll_axis: p.pole_dir,
				collection: "Deform".to_string(),
			});
		}

		for &k in kids {
			visit(k, by_id, children_map, config, bones, created_name);
		}
	}

	if let Some(root_kids) = children_map.get("root") {
		for &child in root_kids {
			visit(
				child,
				&by_id,
				&children_map,
				config,
				&mut bones,
				&mut created_name,
			);
		}
	}

	// 3. Optional Basic Face (Jaw) & Eye Aim Look-At controllers.
	if let Some(head_bone) = bones.iter().find(|b| b.name == "Head").cloned() {
		let h_pos = Vec3::from_array(head_bone.head);
		let h_tail = Vec3::from_array(head_bone.tail);
		let h_len = (h_tail - h_pos).length().max(0.08);

		if config.add_basic_face {
			let jaw_head = h_pos + Vec3::new(0.0, -h_len * 0.18, h_len * 0.10);
			let jaw_tail = jaw_head + Vec3::new(0.0, -h_len * 0.32, -h_len * 0.08);
			bones.push(BoneSpec {
				name: "Jaw".to_string(),
				head: jaw_head.to_array(),
				tail: jaw_tail.to_array(),
				parent: Some("Head".to_string()),
				deform: true,
				roll_axis: None,
				collection: "Deform".to_string(),
			});
		}

		if config.add_eye_aim {
			let eye_z = h_pos.z + h_len * 0.42;
			let eye_y = h_pos.y - h_len * 0.28;
			let eye_sep = h_len * 0.18;
			let aim_dist = h_len * 2.2;
			let master_pos = Vec3::new(h_pos.x, eye_y - aim_dist, eye_z);

			bones.push(BoneSpec {
				name: "CTRL_EyeAim_Master".to_string(),
				head: master_pos.to_array(),
				tail: (master_pos + Vec3::new(0.0, 0.0, h_len * 0.22)).to_array(),
				parent: Some("Head".to_string()),
				deform: false,
				roll_axis: None,
				collection: "Controllers".to_string(),
			});

			for (side, sign) in [("L", 1.0f32), ("R", -1.0f32)] {
				let ep = Vec3::new(h_pos.x + sign * eye_sep, eye_y, eye_z);
				let eye_name = format!("Eye.{side}");
				let tgt_name = format!("CTRL_EyeAim.{side}");

				bones.push(BoneSpec {
					name: eye_name.clone(),
					head: ep.to_array(),
					tail: (ep + Vec3::new(0.0, -h_len * 0.22, 0.0)).to_array(),
					parent: Some("Head".to_string()),
					deform: true,
					roll_axis: None,
					collection: "Deform".to_string(),
				});

				let tp = Vec3::new(h_pos.x + sign * eye_sep, eye_y - aim_dist, eye_z);
				bones.push(BoneSpec {
					name: tgt_name.clone(),
					head: tp.to_array(),
					tail: (tp + Vec3::new(0.0, 0.0, h_len * 0.14)).to_array(),
					parent: Some("CTRL_EyeAim_Master".to_string()),
					deform: false,
					roll_axis: None,
					collection: "Controllers".to_string(),
				});

				constraints.push(ConstraintSpec {
					bone_name: eye_name,
					kind: "DAMPED_TRACK".to_string(),
					subtarget: tgt_name,
					track_axis: "TRACK_Y".to_string(),
				});
			}
		}
	}

	RigSpec {
		rig_name: rig_name.to_string(),
		auto_bind_weights: config.auto_bind_weights,
		bones,
		constraints,
	}
}

/// Persist normalized topological pointer ratios to JSON under the user's pattern directory.
pub fn save_pattern_memory(
	name: &str,
	pointers: &[RigPointer],
	meta: &CharacterMeta,
) -> std::io::Result<PathBuf> {
	let dir = bc_ipc::runtime_state_dir().join("user_patterns");
	std::fs::create_dir_all(&dir)?;

	let safe: String = name
		.trim()
		.chars()
		.map(|c| {
			if c.is_ascii_alphanumeric() || c == '_' || c == '-' {
				c
			} else {
				'_'
			}
		})
		.collect();
	let file_stem = if safe.is_empty() {
		"CustomPattern"
	} else {
		safe.as_str()
	};
	let path = dir.join(format!("{file_stem}.json"));

	let h = meta.height.max(1e-4);
	let pivot = Vec3::new(meta.center[0], meta.center[1], meta.floor_z);
	let yaw_rad = meta.facing_yaw.to_radians();

	let entries: Vec<serde_json::Value> = pointers
		.iter()
		.map(|p| {
			let rel = (Vec3::from_array(p.pos) - pivot).rotate_z(-yaw_rad) / h;
			serde_json::json!({
				"id": p.id,
				"label": p.label,
				"kind": p.kind,
				"side": p.side,
				"parent": p.parent,
				"group": p.group,
				"rel": rel.to_array(),
				"pole_dir": p.pole_dir,
				"extra_chain": p.extra_chain,
			})
		})
		.collect();

	let doc = serde_json::json!({
		"name": name,
		"archetype": meta.resolved_archetype,
		"pointers": entries,
	});
	std::fs::write(
		&path,
		serde_json::to_string_pretty(&doc).unwrap_or_default(),
	)?;
	Ok(path)
}

/// Generate a clean procedural 3D humanoid blockout mesh so Studio always boots with a real
/// 3D character + live BVH + real rig even before Blender pushes a custom mesh.
pub fn build_default_humanoid_mesh() -> MeshData {
	let mut vertices: Vec<[f32; 3]> = Vec::new();
	let mut triangles: Vec<[u32; 3]> = Vec::new();

	// Helper: append an axis-aligned or angled 3D box (12 triangles) for crisp silhouette & BVH.
	let mut add_box = |center: Vec3, half: Vec3| {
		let base = vertices.len() as u32;
		let corners = [
			[-half.x, -half.y, -half.z],
			[half.x, -half.y, -half.z],
			[half.x, half.y, -half.z],
			[-half.x, half.y, -half.z],
			[-half.x, -half.y, half.z],
			[half.x, -half.y, half.z],
			[half.x, half.y, half.z],
			[-half.x, half.y, half.z],
		];
		for c in corners {
			vertices.push([center.x + c[0], center.y + c[1], center.z + c[2]]);
		}
		let faces = [
			[0, 2, 1],
			[0, 3, 2], // bottom
			[4, 5, 6],
			[4, 6, 7], // top
			[0, 1, 5],
			[0, 5, 4], // front (-Y)
			[2, 3, 7],
			[2, 7, 6], // back (+Y)
			[0, 4, 7],
			[0, 7, 3], // right (-X)
			[1, 2, 6],
			[1, 6, 5], // left (+X)
		];
		for f in faces {
			triangles.push([base + f[0], base + f[1], base + f[2]]);
		}
	};

	// Pelvis, torso, chest, neck, head
	add_box(Vec3::new(0.0, 0.0, 0.90), Vec3::new(0.15, 0.10, 0.09));
	add_box(Vec3::new(0.0, 0.0, 1.12), Vec3::new(0.14, 0.10, 0.14));
	add_box(Vec3::new(0.0, 0.0, 1.34), Vec3::new(0.17, 0.11, 0.11));
	add_box(Vec3::new(0.0, 0.0, 1.50), Vec3::new(0.055, 0.055, 0.06));
	add_box(Vec3::new(0.0, -0.01, 1.66), Vec3::new(0.10, 0.11, 0.12));

	// Left & right legs + feet
	for sign in [-1.0f32, 1.0f32] {
		add_box(
			Vec3::new(sign * 0.10, 0.0, 0.64),
			Vec3::new(0.065, 0.07, 0.21),
		);
		add_box(
			Vec3::new(sign * 0.10, 0.01, 0.25),
			Vec3::new(0.055, 0.06, 0.20),
		);
		add_box(
			Vec3::new(sign * 0.10, -0.05, 0.04),
			Vec3::new(0.055, 0.11, 0.04),
		);

		// A-pose arms (upper arm, forearm, hand)
		add_box(
			Vec3::new(sign * 0.27, 0.0, 1.35),
			Vec3::new(0.11, 0.055, 0.055),
		);
		add_box(
			Vec3::new(sign * 0.48, 0.0, 1.29),
			Vec3::new(0.11, 0.048, 0.048),
		);
		add_box(
			Vec3::new(sign * 0.63, 0.0, 1.26),
			Vec3::new(0.06, 0.04, 0.03),
		);
	}

	MeshData {
		name: "SampleHumanoid (Offline Preview)".to_string(),
		vertices,
		triangles,
	}
}
