//! Dual-mode 2D3D (cel-shaded + ink outline 2D projection) and 3D software rasterizer.
//!
//! Renders real 3D character meshes, floor grid, Front symmetry line, and live
//! 3D/2D rig pointers into an RGBA8 framebuffer that GPUI composites natively
//! with zero GPU context contention and sub-millisecond startup.

use crate::camera::OrbitCamera;
use bc_core::math3d::Vec3;
use bc_ipc::{MeshData, PointerKind, PointerSide, RigPointer, RigStage};
use std::collections::HashMap;

/// Active viewport engine mode.
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub enum RenderMode {
	/// 2D3D / 3D2D mode: evaluates and rigs in 3D, renders crisp 2D cel bands + silhouette outlines.
	#[default]
	Mode2D3D,
	/// Full 3D studio shading mode with smooth depth shading and 3D floor grid.
	Mode3D,
}

impl RenderMode {
	pub const fn label(self) -> &'static str {
		match self {
			Self::Mode2D3D => "2D3D",
			Self::Mode3D => "3D",
		}
	}

	pub const fn toggle(self) -> Self {
		match self {
			Self::Mode2D3D => Self::Mode3D,
			Self::Mode3D => Self::Mode2D3D,
		}
	}
}

/// Viewport rendering flags controlled by the AutoRig GPUI overlay bar.
#[derive(Clone, Copy, Debug)]
pub struct ViewportOptions {
	pub mode: RenderMode,
	pub xray: bool,
	pub wireframe: bool,
	pub show_grid: bool,
}

impl Default for ViewportOptions {
	fn default() -> Self {
		Self {
			mode: RenderMode::Mode2D3D,
			xray: true,
			wireframe: false,
			show_grid: true,
		}
	}
}

/// Projected 2D handle returned after rendering so GPUI can do exact picking and labels.
#[derive(Clone, Debug)]
pub struct ProjectedPointer {
	pub id: String,
	pub label: String,
	pub screen_x: f32,
	pub screen_y: f32,
	pub depth: f32,
}

/// Reusable RGBA8 framebuffer + depth buffer owned by the viewport engine.
#[derive(Clone, Debug)]
pub struct FrameBuffer {
	pub width: u32,
	pub height: u32,
	pub rgba: Vec<u8>,
	depth: Vec<f32>,
	silhouette: Vec<u8>,
}

impl FrameBuffer {
	/// Allocate a new framebuffer of `(width, height)` pixels.
	pub fn new(width: u32, height: u32) -> Self {
		let w = width.max(1);
		let h = height.max(1);
		let count = (w as usize) * (h as usize);
		Self {
			width: w,
			height: h,
			rgba: vec![0u8; count * 4],
			depth: vec![f32::INFINITY; count],
			silhouette: vec![0u8; count],
		}
	}

	/// Resize internal buffers only when viewport dimensions change.
	pub fn resize(&mut self, width: u32, height: u32) {
		let w = width.max(1);
		let h = height.max(1);
		if self.width == w && self.height == h {
			return;
		}
		let count = (w as usize) * (h as usize);
		self.width = w;
		self.height = h;
		self.rgba.resize(count * 4, 0);
		self.depth.resize(count, f32::INFINITY);
		self.silhouette.resize(count, 0);
	}

	/// Clear background with a subtle studio gradient.
	fn clear(&mut self, mode: RenderMode) {
		let w = self.width as usize;
		let h = self.height as usize;
		self.depth.fill(f32::INFINITY);
		self.silhouette.fill(0);

		let (top, bot) = match mode {
			RenderMode::Mode2D3D => ([24u8, 28, 35], [19u8, 22, 28]),
			RenderMode::Mode3D => ([29u8, 33, 40], [18u8, 21, 26]),
		};

		for y in 0..h {
			let t = y as f32 / (h.max(1) as f32);
			let r = (top[0] as f32 + (bot[0] as f32 - top[0] as f32) * t) as u8;
			let g = (top[1] as f32 + (bot[1] as f32 - top[1] as f32) * t) as u8;
			let b = (top[2] as f32 + (bot[2] as f32 - top[2] as f32) * t) as u8;
			let row_start = y * w * 4;
			for x in 0..w {
				let idx = row_start + x * 4;
				self.rgba[idx] = r;
				self.rgba[idx + 1] = g;
				self.rgba[idx + 2] = b;
				self.rgba[idx + 3] = 255;
			}
		}
	}

