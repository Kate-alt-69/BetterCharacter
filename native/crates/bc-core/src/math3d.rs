//! Lightweight 3D vector, ray, and AABB math primitives used by `bc-core`.
//!
//! Kept dependency-free so `core.exe` compiles fast and stays tiny across
//! Windows, Linux, and macOS.

use std::ops::{Add, Div, Mul, Neg, Sub};

/// 3D single-precision vector matching Blender's Z-up right-handed coordinate space.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Vec3 {
	pub x: f32,
	pub y: f32,
	pub z: f32,
}

impl Vec3 {
	pub const ZERO: Self = Self {
		x: 0.0,
		y: 0.0,
		z: 0.0,
	};

	#[inline]
	pub const fn new(x: f32, y: f32, z: f32) -> Self {
		Self { x, y, z }
	}

	#[inline]
	pub const fn from_array(a: [f32; 3]) -> Self {
		Self {
			x: a[0],
			y: a[1],
			z: a[2],
		}
	}

	#[inline]
	pub const fn to_array(self) -> [f32; 3] {
		[self.x, self.y, self.z]
	}

	#[inline]
	pub fn dot(self, rhs: Self) -> f32 {
		self.x * rhs.x + self.y * rhs.y + self.z * rhs.z
	}

	#[inline]
	pub fn cross(self, rhs: Self) -> Self {
		Self {
			x: self.y * rhs.z - self.z * rhs.y,
			y: self.z * rhs.x - self.x * rhs.z,
			z: self.x * rhs.y - self.y * rhs.x,
		}
	}

	#[inline]
	pub fn length_sq(self) -> f32 {
		self.dot(self)
	}

	#[inline]
	pub fn length(self) -> f32 {
		self.length_sq().sqrt()
	}

	#[inline]
	pub fn normalized(self) -> Self {
		let len = self.length();
		if len > 1e-6 { self / len } else { Self::ZERO }
	}

	#[inline]
	pub fn lerp(self, other: Self, t: f32) -> Self {
		self + (other - self) * t
	}

	#[inline]
	pub fn min(self, other: Self) -> Self {
		Self::new(
			self.x.min(other.x),
			self.y.min(other.y),
			self.z.min(other.z),
		)
	}

	#[inline]
	pub fn max(self, other: Self) -> Self {
		Self::new(
			self.x.max(other.x),
			self.y.max(other.y),
			self.z.max(other.z),
		)
	}

	#[inline]
	pub fn axis(self, idx: usize) -> f32 {
		match idx {
			0 => self.x,
			1 => self.y,
			_ => self.z,
		}
	}

	#[inline]
	pub fn set_axis(&mut self, idx: usize, val: f32) {
		match idx {
			0 => self.x = val,
			1 => self.y = val,
			_ => self.z = val,
		}
	}

	/// Rotate around the Blender Z-up axis by `angle_rad`.
	#[inline]
	pub fn rotate_z(self, angle_rad: f32) -> Self {
		let (s, c) = angle_rad.sin_cos();
		Self::new(self.x * c - self.y * s, self.x * s + self.y * c, self.z)
	}
}

impl Add for Vec3 {
	type Output = Self;
	#[inline]
	fn add(self, rhs: Self) -> Self {
		Self::new(self.x + rhs.x, self.y + rhs.y, self.z + rhs.z)
	}
}

impl Sub for Vec3 {
	type Output = Self;
	#[inline]
	fn sub(self, rhs: Self) -> Self {
		Self::new(self.x - rhs.x, self.y - rhs.y, self.z - rhs.z)
	}
}

impl Mul<f32> for Vec3 {
	type Output = Self;
	#[inline]
	fn mul(self, rhs: f32) -> Self {
		Self::new(self.x * rhs, self.y * rhs, self.z * rhs)
	}
}

impl Div<f32> for Vec3 {
	type Output = Self;
	#[inline]
	fn div(self, rhs: f32) -> Self {
		Self::new(self.x / rhs, self.y / rhs, self.z / rhs)
	}
}

impl Neg for Vec3 {
	type Output = Self;
	#[inline]
	fn neg(self) -> Self {
		Self::new(-self.x, -self.y, -self.z)
	}
}

/// Axis-aligned bounding box for fast BVH spatial queries.
#[derive(Clone, Copy, Debug)]
pub struct Aabb {
	pub min: Vec3,
	pub max: Vec3,
}

impl Aabb {
	pub fn empty() -> Self {
		Self {
			min: Vec3::new(f32::INFINITY, f32::INFINITY, f32::INFINITY),
			max: Vec3::new(f32::NEG_INFINITY, f32::NEG_INFINITY, f32::NEG_INFINITY),
		}
	}

	#[inline]
	pub fn grow_point(&mut self, p: Vec3) {
		self.min = self.min.min(p);
		self.max = self.max.max(p);
	}

	#[inline]
	pub fn grow_aabb(&mut self, other: &Self) {
		self.min = self.min.min(other.min);
		self.max = self.max.max(other.max);
	}

	#[inline]
	pub fn longest_axis(&self) -> usize {
		let ext = self.max - self.min;
		if ext.x >= ext.y && ext.x >= ext.z {
			0
		} else if ext.y >= ext.z {
			1
		} else {
			2
		}
	}

	/// Slab-method ray-AABB test returning the nearest entry distance if intersected.
	#[inline]
	pub fn intersect_ray(&self, origin: Vec3, inv_dir: Vec3, max_t: f32) -> Option<f32> {
		let tx1 = (self.min.x - origin.x) * inv_dir.x;
		let tx2 = (self.max.x - origin.x) * inv_dir.x;
		let mut tmin = tx1.min(tx2);
		let mut tmax = tx1.max(tx2);

		let ty1 = (self.min.y - origin.y) * inv_dir.y;
		let ty2 = (self.max.y - origin.y) * inv_dir.y;
		tmin = tmin.max(ty1.min(ty2));
		tmax = tmax.min(ty1.max(ty2));

		let tz1 = (self.min.z - origin.z) * inv_dir.z;
		let tz2 = (self.max.z - origin.z) * inv_dir.z;
		tmin = tmin.max(tz1.min(tz2));
		tmax = tmax.min(tz1.max(tz2));

		if tmax >= tmin.max(0.0) && tmin <= max_t {
			Some(tmin.max(0.0))
		} else {
			None
		}
	}
}
