//! Resident `core.exe` session state machine and local loopback IPC server.
//!
//! Keeps one warm background process alive so Blender and the GPUI AutoRig Studio
//! stay synchronized with sub-millisecond latency and zero cold-start lag.

use crate::bvh::MeshBvh;
use crate::math3d::Vec3;
use crate::solver;
use bc_ipc::{
	BlenderCommand, CharacterMeta, CoreRequest, CoreResponse, EndpointFile, MeshData, RigConfig,
	RigPointer, RigSpec, RigStage, SessionState, endpoint_file_path, read_frame, runtime_state_dir,
	write_frame,
};
use std::collections::HashMap;
use std::io;
use std::net::{TcpListener, TcpStream};
use std::sync::{
	Arc, Mutex,
	atomic::{AtomicBool, Ordering},
};

/// In-memory AutoRig session owned by `core.exe`.
pub struct CoreSession {
	revision: u64,
	blender_connected: bool,
	mesh: MeshData,
	bvh: MeshBvh,
	stage: RigStage,
	mirror_x: bool,
	config: RigConfig,
	meta: CharacterMeta,
	body_pointers: Vec<RigPointer>,
	hand_foot_pointers: Vec<RigPointer>,
	rig_preview: RigSpec,
	pose_euler_deg: HashMap<String, [f32; 3]>,
	blender_queue: Vec<BlenderCommand>,
	pending_ui_wake: Option<String>,
	notice: String,
}

impl Default for CoreSession {
	fn default() -> Self {
		Self::new()
	}
}

impl CoreSession {
	/// Create a fresh session preloaded with the built-in 3D sample humanoid so the
	/// viewport and AutoRig controls are live immediately on boot.
	pub fn new() -> Self {
		let mesh = solver::build_default_humanoid_mesh();
		let mut session = Self {
			revision: 1,
			blender_connected: false,
			mesh: MeshData::default(),
			bvh: MeshBvh::default(),
			stage: RigStage::Front,
			mirror_x: true,
			config: RigConfig::default(),
			meta: CharacterMeta::default(),
			body_pointers: Vec::new(),
			hand_foot_pointers: Vec::new(),
			rig_preview: RigSpec::default(),
			pose_euler_deg: HashMap::new(),
			blender_queue: Vec::new(),
			pending_ui_wake: None,
			notice: "core.exe ready — sample 3D humanoid loaded until Blender pushes a mesh."
				.to_string(),
		};
		session.load_mesh_internal(mesh, RigConfig::default(), false);
		session
	}

	/// Export a serializable snapshot of the current session for Studio or Blender.
	pub fn snapshot(&self) -> SessionState {
		let mut pose_vec: Vec<(String, [f32; 3])> = self
			.pose_euler_deg
			.iter()
			.map(|(k, &v)| (k.clone(), v))
			.collect();
		pose_vec.sort_by(|a, b| a.0.cmp(&b.0));

		SessionState {
			revision: self.revision,
			blender_connected: self.blender_connected,
			mesh_name: self.mesh.name.clone(),
			vertex_count: self.mesh.vertices.len(),
			triangle_count: self.mesh.triangles.len(),
			stage: self.stage,
			mirror_x: self.mirror_x,
			config: self.config.clone(),
			meta: self.meta.clone(),
			body_pointers: self.body_pointers.clone(),
			hand_foot_pointers: self.hand_foot_pointers.clone(),
			rig_preview: self.rig_preview.clone(),
			pose_euler_deg: pose_vec,
			notice: self.notice.clone(),
		}
	}

	fn active_pointers(&self) -> Vec<RigPointer> {
		let mut all = self.body_pointers.clone();
		if self.config.include_fingers || self.config.include_toes {
			all.extend(self.hand_foot_pointers.clone());
		}
		all
	}

	fn rebuild_rig_preview(&mut self) {
		let all = self.active_pointers();
		let rig_name = if self.mesh.name.is_empty() {
			"BetterCharacter_Rig".to_string()
		} else {
			format!("{}_Rig", self.mesh.name.replace(' ', "_"))
		};
		self.rig_preview = solver::build_rig_spec(&all, &self.config, &rig_name);
	}

	fn regenerate_pointers(&mut self, yaw_deg: f32) {
		let (body, meta) = solver::detect_body_pointers(&self.mesh.vertices, yaw_deg, &self.config);
		self.body_pointers = body;
		self.meta = meta;
		self.hand_foot_pointers = solver::generate_hand_foot_pointers(
			&self.body_pointers,
			&self.meta,
			self.config.include_fingers,
			self.config.include_toes,
		);
		self.rebuild_rig_preview();
	}

	fn load_mesh_internal(&mut self, mesh: MeshData, config: RigConfig, from_blender: bool) {
		self.bvh = MeshBvh::build(&mesh.vertices, &mesh.triangles);
		self.mesh = mesh;
		self.config = config;
		self.blender_connected = from_blender;
		self.stage = RigStage::Front;
		self.pose_euler_deg.clear();
		self.regenerate_pointers(0.0);
		self.revision += 1;
		self.notice = if from_blender {
			format!(
				"Synced '{}' from Blender ({} verts, {} tris).",
				self.mesh.name,
				self.mesh.vertices.len(),
				self.mesh.triangles.len()
			)
		} else {
			format!(
				"Loaded preview '{}' ({} verts, {} tris).",
				self.mesh.name,
				self.mesh.vertices.len(),
				self.mesh.triangles.len()
			)
		};
	}

