//! Shared IPC protocol and loopback transport for BetterCharacter.
//!
//! `core.exe` (`bc-core`), the GPUI Studio companion (`better-character`), and
//! the Blender Python bridge (`core_bridge.py`) all speak this exact length-prefixed
//! JSON protocol over `127.0.0.1`. Using local loopback TCP keeps latency sub-millisecond
//! while working identically on Windows, Linux, and macOS with zero platform-specific
//! pipe or socket dependencies in Blender's embedded Python.

use serde::{Deserialize, Serialize};
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::time::Duration;

/// Maximum accepted IPC frame payload size (64 MiB — large enough for dense character meshes).
pub const MAX_FRAME_BYTES: usize = 64 * 1024 * 1024;

/// Active AutoRig workflow stage shared across `core.exe`, Studio UI, and Blender.
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum RigStage {
	#[default]
	Front,
	Body,
	Hands,
	PostEdit,
}

impl RigStage {
	/// 1-based stage index for display in the stage stepper.
	pub const fn number(self) -> u8 {
		match self {
			Self::Front => 1,
			Self::Body => 2,
			Self::Hands => 3,
			Self::PostEdit => 4,
		}
	}

	/// Short human-readable title for the active stage.
	pub const fn title(self) -> &'static str {
		match self {
			Self::Front => "Front orientation",
			Self::Body => "Body joints",
			Self::Hands => "Fingers & toes",
			Self::PostEdit => "Post-edit rig",
		}
	}

	/// Concise guidance line shown in the AutoRig header/status area.
	pub const fn description(self) -> &'static str {
		match self {
			Self::Front => {
				"Confirm which side of the character is facing forward before placing joints."
			}
			Self::Body => {
				"Drag body pointers inside the mesh volume. Mirror X keeps paired joints symmetric."
			}
			Self::Hands => {
				"Refine finger and toe chains anchored to the confirmed wrist and ankle joints."
			}
			Self::PostEdit => {
				"Preview the solved rig, test 3D pose rotations, and push the armature to Blender."
			}
		}
	}
}

/// Supported topology archetypes for the Dynamic Pattern Auto-Rigger.
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Archetype {
	#[default]
	Auto,
	Humanoid,
	MultiArm,
	Radial,
}

impl Archetype {
	/// Display label shown in the AutoRig inspector dropdown/cycle button.
	pub const fn label(self) -> &'static str {
		match self {
			Self::Auto => "Auto Detect",
			Self::Humanoid => "Humanoid",
			Self::MultiArm => "Multi-Arm",
			Self::Radial => "Radial / Tentacle",
		}
	}

	/// Cycle to the next archetype option.
	pub const fn next(self) -> Self {
		match self {
			Self::Auto => Self::Humanoid,
			Self::Humanoid => Self::MultiArm,
			Self::MultiArm => Self::Radial,
			Self::Radial => Self::Auto,
		}
	}
}

/// Semantic role of a 3D rig pointer.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PointerKind {
	Root,
	Core,
	Joint,
	End,
}

/// Logical group used to separate Body placement (Stage 2) from Fingers/Toes (Stage 3).
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PointerGroup {
	#[default]
	Body,
	Fingers,
	Toes,
}

/// Lateral symmetry tag for a pointer (`C` = center, `L` = left, `R` = right, `X` = extra/radial).
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PointerSide {
	C,
	L,
	R,
	X,
}

/// Editable 3D rig pointer managed by `core.exe` and manipulated in the 2D3D/3D viewport.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RigPointer {
	pub id: String,
	pub label: String,
	pub kind: PointerKind,
	pub side: PointerSide,
	pub parent: Option<String>,
	pub pos: [f32; 3],
	#[serde(default)]
	pub pole_dir: Option<[f32; 3]>,
	#[serde(default)]
	pub extra_chain: bool,
	#[serde(default)]
	pub group: PointerGroup,
}

/// User-configurable AutoRig options synchronized between Blender, `core.exe`, and Studio UI.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RigConfig {
	#[serde(default)]
	pub archetype: Archetype,
	#[serde(default)]
	pub include_fingers: bool,
	#[serde(default)]
	pub include_toes: bool,
	#[serde(default)]
	pub extra_arm_pairs: u8,
	#[serde(default)]
	pub tentacle_count: u8,
	#[serde(default = "default_tentacle_segments")]
	pub tentacle_segments: u8,
	#[serde(default = "default_true")]
	pub add_twist_bones: bool,
	#[serde(default = "default_true")]
	pub add_eye_aim: bool,
	#[serde(default)]
	pub add_basic_face: bool,
	#[serde(default = "default_true")]
	pub auto_bind_weights: bool,
}

fn default_tentacle_segments() -> u8 {
	5
}

