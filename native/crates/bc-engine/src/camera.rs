//! 3D orbit camera with world-to-screen projection and screen-to-ray unprojection.
//!
//! Supports both Perspective (3D engine mode) and Orthographic-like / 2D3D framing
//! so the viewport stays crisp when working in either 2D3D or full 3D mode.

use bc_core::math3d::Vec3;

/// Orbit camera in Blender's Z-up coordinate convention (`-Y` is default character Front).
#[derive(Clone, Copy, Debug)]
pub struct OrbitCamera {
	pub target: Vec3,
	/// Horizontal orbit angle in radians (`0.0` looks from `-Y` toward `+Y`).
	pub yaw: f32,
	/// Vertical elevation angle in radians (`0.0` is eye-level, positive looks from above).
	pub pitch: f32,
	/// Distance from `target` to camera eye.
	pub distance: f32,
	/// Vertical field of view in radians (used in perspective projection).
	pub fov_y: f32,
	/// When true, renders with parallel orthographic projection (ideal for 2D3D alignment).
	pub orthographic: bool,
}

impl Default for OrbitCamera {
	fn default() -> Self {
		Self {
			target: Vec3::new(0.0, 0.0, 0.9),
			yaw: 0.0,
			pitch: 0.10,
			distance: 3.1,
			fov_y: 42.0_f32.to_radians(),
			orthographic: false,
		}
	}
}

/// Camera orthonormal basis in world space.
#[derive(Clone, Copy, Debug)]
pub struct CameraBasis {
	pub eye: Vec3,
	pub right: Vec3,
	pub up: Vec3,
	pub forward: Vec3,
}

impl OrbitCamera {
	/// Frame a character cleanly given its world-space center and height.
	pub fn frame_character(&mut self, center: [f32; 3], height: f32) {
		self.target = Vec3::from_array(center);
		self.distance = (height * 1.75).max(1.2);
	}

	/// Snap camera to face the character's confirmed front yaw.
	pub fn snap_front(&mut self, facing_yaw_deg: f32) {
		self.yaw = facing_yaw_deg.to_radians();
		self.pitch = 0.06;
	}

	/// Snap camera to the character's side profile.
	pub fn snap_side(&mut self, facing_yaw_deg: f32) {
		self.yaw = (facing_yaw_deg + 90.0).to_radians();
		self.pitch = 0.06;
	}

	/// Snap camera to the character's back.
	pub fn snap_back(&mut self, facing_yaw_deg: f32) {
		self.yaw = (facing_yaw_deg + 180.0).to_radians();
		self.pitch = 0.06;
	}

	/// Orbit camera by pixel deltas.
	pub fn orbit(&mut self, dx: f32, dy: f32) {
		self.yaw -= dx * 0.008;
		self.pitch = (self.pitch + dy * 0.008).clamp(-1.35, 1.35);
	}

	/// Zoom camera smoothly in/out.
	pub fn zoom(&mut self, delta: f32) {
		let factor = (1.0 - delta * 0.10).clamp(0.75, 1.35);
		self.distance = (self.distance * factor).clamp(0.45, 25.0);
	}

	/// Compute world-space eye position and orthonormal `(right, up, forward)` vectors.
	pub fn basis(&self) -> CameraBasis {
		let (sy, cy) = self.yaw.sin_cos();
		let (sp, cp) = self.pitch.sin_cos();
		// At yaw=0, pitch=0: camera sits at (0, -distance, 0) looking along +Y.
		let offset = Vec3::new(sy * cp, -cy * cp, sp) * self.distance;
		let eye = self.target + offset;
		let forward = (self.target - eye).normalized();
		let world_up = Vec3::new(0.0, 0.0, 1.0);
		let right = forward.cross(world_up).normalized();
		let up = right.cross(forward).normalized();
		CameraBasis {
			eye,
			right,
			up,
			forward,
		}
	}

	/// Project a world-space 3D point into viewport pixel coordinates `(sx, sy, view_depth)`.
	/// Returns `None` if the point is behind the near clip plane.
	pub fn project(&self, world: Vec3, width: u32, height: u32) -> Option<(f32, f32, f32)> {
		let w = width.max(1) as f32;
		let h = height.max(1) as f32;
		let aspect = w / h;
		let b = self.basis();
		let rel = world - b.eye;
		let vx = rel.dot(b.right);
		let vy = rel.dot(b.up);
		let vz = rel.dot(b.forward);

		if vz <= 0.05 {
			return None;
		}

		let (ndc_x, ndc_y) = if self.orthographic {
			let half_h = self.distance * (self.fov_y * 0.5).tan();
			let half_w = half_h * aspect;
			(vx / half_w.max(1e-4), vy / half_h.max(1e-4))
		} else {
			let f = 1.0 / (self.fov_y * 0.5).tan();
			((vx * f / aspect) / vz, (vy * f) / vz)
		};

		let sx = (ndc_x * 0.5 + 0.5) * w;
		let sy = (0.5 - ndc_y * 0.5) * h;
		Some((sx, sy, vz))
	}

	/// Construct a world-space pick/drag ray `(origin, direction)` from viewport pixel coordinates.
	pub fn screen_ray(&self, sx: f32, sy: f32, width: u32, height: u32) -> (Vec3, Vec3) {
		let w = width.max(1) as f32;
		let h = height.max(1) as f32;
		let aspect = w / h;
		let ndc_x = (sx / w) * 2.0 - 1.0;
		let ndc_y = 1.0 - (sy / h) * 2.0;
		let b = self.basis();

		if self.orthographic {
			let half_h = self.distance * (self.fov_y * 0.5).tan();
			let half_w = half_h * aspect;
			let origin = b.eye + b.right * (ndc_x * half_w) + b.up * (ndc_y * half_h);
			(origin, b.forward)
		} else {
			let tan_half = (self.fov_y * 0.5).tan();
			let dir = (b.forward
				+ b.right * (ndc_x * aspect * tan_half)
				+ b.up * (ndc_y * tan_half))
				.normalized();
			(b.eye, dir)
		}
	}
}