	/// Alpha-blend a single pixel onto the framebuffer without depth test.
	#[inline]
	fn blend_pixel(&mut self, x: i32, y: i32, color: [u8; 4]) {
		if x < 0 || y < 0 || x >= self.width as i32 || y >= self.height as i32 {
			return;
		}
		let idx = ((y as usize) * (self.width as usize) + (x as usize)) * 4;
		let a = color[3] as f32 / 255.0;
		let inv = 1.0 - a;
		self.rgba[idx] = (color[0] as f32 * a + self.rgba[idx] as f32 * inv) as u8;
		self.rgba[idx + 1] = (color[1] as f32 * a + self.rgba[idx + 1] as f32 * inv) as u8;
		self.rgba[idx + 2] = (color[2] as f32 * a + self.rgba[idx + 2] as f32 * inv) as u8;
		self.rgba[idx + 3] = 255;
	}

	/// Draw a 2D line with Bresenham stepping and configurable thickness.
	fn draw_line(&mut self, x0: f32, y0: f32, x1: f32, y1: f32, color: [u8; 4], thickness: i32) {
		let dx = x1 - x0;
		let dy = y1 - y0;
		let steps = dx.abs().max(dy.abs()).ceil() as i32;
		if steps <= 0 {
			return;
		}
		let sx = dx / (steps as f32);
		let sy = dy / (steps as f32);
		let half = (thickness - 1).max(0) / 2;
		for i in 0..=steps {
			let px = (x0 + sx * (i as f32)).round() as i32;
			let py = (y0 + sy * (i as f32)).round() as i32;
			for oy in -half..=half {
				for ox in -half..=half {
					self.blend_pixel(px + ox, py + oy, color);
				}
			}
		}
	}

	/// Draw a filled 2D circle for joint pointers.
	fn draw_circle(&mut self, cx: f32, cy: f32, radius: f32, color: [u8; 4]) {
		let r2 = radius * radius;
		let min_x = (cx - radius).floor() as i32;
		let max_x = (cx + radius).ceil() as i32;
		let min_y = (cy - radius).floor() as i32;
		let max_y = (cy + radius).ceil() as i32;
		for py in min_y..=max_y {
			for px in min_x..=max_x {
				let dx = px as f32 - cx;
				let dy = py as f32 - cy;
				if dx * dx + dy * dy <= r2 {
					self.blend_pixel(px, py, color);
				}
			}
		}
	}

	/// Draw a crisp 2D ring for end-tips and hover/selection highlights.
	fn draw_ring(&mut self, cx: f32, cy: f32, radius: f32, color: [u8; 4]) {
		let inner = (radius - 1.8).max(0.0);
		let inner2 = inner * inner;
		let outer2 = radius * radius;
		let min_x = (cx - radius).floor() as i32;
		let max_x = (cx + radius).ceil() as i32;
		let min_y = (cy - radius).floor() as i32;
		let max_y = (cy + radius).ceil() as i32;
		for py in min_y..=max_y {
			for px in min_x..=max_x {
				let dx = px as f32 - cx;
				let dy = py as f32 - cy;
				let d2 = dx * dx + dy * dy;
				if d2 >= inner2 && d2 <= outer2 {
					self.blend_pixel(px, py, color);
				}
			}
		}
	}

	/// Draw a 2D diamond for the floor Root pointer.
	fn draw_diamond(&mut self, cx: f32, cy: f32, radius: f32, color: [u8; 4]) {
		let r = radius.ceil() as i32;
		let icx = cx.round() as i32;
		let icy = cy.round() as i32;
		for dy in -r..=r {
			for dx in -r..=r {
				if (dx.abs() + dy.abs()) as f32 <= radius {
					self.blend_pixel(icx + dx, icy + dy, color);
				}
			}
		}
	}