	fn apply_pointer_position(&mut self, id: &str, new_pos: Vec3, mirror_x: bool) -> bool {
		let mut updated = false;
		let mut mirror_target: Option<String> = None;

		for list in [&mut self.body_pointers, &mut self.hand_foot_pointers] {
			if let Some(ptr) = list.iter_mut().find(|p| p.id == id) {
				ptr.pos = new_pos.to_array();
				updated = true;
				if mirror_x {
					mirror_target = solver::mirror_pointer_id(id);
				}
				break;
			}
		}

		if let Some(mir_id) = mirror_target {
			let mir_pos = solver::mirror_world_point(new_pos, &self.meta).to_array();
			for list in [&mut self.body_pointers, &mut self.hand_foot_pointers] {
				if let Some(mir_ptr) = list.iter_mut().find(|p| p.id == mir_id) {
					mir_ptr.pos = mir_pos;
					break;
				}
			}
		}

		if updated {
			self.rebuild_rig_preview();
			self.revision += 1;
		}
		updated
	}

	/// Process a single `CoreRequest` and return the corresponding `CoreResponse`.
	pub fn handle(&mut self, req: CoreRequest, shutdown: &AtomicBool) -> CoreResponse {
		match req {
			CoreRequest::Ping => CoreResponse::Pong {
				version: env!("CARGO_PKG_VERSION").to_string(),
				pid: std::process::id(),
				revision: self.revision,
				has_mesh: !self.mesh.vertices.is_empty(),
			},
			CoreRequest::GetState => CoreResponse::State {
				state: self.snapshot(),
			},
			CoreRequest::GetMesh => CoreResponse::Mesh {
				mesh: self.mesh.clone(),
			},
			CoreRequest::LoadMesh {
				mesh,
				config,
				from_blender,
			} => {
				self.load_mesh_internal(mesh, config, from_blender);
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::UpdateConfig { config } => {
				let yaw = self.meta.facing_yaw;
				self.config = config;
				self.regenerate_pointers(yaw);
				self.revision += 1;
				self.notice = format!(
					"Updated rig pattern ({:?}) — {} bones ready.",
					self.meta.resolved_archetype,
					self.rig_preview.bones.len()
				);
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::SetFacingYaw { yaw_deg } => {
				let norm = ((yaw_deg % 360.0) + 360.0) % 360.0;
				self.regenerate_pointers(norm);
				self.revision += 1;
				self.notice = format!("Front orientation set to {:.0}°.", norm);
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::SetMirrorX { enabled } => {
				self.mirror_x = enabled;
				self.revision += 1;
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::SetStage { stage } => {
				self.stage = stage;
				if stage == RigStage::Hands {
					self.hand_foot_pointers = solver::generate_hand_foot_pointers(
						&self.body_pointers,
						&self.meta,
						self.config.include_fingers,
						self.config.include_toes,
					);
				}
				self.rebuild_rig_preview();
				self.revision += 1;
				self.notice = format!("Stage {} / 4 · {}", stage.number(), stage.title());
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::MovePointer { id, pos, mirror_x } => {
				self.apply_pointer_position(&id, Vec3::from_array(pos), mirror_x);
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::RaycastMovePointer {
				id,
				ray_origin,
				ray_dir,
				plane_normal,
				mirror_x,
				snap_volume,
			} => {
				let origin = Vec3::from_array(ray_origin);
				let dir = Vec3::from_array(ray_dir).normalized();
				let mut new_pos = if snap_volume && !self.bvh.is_empty() {
					self.bvh
						.raycast_volume_center(origin, dir, Some(self.meta.height * 0.38))
				} else {
					None
				};

				if new_pos.is_none() {
					// Fallback: intersect the camera plane passing through the current pointer.
					let current = self
						.body_pointers
						.iter()
						.chain(self.hand_foot_pointers.iter())
						.find(|p| p.id == id)
						.map(|p| Vec3::from_array(p.pos));
					if let Some(cur) = current {
						let n = Vec3::from_array(plane_normal).normalized();
						let denom = dir.dot(n);
						if denom.abs() > 1e-5 {
							let t = (cur - origin).dot(n) / denom;
							new_pos = Some(origin + dir * t);
						}
					}
				}

				if let Some(pos) = new_pos {
					self.apply_pointer_position(&id, pos, mirror_x);
				}
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::RecenterPointer { id, mirror_x } => {
				let current = self
					.body_pointers
					.iter()
					.chain(self.hand_foot_pointers.iter())
					.find(|p| p.id == id)
					.map(|p| Vec3::from_array(p.pos));
				if let Some(cur) = current {
					let centered = self
						.bvh
						.recenter_inside_volume(cur, self.meta.height * 0.14);
					self.apply_pointer_position(&id, centered, mirror_x);
					self.notice = format!("Recentered '{id}' inside mesh volume.");
				}
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::RecenterAll => {
				let radius = self.meta.height * 0.14;
				for ptr in &mut self.body_pointers {
					if ptr.kind != bc_ipc::PointerKind::Root {
						let p = Vec3::from_array(ptr.pos);
						ptr.pos = self.bvh.recenter_inside_volume(p, radius).to_array();
					}
				}
				self.rebuild_rig_preview();
				self.revision += 1;
				self.notice = "Recentered all body joints inside mesh volume.".to_string();
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::SetPoseBone {
				bone_name,
				euler_deg,
			} => {
				self.pose_euler_deg.insert(bone_name, euler_deg);
				self.revision += 1;
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::ResetPose => {
				self.pose_euler_deg.clear();
				self.blender_queue.push(BlenderCommand::ResetPose);
				self.revision += 1;
				self.notice = "Pose reset to rest transform.".to_string();
				CoreResponse::State {
					state: self.snapshot(),
				}
			}
			CoreRequest::BuildRig { push_to_blender } => {
				self.rebuild_rig_preview();
				let spec = self.rig_preview.clone();
				if push_to_blender {
					self.blender_queue
						.push(BlenderCommand::BuildRig { spec: spec.clone() });
				}
				self.stage = RigStage::PostEdit;
				self.revision += 1;
				self.notice = if push_to_blender {
					format!(
						"Built rig ({} bones) and queued armature creation in Blender.",
						spec.bones.len()
					)
				} else {
					format!("Built rig preview ({} bones).", spec.bones.len())
				};
				CoreResponse::RigBuilt {
					spec,
					state: self.snapshot(),
				}
			}
			CoreRequest::QueueBlenderCommand { command } => {
				self.blender_queue.push(command);
				self.revision += 1;
				CoreResponse::Ok {
					message: "Queued command for Blender.".to_string(),
				}
			}
			CoreRequest::PollBlenderCommands => {
				self.blender_connected = true;
				let commands = std::mem::take(&mut self.blender_queue);
				CoreResponse::BlenderCommands { commands }
			}
			CoreRequest::SavePattern { name } => {
				let all = self.active_pointers();
				match solver::save_pattern_memory(&name, &all, &self.meta) {
					Ok(path) => {
						let text = path.to_string_lossy().to_string();
						self.notice = format!("Saved pattern to {text}");
						CoreResponse::PatternSaved { path: text }
					}
					Err(err) => CoreResponse::Error {
						message: format!("Failed to save pattern: {err}"),
					},
				}
			}
			CoreRequest::WakeUi { ui } => {
				self.pending_ui_wake = Some(ui);
				CoreResponse::Ok {
					message: "UI wake queued.".to_string(),
				}
			}
			CoreRequest::PollUiWake => CoreResponse::UiWake {
				ui: self.pending_ui_wake.take(),
			},
			CoreRequest::Shutdown => {
				shutdown.store(true, Ordering::SeqCst);
				CoreResponse::Ok {
					message: "core.exe shutting down.".to_string(),
				}
			}
		}
	}
}

/// Handle a single client connection (one request/response round-trip per connection).
fn handle_stream(
	mut stream: TcpStream,
	session: &Arc<Mutex<CoreSession>>,
	shutdown: &Arc<AtomicBool>,
) {
	let _ = stream.set_nodelay(true);
	let request: CoreRequest = match read_frame(&mut stream) {
		Ok(req) => req,
		Err(err) => {
			let _ = write_frame(
				&mut stream,
				&CoreResponse::Error {
					message: format!("Invalid request frame: {err}"),
				},
			);
			return;
		}
	};

	let response = match session.lock() {
		Ok(mut guard) => guard.handle(request, shutdown),
		Err(_) => CoreResponse::Error {
			message: "Core session lock poisoned".to_string(),
		},
	};
	let _ = write_frame(&mut stream, &response);
}

/// Start the resident `core.exe` loopback daemon on `127.0.0.1:<port>` (0 = ephemeral).
pub fn serve(port: u16) -> io::Result<()> {
	let listener = TcpListener::bind(("127.0.0.1", port))?;
	let bound_port = listener.local_addr()?.port();

	let state_dir = runtime_state_dir();
	std::fs::create_dir_all(&state_dir)?;
	let endpoint = EndpointFile {
		pid: std::process::id(),
		port: bound_port,
		version: env!("CARGO_PKG_VERSION").to_string(),
	};
	let ep_path = endpoint_file_path();
	std::fs::write(
		&ep_path,
		serde_json::to_string_pretty(&endpoint).unwrap_or_default(),
	)?;

	let session = Arc::new(Mutex::new(CoreSession::new()));
	let shutdown = Arc::new(AtomicBool::new(false));

	for incoming in listener.incoming() {
		if shutdown.load(Ordering::SeqCst) {
			break;
		}
		if let Ok(stream) = incoming {
			handle_stream(stream, &session, &shutdown);
			if shutdown.load(Ordering::SeqCst) {
				break;
			}
		}
	}

	let _ = std::fs::remove_file(&ep_path);
	Ok(())
}