fn default_true() -> bool {
	true
}

impl Default for RigConfig {
	fn default() -> Self {
		Self {
			archetype: Archetype::Auto,
			include_fingers: false,
			include_toes: false,
			extra_arm_pairs: 0,
			tentacle_count: 0,
			tentacle_segments: 5,
			add_twist_bones: true,
			add_eye_aim: true,
			add_basic_face: false,
			auto_bind_weights: true,
		}
	}
}

/// Triangulated world-space character mesh uploaded from Blender (or loaded as a sample).
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct MeshData {
	pub name: String,
	pub vertices: Vec<[f32; 3]>,
	pub triangles: Vec<[u32; 3]>,
}

/// Character bounding metadata computed by `core.exe` for camera framing and symmetry.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CharacterMeta {
	pub resolved_archetype: Archetype,
	pub height: f32,
	pub floor_z: f32,
	pub center: [f32; 3],
	pub facing_yaw: f32,
	pub canon_sym_x: f32,
}

impl Default for CharacterMeta {
	fn default() -> Self {
		Self {
			resolved_archetype: Archetype::Humanoid,
			height: 1.8,
			floor_z: 0.0,
			center: [0.0, 0.0, 0.9],
			facing_yaw: 0.0,
			canon_sym_x: 0.0,
		}
	}
}

/// Single finalized bone definition produced by `core.exe` for Blender's `rig_builder.py`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct BoneSpec {
	pub name: String,
	pub head: [f32; 3],
	pub tail: [f32; 3],
	pub parent: Option<String>,
	pub deform: bool,
	pub roll_axis: Option<[f32; 3]>,
	pub collection: String,
}

/// Optional bone constraint (such as Damped Track for Eye Aim Look-At).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ConstraintSpec {
	pub bone_name: String,
	pub kind: String,
	pub subtarget: String,
	pub track_axis: String,
}

/// Complete, Blender-ready armature specification generated by `core.exe`.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct RigSpec {
	pub rig_name: String,
	pub auto_bind_weights: bool,
	pub bones: Vec<BoneSpec>,
	pub constraints: Vec<ConstraintSpec>,
}

/// Command queued by Studio UI for the Blender Python bridge to execute in the live scene.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "cmd", rename_all = "snake_case")]
pub enum BlenderCommand {
	BuildRig { spec: RigSpec },
	SetArmatureMode { mode: String },
	ResetPose,
	RebindWeights,
	SyncMeshRequest,
}

/// Full synchronized AutoRig session snapshot returned by `core.exe`.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct SessionState {
	pub revision: u64,
	pub blender_connected: bool,
	pub mesh_name: String,
	pub vertex_count: usize,
	pub triangle_count: usize,
	pub stage: RigStage,
	pub mirror_x: bool,
	pub config: RigConfig,
	pub meta: CharacterMeta,
	pub body_pointers: Vec<RigPointer>,
	pub hand_foot_pointers: Vec<RigPointer>,
	pub rig_preview: RigSpec,
	pub pose_euler_deg: Vec<(String, [f32; 3])>,
	pub notice: String,
}

/// Request envelope sent from Blender or Studio UI to `core.exe`.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum CoreRequest {
	Ping,
	GetState,
	GetMesh,
	LoadMesh {
		mesh: MeshData,
		config: RigConfig,
		from_blender: bool,
	},
	UpdateConfig {
		config: RigConfig,
	},
	SetFacingYaw {
		yaw_deg: f32,
	},
	SetMirrorX {
		enabled: bool,
	},
	SetStage {
		stage: RigStage,
	},
	MovePointer {
		id: String,
		pos: [f32; 3],
		mirror_x: bool,
	},
	RaycastMovePointer {
		id: String,
		ray_origin: [f32; 3],
		ray_dir: [f32; 3],
		plane_normal: [f32; 3],
		mirror_x: bool,
		snap_volume: bool,
	},
	RecenterPointer {
		id: String,
		mirror_x: bool,
	},
	RecenterAll,
	SetPoseBone {
		bone_name: String,
		euler_deg: [f32; 3],
	},
	ResetPose,
	BuildRig {
		push_to_blender: bool,
	},
	QueueBlenderCommand {
		command: BlenderCommand,
	},
	PollBlenderCommands,
	SavePattern {
		name: String,
	},
	WakeUi {
		ui: String,
	},
	PollUiWake,
	Shutdown,
}

/// Response envelope returned by `core.exe`.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum CoreResponse {
	Pong {
		version: String,
		pid: u32,
		revision: u64,
		has_mesh: bool,
	},
	State {
		state: SessionState,
	},
	Mesh {
		mesh: MeshData,
	},
	RigBuilt {
		spec: RigSpec,
		state: SessionState,
	},
	BlenderCommands {
		commands: Vec<BlenderCommand>,
	},
	UiWake {
		ui: Option<String>,
	},
	PatternSaved {
		path: String,
	},
	Ok {
		message: String,
	},
	Error {
		message: String,
	},
}

