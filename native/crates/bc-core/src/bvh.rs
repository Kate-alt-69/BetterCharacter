//! Native Rust BVH accelerator for volume-centered pointer placement and 6-ray tube recentering.
//!
//! Replaces the slow pure-Python `pattern_engine.py` raycasting/recentering path so
//! dragging rig pointers in Studio feels instantaneous even on dense character meshes.

use crate::math3d::{Aabb, Vec3};

/// Single triangle stored in the BVH.
#[derive(Clone, Copy, Debug)]
struct Tri {
	v0: Vec3,
	v1: Vec3,
	v2: Vec3,
	centroid: Vec3,
	bounds: Aabb,
}

impl Tri {
	fn new(v0: Vec3, v1: Vec3, v2: Vec3) -> Self {
		let mut bounds = Aabb::empty();
		bounds.grow_point(v0);
		bounds.grow_point(v1);
		bounds.grow_point(v2);
		let centroid = (v0 + v1 + v2) * (1.0 / 3.0);
		Self {
			v0,
			v1,
			v2,
			centroid,
			bounds,
		}
	}

	/// Geometric face normal (unnormalized; normalized lazily on hit).
	#[inline]
	fn normal(&self) -> Vec3 {
		(self.v1 - self.v0).cross(self.v2 - self.v0).normalized()
	}
}

/// Compact BVH node storing either a leaf triangle range or two child indices.
#[derive(Clone, Copy, Debug)]
struct BvhNode {
	bounds: Aabb,
	left_or_first: u32,
	count: u32,
}

/// Ray hit record returned by `MeshBvh::ray_cast`.
#[derive(Clone, Copy, Debug)]
pub struct RayHit {
	pub distance: f32,
	pub point: Vec3,
	pub normal: Vec3,
}

/// Bounding Volume Hierarchy over a character's triangulated world-space mesh.
#[derive(Clone, Debug, Default)]
pub struct MeshBvh {
	tris: Vec<Tri>,
	nodes: Vec<BvhNode>,
}

impl MeshBvh {
	/// Build a median-split AABB BVH from indexed triangles.
	pub fn build(vertices: &[[f32; 3]], triangles: &[[u32; 3]]) -> Self {
		let mut tris = Vec::with_capacity(triangles.len());
		for &[i0, i1, i2] in triangles {
			let (Some(&a), Some(&b), Some(&c)) = (
				vertices.get(i0 as usize),
				vertices.get(i1 as usize),
				vertices.get(i2 as usize),
			) else {
				continue;
			};
			tris.push(Tri::new(
				Vec3::from_array(a),
				Vec3::from_array(b),
				Vec3::from_array(c),
			));
		}

		if tris.is_empty() {
			return Self::default();
		}

		let mut bvh = Self {
			tris,
			nodes: Vec::with_capacity(triangles.len() * 2),
		};
		let total = bvh.tris.len();
		bvh.build_node(0, total);
		bvh
	}

	/// Return true when the BVH contains no triangles.
	pub fn is_empty(&self) -> bool {
		self.nodes.is_empty()
	}

	fn build_node(&mut self, start: usize, count: usize) -> u32 {
		let mut bounds = Aabb::empty();
		for tri in &self.tris[start..start + count] {
			bounds.grow_aabb(&tri.bounds);
		}

		let node_idx = self.nodes.len() as u32;
		self.nodes.push(BvhNode {
			bounds,
			left_or_first: start as u32,
			count: count as u32,
		});

		if count <= 4 {
			return node_idx;
		}

		let axis = bounds.longest_axis();
		let mid = count / 2;
		let slice = &mut self.tris[start..start + count];
		slice.select_nth_unstable_by(mid, |a, b| {
			a.centroid.axis(axis).total_cmp(&b.centroid.axis(axis))
		});

		let left_idx = self.build_node(start, mid);
		let _right_idx = self.build_node(start + mid, count - mid);
		// Right child is always stored immediately after left's subtree; store left_idx
		// and pack right child index cleanly by storing count = 0 and using two nodes?
		// Keep a tiny two-index node layout by putting left/right in a dedicated helper.
		// Wait: let's encode right_idx explicitly via a second field or stack-safe layout.
		// Since we already pushed left_idx and _right_idx, update node cleanly:
		self.nodes[node_idx as usize].left_or_first = left_idx;
		// Store right_idx in count with high bit set so count == 0 is never confused.
		self.nodes[node_idx as usize].count = _right_idx | 0x8000_0000;
		node_idx
	}

