//! `bc-engine` — Dedicated 2D3D (3D-to-2D cel/outline) and 3D render engine for BetterCharacter.
//!
//! Runs alongside GPUI so GPUI drives the native desktop UI chrome while `bc-engine`
//! evaluates 3D camera projection, 2D3D cel+ink or 3D studio shading, and interactive
//! rig pointer overlays.

pub mod camera;
pub mod raster;

pub use camera::OrbitCamera;
pub use raster::{
	FrameBuffer, ProjectedPointer, RenderMode, ViewportOptions, pick_pointer, render_viewport,
};

#[cfg(test)]
mod tests {
	use super::*;
	use bc_core::solver;
	use bc_ipc::{RigConfig, RigStage};

	#[test]
	fn renders_both_2d3d_and_3d_modes_with_pickable_pointers() {
		let mesh = solver::build_default_humanoid_mesh();
		let (pointers, meta) =
			solver::detect_body_pointers(&mesh.vertices, 0.0, &RigConfig::default());

		let mut cam = OrbitCamera::default();
		cam.frame_character(meta.center, meta.height);

		let mut fb = FrameBuffer::new(320, 240);
		let projected_2d3d = render_viewport(
			&mut fb,
			&cam,
			&mesh,
			RigStage::Body,
			&pointers,
			Some("hips"),
			None,
			meta.center,
			meta.floor_z,
			meta.height,
			ViewportOptions {
				mode: RenderMode::Mode2D3D,
				..ViewportOptions::default()
			},
		);
		assert!(
			!projected_2d3d.is_empty(),
			"expected projected pointers in 2D3D mode"
		);

		let hips = projected_2d3d
			.iter()
			.find(|p| p.id == "hips")
			.expect("hips pointer should project inside viewport");
		let picked = pick_pointer(
			&projected_2d3d,
			hips.screen_x + 2.0,
			hips.screen_y - 2.0,
			16.0,
		)
		.expect("pick_pointer should hit hips");
		assert_eq!(picked.id, "hips");

		let projected_3d = render_viewport(
			&mut fb,
			&cam,
			&mesh,
			RigStage::Body,
			&pointers,
			None,
			Some("head"),
			meta.center,
			meta.floor_z,
			meta.height,
			ViewportOptions {
				mode: RenderMode::Mode3D,
				wireframe: true,
				..ViewportOptions::default()
			},
		);
		assert_eq!(projected_3d.len(), projected_2d3d.len());
	}
}