/// Discovery record written by `core.exe` so Blender and Studio connect in <1ms.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EndpointFile {
	pub pid: u32,
	pub port: u16,
	pub version: String,
}

/// Return the cross-platform runtime directory where `core.exe` writes `core.json`.
pub fn runtime_state_dir() -> PathBuf {
	if let Ok(custom) = std::env::var("BETTER_CHARACTER_STATE_DIR") {
		if !custom.trim().is_empty() {
			return PathBuf::from(custom);
		}
	}
	#[cfg(target_os = "windows")]
	{
		if let Ok(local) = std::env::var("LOCALAPPDATA") {
			return PathBuf::from(local).join("BetterCharacter");
		}
	}
	#[cfg(not(target_os = "windows"))]
	{
		if let Ok(xdg) = std::env::var("XDG_CACHE_HOME") {
			if !xdg.trim().is_empty() {
				return PathBuf::from(xdg).join("better-character");
			}
		}
		if let Ok(home) = std::env::var("HOME") {
			return PathBuf::from(home).join(".cache").join("better-character");
		}
	}
	std::env::temp_dir().join("better-character")
}

/// Path to the `core.json` endpoint discovery file.
pub fn endpoint_file_path() -> PathBuf {
	runtime_state_dir().join("core.json")
}

/// Read the active `core.json` endpoint record if present.
pub fn read_endpoint() -> io::Result<EndpointFile> {
	let path = endpoint_file_path();
	let text = std::fs::read_to_string(path)?;
	serde_json::from_str(&text).map_err(|err| io::Error::new(io::ErrorKind::InvalidData, err))
}

/// Write a length-prefixed JSON frame to any stream.
pub fn write_frame<W: Write, T: Serialize>(stream: &mut W, payload: &T) -> io::Result<()> {
	let encoded = serde_json::to_vec(payload)
		.map_err(|err| io::Error::new(io::ErrorKind::InvalidData, err))?;
	if encoded.len() > MAX_FRAME_BYTES {
		return Err(io::Error::new(
			io::ErrorKind::InvalidInput,
			"IPC frame exceeds maximum allowed size",
		));
	}
	let len = (encoded.len() as u32).to_le_bytes();
	stream.write_all(&len)?;
	stream.write_all(&encoded)?;
	stream.flush()
}

/// Read a length-prefixed JSON frame from any stream.
pub fn read_frame<R: Read, T: for<'de> Deserialize<'de>>(stream: &mut R) -> io::Result<T> {
	let mut len_buf = [0u8; 4];
	stream.read_exact(&mut len_buf)?;
	let len = u32::from_le_bytes(len_buf) as usize;
	if len == 0 || len > MAX_FRAME_BYTES {
		return Err(io::Error::new(
			io::ErrorKind::InvalidData,
			format!("Invalid IPC frame size: {len}"),
		));
	}
	let mut buf = vec![0u8; len];
	stream.read_exact(&mut buf)?;
	serde_json::from_slice(&buf).map_err(|err| io::Error::new(io::ErrorKind::InvalidData, err))
}

/// Synchronous local IPC client used by Studio UI and CLI tooling to talk to `core.exe`.
#[derive(Clone, Debug)]
pub struct CoreClient {
	addr: SocketAddr,
	timeout: Duration,
}

impl CoreClient {
	/// Create a client targeting a known loopback port.
	pub fn new(port: u16) -> Self {
		Self {
			addr: SocketAddr::from(([127, 0, 0, 1], port)),
			timeout: Duration::from_secs(5),
		}
	}

	/// Discover a running `core.exe` daemon via `core.json` and verify it responds to `Ping`.
	pub fn discover() -> io::Result<Self> {
		let ep = read_endpoint()?;
		let client = Self::new(ep.port);
		match client.call(&CoreRequest::Ping)? {
			CoreResponse::Pong { .. } => Ok(client),
			other => Err(io::Error::new(
				io::ErrorKind::InvalidData,
				format!("Unexpected ping response: {other:?}"),
			)),
		}
	}

	/// Send a single request to `core.exe` and return its decoded response.
	pub fn call(&self, request: &CoreRequest) -> io::Result<CoreResponse> {
		let mut stream = TcpStream::connect_timeout(&self.addr, self.timeout)?;
		let _ = stream.set_nodelay(true);
		let _ = stream.set_read_timeout(Some(self.timeout));
		let _ = stream.set_write_timeout(Some(self.timeout));
		write_frame(&mut stream, request)?;
		read_frame(&mut stream)
	}
}