	/// Rasterize a single projected triangle with Z-buffer and 2D3D cel or 3D studio shading.
	fn rasterize_triangle(
		&mut self,
		p0: (f32, f32, f32),
		p1: (f32, f32, f32),
		p2: (f32, f32, f32),
		color: [u8; 4],
	) {
		let min_x = p0.0.min(p1.0).min(p2.0).floor().max(0.0) as i32;
		let max_x = p0
			.0
			.max(p1.0)
			.max(p2.0)
			.ceil()
			.min((self.width as i32 - 1) as f32) as i32;
		let min_y = p0.1.min(p1.1).min(p2.1).floor().max(0.0) as i32;
		let max_y = p0
			.1
			.max(p1.1)
			.max(p2.1)
			.ceil()
			.min((self.height as i32 - 1) as f32) as i32;

		let area = edge_fn(p0.0, p0.1, p1.0, p1.1, p2.0, p2.1);
		if area.abs() < 1e-4 {
			return;
		}
		let inv_area = 1.0 / area;
		let w = self.width as usize;

		for py in min_y..=max_y {
			let fy = py as f32 + 0.5;
			for px in min_x..=max_x {
				let fx = px as f32 + 0.5;
				let w0 = edge_fn(p1.0, p1.1, p2.0, p2.1, fx, fy) * inv_area;
				let w1 = edge_fn(p2.0, p2.1, p0.0, p0.1, fx, fy) * inv_area;
				let w2 = 1.0 - w0 - w1;
				if w0 < 0.0 || w1 < 0.0 || w2 < 0.0 {
					continue;
				}
				let z = w0 * p0.2 + w1 * p1.2 + w2 * p2.2;
				let cell = (py as usize) * w + (px as usize);
				if z < self.depth[cell] {
					self.depth[cell] = z;
					self.silhouette[cell] = 1;
					let idx = cell * 4;
					if color[3] == 255 {
						self.rgba[idx] = color[0];
						self.rgba[idx + 1] = color[1];
						self.rgba[idx + 2] = color[2];
						self.rgba[idx + 3] = 255;
					} else {
						self.blend_pixel(px, py, color);
					}
				}
			}
		}
	}

	/// 2D3D silhouette ink pass: traces crisp 2D outlines along silhouette and depth discontinuities.
	fn apply_2d3d_ink_outline(&mut self) {
		let w = self.width as usize;
		let h = self.height as usize;
		if w < 3 || h < 3 {
			return;
		}
		let outline_color = [10u8, 12, 16, 235];
		let mut edges = Vec::new();

		for y in 1..(h - 1) {
			for x in 1..(w - 1) {
				let idx = y * w + x;
				if self.silhouette[idx] == 0 {
					continue;
				}
				let d = self.depth[idx];
				let neighbors = [idx - 1, idx + 1, idx - w, idx + w];
				let is_edge = neighbors.iter().any(|&n| {
					self.silhouette[n] == 0 || (self.depth[n] - d).abs() > 0.14
				});
				if is_edge {
					edges.push((x as i32, y as i32));
				}
			}
		}

		for (x, y) in edges {
			self.blend_pixel(x, y, outline_color);
		}
	}
}

#[inline]
fn edge_fn(ax: f32, ay: f32, bx: f32, by: f32, cx: f32, cy: f32) -> f32 {
	(cx - ax) * (by - ay) - (cy - ay) * (bx - ax)
}

/// Return the semantic RGBA color for a rig pointer matching BetterCharacter's palette.
fn pointer_color(p: &RigPointer) -> [u8; 4] {
	match p.kind {
		PointerKind::Root => [255, 214, 56, 255],
		PointerKind::End => [61, 245, 143, 255],
		PointerKind::Core => [240, 245, 255, 255],
		PointerKind::Joint => match p.side {
			PointerSide::L => [66, 204, 255, 255],
			PointerSide::R => [255, 143, 61, 255],
			_ => [194, 112, 255, 255],
		},
	}
}

