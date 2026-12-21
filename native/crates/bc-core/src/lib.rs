//! `bc-core` — Headless AutoRig compute engine and resident IPC daemon (`core.exe`).
//!
//! Owns BVH construction, volume-centered pointer placement, Dynamic Pattern
//! detection, mirror-X solving, bone hierarchy/roll calculation, and Blender/Studio
//! session synchronization.

pub mod bvh;
pub mod math3d;
pub mod server;
pub mod solver;

#[cfg(test)]
mod tests {
	use crate::bvh::MeshBvh;
	use crate::math3d::Vec3;
	use crate::server::CoreSession;
	use crate::solver;
	use bc_ipc::{CoreRequest, CoreResponse, RigConfig, RigStage};
	use std::sync::atomic::AtomicBool;

	#[test]
	fn bvh_volume_center_hits_torso_interior() {
		let mesh = solver::build_default_humanoid_mesh();
		let bvh = MeshBvh::build(&mesh.vertices, &mesh.triangles);
		assert!(!bvh.is_empty());

		// Ray along +Y from front through chest center at Z=1.34.
		let center = bvh
			.raycast_volume_center(
				Vec3::new(0.0, -2.0, 1.34),
				Vec3::new(0.0, 1.0, 0.0),
				Some(0.6),
			)
			.expect("ray should hit sample humanoid chest");
		assert!(
			center.y.abs() < 0.05,
			"expected midpoint near Y=0, got {}",
			center.y
		);
		assert!((center.z - 1.34).abs() < 0.01);
	}

	#[test]
	fn solver_generates_humanoid_and_rig_spec() {
		let mesh = solver::build_default_humanoid_mesh();
		let config = RigConfig {
			include_fingers: true,
			include_toes: true,
			add_twist_bones: true,
			add_eye_aim: true,
			add_basic_face: true,
			..RigConfig::default()
		};
		let (body, meta) = solver::detect_body_pointers(&mesh.vertices, 0.0, &config);
		assert!(body.len() >= 23, "expected full humanoid body pointer set");

		let hands = solver::generate_hand_foot_pointers(&body, &meta, true, true);
		assert_eq!(hands.len(), 42, "expected 30 finger + 12 toe pointers");

		let mut all = body;
		all.extend(hands);
		let spec = solver::build_rig_spec(&all, &config, "Hero_Rig");
		assert!(spec.bones.iter().any(|b| b.name == "RootBone"));
		assert!(spec.bones.iter().any(|b| b.name == "Jaw"));
		assert!(spec.bones.iter().any(|b| b.name == "CTRL_EyeAim_Master"));
		assert_eq!(spec.constraints.len(), 2);
	}

	#[test]
	fn session_mirror_drag_and_rig_build_roundtrip() {
		let mut session = CoreSession::new();
		let shutdown = AtomicBool::new(false);

		let resp = session.handle(
			CoreRequest::MovePointer {
				id: "elbow_l".to_string(),
				pos: [0.42, 0.02, 1.30],
				mirror_x: true,
			},
			&shutdown,
		);
		let CoreResponse::State { state } = resp else {
			panic!("expected State response");
		};
		let right = state
			.body_pointers
			.iter()
			.find(|p| p.id == "elbow_r")
			.expect("elbow_r should exist");
		assert!(right.pos[0] < -0.35, "elbow_r should mirror across X=0");

		let built = session.handle(
			CoreRequest::BuildRig {
				push_to_blender: true,
			},
			&shutdown,
		);
		let CoreResponse::RigBuilt { spec, state } = built else {
			panic!("expected RigBuilt response");
		};
		assert_eq!(state.stage, RigStage::PostEdit);
		assert!(!spec.bones.is_empty());

		let cmds = session.handle(CoreRequest::PollBlenderCommands, &shutdown);
		let CoreResponse::BlenderCommands { commands } = cmds else {
			panic!("expected BlenderCommands");
		};
		assert_eq!(commands.len(), 1);
	}
}