	/// Find the closest ray-mesh intersection within `[1e-5, max_dist]`.
	pub fn ray_cast(&self, origin: Vec3, dir: Vec3, max_dist: f32) -> Option<RayHit> {
		if self.nodes.is_empty() {
			return None;
		}
		let rdir = dir.normalized();
		if rdir.length_sq() < 1e-8 {
			return None;
		}
		let inv_dir = Vec3::new(
			if rdir.x.abs() > 1e-8 {
				1.0 / rdir.x
			} else {
				f32::INFINITY
			},
			if rdir.y.abs() > 1e-8 {
				1.0 / rdir.y
			} else {
				f32::INFINITY
			},
			if rdir.z.abs() > 1e-8 {
				1.0 / rdir.z
			} else {
				f32::INFINITY
			},
		);

		let mut best_t = max_dist;
		let mut best_tri: Option<usize> = None;
		let mut stack = [0u32; 64];
		let mut sp = 0usize;
		stack[sp] = 0;
		sp += 1;

		while sp > 0 {
			sp -= 1;
			let node = self.nodes[stack[sp] as usize];
			if node.bounds.intersect_ray(origin, inv_dir, best_t).is_none() {
				continue;
			}
			if (node.count & 0x8000_0000) == 0 {
				// Leaf node: test every triangle in range.
				let first = node.left_or_first as usize;
				let end = first + node.count as usize;
				for idx in first..end {
					if let Some(t) = intersect_triangle(&self.tris[idx], origin, rdir, best_t) {
						best_t = t;
						best_tri = Some(idx);
					}
				}
			} else {
				// Internal node: push near child last so it pops first.
				let left = node.left_or_first;
				let right = node.count & 0x7FFF_FFFF;
				let tl = self.nodes[left as usize]
					.bounds
					.intersect_ray(origin, inv_dir, best_t);
				let tr = self.nodes[right as usize]
					.bounds
					.intersect_ray(origin, inv_dir, best_t);
				match (tl, tr) {
					(Some(dl), Some(dr)) => {
						if dl < dr {
							if sp + 2 <= stack.len() {
								stack[sp] = right;
								stack[sp + 1] = left;
								sp += 2;
							}
						} else if sp + 2 <= stack.len() {
							stack[sp] = left;
							stack[sp + 1] = right;
							sp += 2;
						}
					}
					(Some(_), None) => {
						if sp < stack.len() {
							stack[sp] = left;
							sp += 1;
						}
					}
					(None, Some(_)) => {
						if sp < stack.len() {
							stack[sp] = right;
							sp += 1;
						}
					}
					(None, None) => {}
				}
			}
		}

		best_tri.map(|idx| RayHit {
			distance: best_t,
			point: origin + rdir * best_t,
			normal: self.tris[idx].normal(),
		})
	}

	/// Cast a ray through the character mesh and return the midpoint between front entry and back exit.
	pub fn raycast_volume_center(
		&self,
		ray_origin: Vec3,
		ray_dir: Vec3,
		max_thickness: Option<f32>,
	) -> Option<Vec3> {
		let rdir = ray_dir.normalized();
		let hit_in = self.ray_cast(ray_origin, rdir, f32::INFINITY)?;
		let eps = 1e-3;
		let mut cur_origin = hit_in.point + rdir * eps;

		for _ in 0..6 {
			let Some(hit_out) = self.ray_cast(cur_origin, rdir, f32::INFINITY) else {
				break;
			};
			let thickness = (hit_out.point - hit_in.point).length();
			if let Some(limit) = max_thickness {
				if thickness > limit {
					break;
				}
			}
			// Exit face normal points generally along the ray direction.
			if hit_out.normal.dot(rdir) >= -0.05 {
				return Some((hit_in.point + hit_out.point) * 0.5);
			}
			cur_origin = hit_out.point + rdir * eps;
		}

		Some(hit_in.point + rdir * 0.02)
	}

	/// Fire 6 orthogonal rays (`+-X, +-Y, +-Z`) from inside a limb and nudge `point` to the local center.
	pub fn recenter_inside_volume(&self, point: Vec3, max_radius: f32) -> Vec3 {
		if self.is_empty() {
			return point;
		}
		let mut pt = point;
		let axes = [
			(Vec3::new(1.0, 0.0, 0.0), Vec3::new(-1.0, 0.0, 0.0), 0usize),
			(Vec3::new(0.0, 1.0, 0.0), Vec3::new(0.0, -1.0, 0.0), 1usize),
			(Vec3::new(0.0, 0.0, 1.0), Vec3::new(0.0, 0.0, -1.0), 2usize),
		];
		for (d_pos, d_neg, axis_idx) in axes {
			let h_pos = self.ray_cast(pt, d_pos, max_radius);
			let h_neg = self.ray_cast(pt, d_neg, max_radius);
			if let (Some(hp), Some(hn)) = (h_pos, h_neg) {
				if (hp.point.axis(axis_idx) - hn.point.axis(axis_idx)).abs() <= max_radius * 1.6 {
					pt.set_axis(
						axis_idx,
						0.5 * (hp.point.axis(axis_idx) + hn.point.axis(axis_idx)),
					);
				}
			}
		}
		pt
	}
}

/// Double-sided Möller–Trumbore ray-triangle intersection.
#[inline]
fn intersect_triangle(tri: &Tri, origin: Vec3, dir: Vec3, max_t: f32) -> Option<f32> {
	let e1 = tri.v1 - tri.v0;
	let e2 = tri.v2 - tri.v0;
	let pvec = dir.cross(e2);
	let det = e1.dot(pvec);
	if det.abs() < 1e-8 {
		return None;
	}
	let inv_det = 1.0 / det;
	let tvec = origin - tri.v0;
	let u = tvec.dot(pvec) * inv_det;
	if !(0.0..=1.0).contains(&u) {
		return None;
	}
	let qvec = tvec.cross(e1);
	let v = dir.dot(qvec) * inv_det;
	if v < 0.0 || (u + v) > 1.0 {
		return None;
	}
	let t = e2.dot(qvec) * inv_det;
	if t > 1e-5 && t < max_t { Some(t) } else { None }
}