/// Render a complete viewport frame (3D mesh + 2D3D ink/cel or 3D shading + live rig overlay)
/// and return all projected pointer positions for hit-testing.
#[allow(clippy::too_many_arguments)]
pub fn render_viewport(
	fb: &mut FrameBuffer,
	camera: &OrbitCamera,
	mesh: &MeshData,
	stage: RigStage,
	pointers: &[RigPointer],
	selected_id: Option<&str>,
	hover_id: Option<&str>,
	center: [f32; 3],
	floor_z: f32,
	height: f32,
	options: ViewportOptions,
) -> Vec<ProjectedPointer> {
	fb.clear(options.mode);

	// 1. Optional floor grid (subtle in 2D3D, stronger in 3D).
	if options.show_grid {
		let grid_col = match options.mode {
			RenderMode::Mode2D3D => [42, 48, 58, 95],
			RenderMode::Mode3D => [52, 60, 72, 130],
		};
		let step = (height * 0.25).max(0.25);
		for i in -4..=4 {
			let offset = (i as f32) * step;
			let x0 = Vec3::new(center[0] - 4.0 * step, center[1] + offset, floor_z);
			let x1 = Vec3::new(center[0] + 4.0 * step, center[1] + offset, floor_z);
			if let (Some(a), Some(b)) = (
				camera.project(x0, fb.width, fb.height),
				camera.project(x1, fb.width, fb.height),
			) {
				fb.draw_line(a.0, a.1, b.0, b.1, grid_col, 1);
			}
			let y0 = Vec3::new(center[0] + offset, center[1] - 4.0 * step, floor_z);
			let y1 = Vec3::new(center[0] + offset, center[1] + 4.0 * step, floor_z);
			if let (Some(a), Some(b)) = (
				camera.project(y0, fb.width, fb.height),
				camera.project(y1, fb.width, fb.height),
			) {
				fb.draw_line(a.0, a.1, b.0, b.1, grid_col, 1);
			}
		}
	}

	// 2. Rasterize the 3D character mesh.
	let key_light = Vec3::new(0.45, -0.75, 0.65).normalized();
	let fill_light = Vec3::new(-0.6, -0.25, 0.35).normalized();
	let mesh_alpha: u8 = if options.xray { 215 } else { 255 };

	for &[i0, i1, i2] in &mesh.triangles {
		let (Some(&a), Some(&b), Some(&c)) = (
			mesh.vertices.get(i0 as usize),
			mesh.vertices.get(i1 as usize),
			mesh.vertices.get(i2 as usize),
		) else {
			continue;
		};
		let va = Vec3::from_array(a);
		let vb = Vec3::from_array(b);
		let vc = Vec3::from_array(c);
		let (Some(p0), Some(p1), Some(p2)) = (
			camera.project(va, fb.width, fb.height),
			camera.project(vb, fb.width, fb.height),
			camera.project(vc, fb.width, fb.height),
		) else {
			continue;
		};

		let normal = (vb - va).cross(vc - va).normalized();
		let key = normal.dot(key_light).max(0.0);
		let fill = normal.dot(fill_light).max(0.0) * 0.35;
		let raw_luma = (0.24 + key * 0.72 + fill).clamp(0.0, 1.0);

		let shaded = match options.mode {
			RenderMode::Mode2D3D => {
				// 3-band crisp 2D cel shading over the 3D geometry.
				let cel = if raw_luma > 0.72 {
					0.94
				} else if raw_luma > 0.44 {
					0.68
				} else {
					0.42
				};
				[
					(152.0 * cel) as u8,
					(166.0 * cel) as u8,
					(188.0 * cel) as u8,
					mesh_alpha,
				]
			}
			RenderMode::Mode3D => [
				(168.0 * raw_luma) as u8,
				(176.0 * raw_luma) as u8,
				(190.0 * raw_luma) as u8,
				mesh_alpha,
			],
		};

		fb.rasterize_triangle(p0, p1, p2, shaded);

		if options.wireframe {
			let wire = [195, 210, 232, 85];
			fb.draw_line(p0.0, p0.1, p1.0, p1.1, wire, 1);
			fb.draw_line(p1.0, p1.1, p2.0, p2.1, wire, 1);
			fb.draw_line(p2.0, p2.1, p0.0, p0.1, wire, 1);
		}
	}

	if options.mode == RenderMode::Mode2D3D {
		fb.apply_2d3d_ink_outline();
	}

	// 3. Stage 1 Front symmetry centerline or Stages 2-4 live rig bones + pointer handles.
	if stage == RigStage::Front {
		let p0 = Vec3::new(center[0], center[1], floor_z - height * 0.05);
		let p1 = Vec3::new(center[0], center[1], floor_z + height * 1.05);
		if let (Some(a), Some(b)) = (
			camera.project(p0, fb.width, fb.height),
			camera.project(p1, fb.width, fb.height),
		) {
			fb.draw_line(a.0, a.1, b.0, b.1, [250, 217, 61, 235], 2);
		}
		return Vec::new();
	}

	let by_id: HashMap<&str, &RigPointer> = pointers.iter().map(|p| (p.id.as_str(), p)).collect();
	let mut projected = Vec::with_capacity(pointers.len());
	let mut screen_by_id: HashMap<&str, (f32, f32, f32)> = HashMap::with_capacity(pointers.len());

	for p in pointers {
		if let Some(proj) = camera.project(Vec3::from_array(p.pos), fb.width, fb.height) {
			screen_by_id.insert(p.id.as_str(), proj);
			projected.push(ProjectedPointer {
				id: p.id.clone(),
				label: p.label.clone(),
				screen_x: proj.0,
				screen_y: proj.1,
				depth: proj.2,
			});
		}
	}

	// Draw bone links and pole bend-direction hints first so handles stay crisp on top.
	let pole_len = height * 0.055;
	for p in pointers {
		let Some(&child_sc) = screen_by_id.get(p.id.as_str()) else {
			continue;
		};
		if let Some(parent_id) = p.parent.as_deref() {
			if let Some(&parent_sc) = screen_by_id.get(parent_id) {
				let is_sel = selected_id == Some(p.id.as_str()) || selected_id == Some(parent_id);
				let col = if is_sel {
					[255, 240, 115, 250]
				} else {
					[210, 226, 250, 215]
				};
				fb.draw_line(
					parent_sc.0,
					parent_sc.1,
					child_sc.0,
					child_sc.1,
					col,
					if is_sel { 3 } else { 2 },
				);
			}
		}

		if let Some(pole) = p.pole_dir {
			let start = Vec3::from_array(p.pos);
			let end = start + Vec3::from_array(pole).normalized() * pole_len;
			if let Some(end_sc) = camera.project(end, fb.width, fb.height) {
				fb.draw_line(
					child_sc.0,
					child_sc.1,
					end_sc.0,
					end_sc.1,
					[255, 235, 72, 235],
					2,
				);
			}
		}
	}

	// Draw semantic joint handles (diamond Root, green ring End-Tips, colored circles).
	for p in pointers {
		let Some(&(sx, sy, _)) = screen_by_id.get(p.id.as_str()) else {
			continue;
		};
		let is_sel = selected_id == Some(p.id.as_str());
		let is_hov = hover_id == Some(p.id.as_str());
		let col = pointer_color(p);
		let _ = by_id.get(p.id.as_str());

		match p.kind {
			PointerKind::Root => {
				fb.draw_diamond(sx, sy, if is_sel || is_hov { 8.5 } else { 6.5 }, col);
			}
			PointerKind::End => {
				fb.draw_ring(sx, sy, if is_sel || is_hov { 7.5 } else { 5.5 }, col);
			}
			PointerKind::Core | PointerKind::Joint => {
				fb.draw_circle(sx, sy, if is_sel || is_hov { 7.0 } else { 5.2 }, col);
			}
		}

		if is_sel || is_hov {
			let ring = if is_sel {
				[255, 255, 255, 255]
			} else {
				[255, 242, 140, 245]
			};
			fb.draw_ring(sx, sy, 11.0, ring);
		}
	}

	projected
}

/// Hit-test projected 2D pointers within `radius_px` of a mouse click/hover position.
pub fn pick_pointer<'a>(
	projected: &'a [ProjectedPointer],
	mx: f32,
	my: f32,
	radius_px: f32,
) -> Option<&'a ProjectedPointer> {
	let max_d2 = radius_px * radius_px;
	let mut best: Option<(&ProjectedPointer, f32)> = None;
	for p in projected {
		let dx = p.screen_x - mx;
		let dy = p.screen_y - my;
		let d2 = dx * dx + dy * dy;
		if d2 <= max_d2 {
			if best.is_none_or(|(_, bd2)| d2 < bd2) {
				best = Some((p, d2));
			}
		}
	}
	best.map(|(p, _)| p)
}
