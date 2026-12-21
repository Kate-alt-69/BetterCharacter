//! Dedicated AutoRig GPUI Studio interface powered by `core.exe` (`bc-core`) and `bc-engine`.
//!
//! Architecture:
//! - GPUI owns the responsive desktop UI chrome (top stage stepper, floating viewport controls,
//!   collapsible right inspector + live joint outliner, and bottom action bar).
//! - `bc-engine` runs alongside GPUI as the dedicated 2D3D / 3D viewport rasterizer and
//!   3D-to-2D pointer projector.
//! - `core.exe` acts as the persistent headless brains over loopback IPC (`bc-ipc`), with an
//!   in-process `CoreSession` fallback so every control and 3D rig operation works even offline.

use bc_core::server::CoreSession;
use bc_engine::{
	FrameBuffer, OrbitCamera, ProjectedPointer, RenderMode, ViewportOptions, pick_pointer,
	render_viewport,
};
use bc_ipc::{
	BlenderCommand, CoreClient, CoreRequest, CoreResponse, MeshData, RigPointer, RigStage,
	SessionState,
};
use gpui::{
	App, Bounds, Context, ImageFrame, IntoElement, MouseButton, MouseDownEvent, MouseMoveEvent,
	MouseUpEvent, Render, RenderImage, ScrollDelta, ScrollEvent, SharedString, TaskExt, Window,
	WindowBounds, WindowOptions, div, img, prelude::*, px, rgb, size,
};
use gpui_platform::application;
use std::rc::Rc;
use std::sync::{Arc, atomic::AtomicBool};
use std::time::Duration;

use crate::ui_mode::UiMode;

/// Viewport resolution rendered by `bc-engine` and composited natively inside GPUI.
const VIEWPORT_W: u32 = 960;
const VIEWPORT_H: u32 = 720;

/// Active backend transport: live `core.exe` daemon when running, or embedded `CoreSession`.
enum CoreBackend {
	Daemon(CoreClient),
	Embedded(CoreSession),
}

impl CoreBackend {
	fn connect() -> Self {
		if let Ok(client) = CoreClient::discover() {
			Self::Daemon(client)
		} else {
			Self::Embedded(CoreSession::new())
		}
	}

	fn is_daemon(&self) -> bool {
		matches!(self, Self::Daemon(_))
	}

	fn request(&mut self, req: CoreRequest) -> CoreResponse {
		match self {
			Self::Daemon(client) => match client.call(&req) {
				Ok(resp) => resp,
				Err(err) => CoreResponse::Error {
					message: format!("core.exe disconnected: {err}"),
				},
			},
			Self::Embedded(session) => {
				let shutdown = AtomicBool::new(false);
				session.handle(req, &shutdown)
			}
		}
	}
}

/// Active pointer interaction inside the `bc-engine` viewport.
#[derive(Clone, Debug, PartialEq)]
enum DragAction {
	None,
	Orbit { last_x: f32, last_y: f32 },
	Pointer { id: String },
}

/// Root GPUI state for the dedicated BetterCharacter AutoRig window.
struct AutoRigApp {
	mode: UiMode,
	backend: CoreBackend,
	state: SessionState,
	mesh: MeshData,
	camera: OrbitCamera,
	viewport_opts: ViewportOptions,
	framebuffer: FrameBuffer,
	rendered_image: Option<Arc<RenderImage>>,
	projected: Vec<ProjectedPointer>,
	selected_pointer: Option<String>,
	hover_pointer: Option<String>,
	drag: DragAction,
	inspector_open: bool,
	viewport_origin: (f32, f32),
	viewport_size: (f32, f32),
	status_line: SharedString,
}

impl AutoRigApp {
	fn new(mode: UiMode) -> Self {
		let mut backend = CoreBackend::connect();
		let mut state = match backend.request(CoreRequest::GetState) {
			CoreResponse::State { state } => state,
			_ => SessionState::default(),
		};
		let mesh = match backend.request(CoreRequest::GetMesh) {
			CoreResponse::Mesh { mesh } => mesh,
			_ => MeshData::default(),
		};

		if mode == UiMode::PostEdit && state.stage != RigStage::PostEdit {
			if let CoreResponse::State { state: next } = backend.request(CoreRequest::SetStage {
				stage: RigStage::PostEdit,
			}) {
				state = next;
			}
		}

		let mut camera = OrbitCamera::default();
		camera.frame_character(state.meta.center, state.meta.height);
		camera.snap_front(state.meta.facing_yaw);

		let status_line: SharedString = state.notice.clone().into();
		let mut app = Self {
			mode,
			backend,
			state,
			mesh,
			camera,
			viewport_opts: ViewportOptions::default(),
			framebuffer: FrameBuffer::new(VIEWPORT_W, VIEWPORT_H),
			rendered_image: None,
			projected: Vec::new(),
			selected_pointer: None,
			hover_pointer: None,
			drag: DragAction::None,
			inspector_open: true,
			viewport_origin: (12.0, 56.0),
			viewport_size: (VIEWPORT_W as f32, VIEWPORT_H as f32),
			status_line,
		};
		app.rerender_viewport();
		app
	}

	/// Reconnect to `core.exe` and pull the latest mesh + session state from Blender.
	fn sync_from_core(&mut self) {
		if !self.backend.is_daemon() {
			if let Ok(client) = CoreClient::discover() {
				self.backend = CoreBackend::Daemon(client);
			}
		}
		if let CoreResponse::State { state } = self.backend.request(CoreRequest::GetState) {
			self.state = state;
			self.status_line = self.state.notice.clone().into();
		}
		if let CoreResponse::Mesh { mesh } = self.backend.request(CoreRequest::GetMesh) {
			self.mesh = mesh;
		}
		self.camera
			.frame_character(self.state.meta.center, self.state.meta.height);
		self.rerender_viewport();
	}

	/// Send a `CoreRequest` to `core.exe`, apply any returned `SessionState`, and refresh the frame.
	fn dispatch(&mut self, req: CoreRequest) {
		match self.backend.request(req) {
			CoreResponse::State { state } => {
				self.status_line = state.notice.clone().into();
				self.state = state;
			}
			CoreResponse::RigBuilt { state, .. } => {
				self.status_line = state.notice.clone().into();
				self.state = state;
			}
			CoreResponse::PatternSaved { path } => {
				self.status_line = format!("Saved pattern memory: {path}").into();
			}
			CoreResponse::Ok { message } => {
				self.status_line = message.into();
			}
			CoreResponse::Error { message } => {
				self.status_line = message.into();
			}
			_ => {}
		}
		self.rerender_viewport();
	}

	/// Active pointers visible in the current AutoRig stage.
	fn visible_pointers(&self) -> Vec<RigPointer> {
		let mut list = self.state.body_pointers.clone();
		if self.state.stage == RigStage::Hands || self.state.stage == RigStage::PostEdit {
			if self.state.config.include_fingers || self.state.config.include_toes {
				list.extend(self.state.hand_foot_pointers.clone());
			}
		}
		list
	}

	/// Render a fresh 2D3D or 3D frame via `bc-engine` and wrap it as a GPUI `RenderImage`.
	fn rerender_viewport(&mut self) {
		let pointers = self.visible_pointers();
		self.projected = render_viewport(
			&mut self.framebuffer,
			&self.camera,
			&self.mesh,
			self.state.stage,
			&pointers,
			self.selected_pointer.as_deref(),
			self.hover_pointer.as_deref(),
			self.state.meta.center,
			self.state.meta.floor_z,
			self.state.meta.height,
			self.viewport_opts,
		);

		// Convert bc-engine RGBA8 framebuffer into tightly packed BGRA8 for GPUI RenderImage.
		let mut bgra = Vec::with_capacity(self.framebuffer.rgba.len());
		for px_rgba in self.framebuffer.rgba.chunks_exact(4) {
			bgra.push(px_rgba[2]);
			bgra.push(px_rgba[1]);
			bgra.push(px_rgba[0]);
			bgra.push(px_rgba[3]);
		}
		if let Ok(frame) = ImageFrame::from_bgra(
			self.framebuffer.width,
			self.framebuffer.height,
			bgra,
			Duration::ZERO,
		) {
			self.rendered_image = Some(Arc::new(RenderImage::from_frames([frame])));
		}
	}

	/// Convert a GPUI window mouse coordinate into `bc-engine` framebuffer pixel space.
	fn window_to_fb(&self, wx: f32, wy: f32) -> (f32, f32) {
		let rel_x = (wx - self.viewport_origin.0).clamp(0.0, self.viewport_size.0.max(1.0));
		let rel_y = (wy - self.viewport_origin.1).clamp(0.0, self.viewport_size.1.max(1.0));
		let sx = rel_x * (self.framebuffer.width as f32 / self.viewport_size.0.max(1.0));
		let sy = rel_y * (self.framebuffer.height as f32 / self.viewport_size.1.max(1.0));
		(sx, sy)
	}

	fn render_top_bar(&self, cx: &Context<Self>) -> impl IntoElement {
		let conn_label = if self.state.blender_connected {
			"BLENDER LIVE"
		} else if self.backend.is_daemon() {
			"CORE READY"
		} else {
			"STANDALONE PREVIEW"
		};
		let conn_dot = if self.state.blender_connected {
			0x48d98b
		} else if self.backend.is_daemon() {
			0x45c8ef
		} else {
			0xe3b45c
		};

		let stages = [
			(RigStage::Front, "1", "Front"),
			(RigStage::Body, "2", "Body"),
			(RigStage::Hands, "3", "Fingers & Toes"),
			(RigStage::PostEdit, "4", "Post-Edit"),
		];

		let mut stepper = div().flex().items_center().gap_1();
		for (stage, num, label) in stages {
			let active = self.state.stage == stage;
			stepper = stepper.child(
				div()
					.id(format!("step-{num}"))
					.flex()
					.items_center()
					.gap_1()
					.px_2()
					.py_1()
					.rounded_sm()
					.bg(rgb(if active { 0x3b3322 } else { 0x262a31 }))
					.border_1()
					.border_color(rgb(if active { 0xd7a84b } else { 0x343a44 }))
					.cursor_pointer()
					.child(
						div()
							.flex()
							.items_center()
							.justify_center()
							.size(px(18.0))
							.rounded_full()
							.bg(rgb(if active { 0xd7a84b } else { 0x383f4a }))
							.text_xs()
							.text_color(rgb(if active { 0x16181c } else { 0xb5bcc7 }))
							.child(num),
					)
					.child(
						div()
							.text_xs()
							.text_color(rgb(if active { 0xf5e2b8 } else { 0xa5adb8 }))
							.child(label),
					)
					.on_click(cx.listener(move |this, _, _, cx| {
						this.dispatch(CoreRequest::SetStage { stage });
						cx.notify();
					})),
			);
		}

		div()
			.flex()
			.items_center()
			.justify_between()
			.h(px(46.0))
			.px_3()
			.bg(rgb(0x1e2127))
			.border_b_1()
			.border_color(rgb(0x2f343d))
			.child(
				div()
					.flex()
					.items_center()
					.gap_2()
					.child(
						div()
							.flex()
							.items_center()
							.justify_center()
							.size(px(24.0))
							.rounded_sm()
							.bg(rgb(0xd7a84b))
							.text_sm()
							.text_color(rgb(0x16181c))
							.child("B"),
					)
					.child(
						div()
							.text_sm()
							.text_color(rgb(0xf0f2f5))
							.child("BetterCharacter AutoRig"),
					)
					.child(div().text_xs().text_color(rgb(0x7c8591)).child(format!(
						"· {} ({} tris · {} bones)",
						self.state.mesh_name,
						self.state.triangle_count,
						self.state.rig_preview.bones.len()
					))),
			)
			.child(stepper)
			.child(
				div()
					.flex()
					.items_center()
					.gap_2()
					.child(div().size(px(7.0)).rounded_full().bg(rgb(conn_dot)))
					.child(div().text_xs().text_color(rgb(0xd4d8df)).child(conn_label))
					.child(action_button(cx, "Sync", false, |this, _, cx| {
						this.sync_from_core();
						cx.notify();
					}))
					.child(action_button(
						cx,
						if self.inspector_open {
							"Hide Panel"
						} else {
							"Inspector"
						},
						self.inspector_open,
						|this, _, cx| {
							this.inspector_open = !this.inspector_open;
							cx.notify();
						},
					)),
			)
	}

	fn render_viewport(&self, cx: &Context<Self>) -> impl IntoElement {
		let mode_label = match self.viewport_opts.mode {
			RenderMode::Mode2D3D => "Engine: 2D3D",
			RenderMode::Mode3D => "Engine: 3D",
		};
		let proj_label = if self.camera.orthographic {
			"Ortho"
		} else {
			"Persp"
		};

		let toolbar = div()
			.flex()
			.items_center()
			.justify_between()
			.px_2()
			.py_1()
			.bg(rgb(0x1d2128))
			.border_b_1()
			.border_color(rgb(0x2d333d))
			.child(
				div()
					.flex()
					.items_center()
					.gap_1()
					.child(action_button(
						cx,
						mode_label,
						self.viewport_opts.mode == RenderMode::Mode2D3D,
						|this, _, cx| {
							this.viewport_opts.mode = this.viewport_opts.mode.toggle();
							this.rerender_viewport();
							cx.notify();
						},
					))
					.child(action_button(
						cx,
						proj_label,
						self.camera.orthographic,
						|this, _, cx| {
							this.camera.orthographic = !this.camera.orthographic;
							this.rerender_viewport();
							cx.notify();
						},
					))
					.child(action_button(
						cx,
						if self.viewport_opts.xray {
							"X-Ray ON"
						} else {
							"X-Ray OFF"
						},
						self.viewport_opts.xray,
						|this, _, cx| {
							this.viewport_opts.xray = !this.viewport_opts.xray;
							this.rerender_viewport();
							cx.notify();
						},
					))
					.child(action_button(
						cx,
						"Wire",
						self.viewport_opts.wireframe,
						|this, _, cx| {
							this.viewport_opts.wireframe = !this.viewport_opts.wireframe;
							this.rerender_viewport();
							cx.notify();
						},
					))
					.child(action_button(
						cx,
						if self.state.mirror_x {
							"Mirror X"
						} else {
							"Mirror OFF"
						},
						self.state.mirror_x,
						|this, _, cx| {
							let next = !this.state.mirror_x;
							this.dispatch(CoreRequest::SetMirrorX { enabled: next });
							cx.notify();
						},
					)),
			)
			.child(
				div()
					.flex()
					.items_center()
					.gap_1()
					.child(action_button(cx, "Front", false, |this, _, cx| {
						this.camera.snap_front(this.state.meta.facing_yaw);
						this.rerender_viewport();
						cx.notify();
					}))
					.child(action_button(cx, "Side", false, |this, _, cx| {
						this.camera.snap_side(this.state.meta.facing_yaw);
						this.rerender_viewport();
						cx.notify();
					}))
					.child(action_button(cx, "Back", false, |this, _, cx| {
						this.camera.snap_back(this.state.meta.facing_yaw);
						this.rerender_viewport();
						cx.notify();
					}))
					.child(action_button(cx, "Fit", false, |this, _, cx| {
						this.camera
							.frame_character(this.state.meta.center, this.state.meta.height);
						this.rerender_viewport();
						cx.notify();
					})),
			);

		let canvas = div()
			.id("bc-engine-viewport")
			.flex()
			.flex_1()
			.items_center()
			.justify_center()
			.bg(rgb(0x161920))
			.cursor_crosshair()
			.children(
				self.rendered_image
					.clone()
					.map(|frame| img(frame).size_full()),
			)
			.on_mouse_down(
				MouseButton::Left,
				cx.listener(|this, event: &MouseDownEvent, _, cx| {
					let (sx, sy) =
						this.window_to_fb(f32::from(event.position.x), f32::from(event.position.y));
					if let Some(hit) = pick_pointer(&this.projected, sx, sy, 18.0) {
						let id = hit.id.clone();
						this.selected_pointer = Some(id.clone());
						this.drag = DragAction::Pointer { id };
					} else {
						this.selected_pointer = None;
						this.drag = DragAction::Orbit {
							last_x: f32::from(event.position.x),
							last_y: f32::from(event.position.y),
						};
					}
					this.rerender_viewport();
					cx.notify();
				}),
			)
			.on_mouse_down(
				MouseButton::Right,
				cx.listener(|this, event: &MouseDownEvent, _, cx| {
					this.drag = DragAction::Orbit {
						last_x: f32::from(event.position.x),
						last_y: f32::from(event.position.y),
					};
					cx.notify();
				}),
			)
			.on_mouse_move(cx.listener(|this, event: &MouseMoveEvent, _, cx| {
				let wx = f32::from(event.position.x);
				let wy = f32::from(event.position.y);
				match this.drag.clone() {
					DragAction::Orbit { last_x, last_y } => {
						this.camera.orbit(wx - last_x, wy - last_y);
						this.drag = DragAction::Orbit {
							last_x: wx,
							last_y: wy,
						};
						this.rerender_viewport();
						cx.notify();
					}
					DragAction::Pointer { id } => {
						let (sx, sy) = this.window_to_fb(wx, wy);
						let (origin, dir) = this.camera.screen_ray(
							sx,
							sy,
							this.framebuffer.width,
							this.framebuffer.height,
						);
						let basis = this.camera.basis();
						let mirror_x = this.state.mirror_x;
						this.dispatch(CoreRequest::RaycastMovePointer {
							id,
							ray_origin: origin.to_array(),
							ray_dir: dir.to_array(),
							plane_normal: basis.forward.to_array(),
							mirror_x,
							snap_volume: !event.modifiers.shift,
						});
						cx.notify();
					}
					DragAction::None => {
						let (sx, sy) = this.window_to_fb(wx, wy);
						let next_hover =
							pick_pointer(&this.projected, sx, sy, 18.0).map(|p| p.id.clone());
						if next_hover != this.hover_pointer {
							this.hover_pointer = next_hover;
							this.rerender_viewport();
							cx.notify();
						}
					}
				}
			}))
			.on_mouse_up(
				MouseButton::Left,
				cx.listener(|this, _: &MouseUpEvent, _, cx| {
					this.drag = DragAction::None;
					cx.notify();
				}),
			)
			.on_mouse_up(
				MouseButton::Right,
				cx.listener(|this, _: &MouseUpEvent, _, cx| {
					this.drag = DragAction::None;
					cx.notify();
				}),
			)
			.on_scroll(cx.listener(|this, event: &ScrollEvent, _, cx| {
				let delta_y = match event.delta {
					ScrollDelta::Lines(pt) => pt.y,
					ScrollDelta::Pixels(pt) => f32::from(pt.y) / 36.0,
				};
				this.camera.zoom(delta_y);
				this.rerender_viewport();
				cx.notify();
			}));

		let active_hint = self
			.hover_pointer
			.as_deref()
			.or(self.selected_pointer.as_deref())
			.and_then(|id| {
				self.visible_pointers()
					.into_iter()
					.find(|p| p.id == id)
					.map(|p| {
						format!(
							"Joint: {} ({:.2}, {:.2}, {:.2})",
							p.label, p.pos[0], p.pos[1], p.pos[2]
						)
					})
			})
			.unwrap_or_else(|| {
				"Left-drag joint to move (Shift = free plane) · Drag empty space to orbit · Scroll to zoom"
					.to_string()
			});

		div()
			.flex()
			.flex_col()
			.flex_1()
			.h_full()
			.rounded_sm()
			.bg(rgb(0x161920))
			.border_1()
			.border_color(rgb(0x2f3540))
			.child(toolbar)
			.child(canvas)
			.child(
				div()
					.flex()
					.items_center()
					.justify_between()
					.px_3()
					.py_1()
					.bg(rgb(0x1c2027))
					.border_t_1()
					.border_color(rgb(0x2d333d))
					.child(
						div()
							.text_xs()
							.text_color(rgb(0x98a2b0))
							.child(self.state.stage.description()),
					)
					.child(div().text_xs().text_color(rgb(0xd4b168)).child(active_hint)),
			)
	}

	fn render_inspector(&self, cx: &Context<Self>) -> impl IntoElement {
		let cfg = self.state.config.clone();
		let pointers = self.visible_pointers();

		let mut joint_list = div().flex().flex_col().gap_1();
		for p in pointers.iter().take(12) {
			let pid = p.id.clone();
			let selected = self.selected_pointer.as_deref() == Some(pid.as_str());
			joint_list = joint_list.child(
				div()
					.id(format!("joint-row-{pid}"))
					.flex()
					.items_center()
					.justify_between()
					.px_2()
					.py_1()
					.rounded_sm()
					.bg(rgb(if selected { 0x3b3322 } else { 0x242830 }))
					.border_1()
					.border_color(rgb(if selected { 0xd7a84b } else { 0x2e333c }))
					.cursor_pointer()
					.child(
						div()
							.text_xs()
							.text_color(rgb(if selected { 0xf5e2b8 } else { 0xc6ccd5 }))
							.child(p.label.clone()),
					)
					.child(
						div()
							.text_xs()
							.text_color(rgb(0x7c8694))
							.child(format!("z:{:.2}", p.pos[2])),
					)
					.on_click(cx.listener(move |this, _, _, cx| {
						this.selected_pointer = Some(pid.clone());
						this.rerender_viewport();
						cx.notify();
					})),
			);
		}

		div()
			.flex()
			.flex_col()
			.w(px(272.0))
			.h_full()
			.p_3()
			.gap_2()
			.bg(rgb(0x1f2228))
			.border_1()
			.border_color(rgb(0x2f343d))
			.child(
				div()
					.text_xs()
					.text_color(rgb(0x838d9a))
					.child("RIG PATTERN"),
			)
			.child(action_button(
				cx,
				cfg.archetype.label(),
				false,
				|this, _, cx| {
					let mut next = this.state.config.clone();
					next.archetype = next.archetype.next();
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(
				div()
					.mt_1()
					.text_xs()
					.text_color(rgb(0x838d9a))
					.child("LIMBS & APPENDAGES"),
			)
			.child(toggle_row(
				cx,
				"Fingers",
				cfg.include_fingers,
				|this, cx| {
					let mut next = this.state.config.clone();
					next.include_fingers = !next.include_fingers;
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(toggle_row(cx, "Toes", cfg.include_toes, |this, cx| {
				let mut next = this.state.config.clone();
				next.include_toes = !next.include_toes;
				this.dispatch(CoreRequest::UpdateConfig { config: next });
				cx.notify();
			}))
			.child(counter_row(
				cx,
				"Extra arm pairs",
				cfg.extra_arm_pairs,
				4,
				|this, delta, cx| {
					let mut next = this.state.config.clone();
					next.extra_arm_pairs = if delta > 0 {
						next.extra_arm_pairs.saturating_add(1).min(4)
					} else {
						next.extra_arm_pairs.saturating_sub(1)
					};
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(counter_row(
				cx,
				"Tentacles / tails",
				cfg.tentacle_count,
				12,
				|this, delta, cx| {
					let mut next = this.state.config.clone();
					next.tentacle_count = if delta > 0 {
						next.tentacle_count.saturating_add(1).min(12)
					} else {
						next.tentacle_count.saturating_sub(1)
					};
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.children((cfg.tentacle_count > 0).then(|| {
				counter_row(
					cx,
					"Chain segments",
					cfg.tentacle_segments,
					16,
					|this, delta, cx| {
						let mut next = this.state.config.clone();
						next.tentacle_segments = if delta > 0 {
							next.tentacle_segments.saturating_add(1).min(16)
						} else {
							next.tentacle_segments.saturating_sub(1).max(2)
						};
						this.dispatch(CoreRequest::UpdateConfig { config: next });
						cx.notify();
					},
				)
			}))
			.child(
				div()
					.mt_1()
					.text_xs()
					.text_color(rgb(0x838d9a))
					.child("CONTROLLERS & BINDING"),
			)
			.child(toggle_row(
				cx,
				"Twist bones",
				cfg.add_twist_bones,
				|this, cx| {
					let mut next = this.state.config.clone();
					next.add_twist_bones = !next.add_twist_bones;
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(toggle_row(
				cx,
				"Eye aim rig",
				cfg.add_eye_aim,
				|this, cx| {
					let mut next = this.state.config.clone();
					next.add_eye_aim = !next.add_eye_aim;
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(toggle_row(
				cx,
				"Basic face (jaw)",
				cfg.add_basic_face,
				|this, cx| {
					let mut next = this.state.config.clone();
					next.add_basic_face = !next.add_basic_face;
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(toggle_row(
				cx,
				"Automatic weights",
				cfg.auto_bind_weights,
				|this, cx| {
					let mut next = this.state.config.clone();
					next.auto_bind_weights = !next.auto_bind_weights;
					this.dispatch(CoreRequest::UpdateConfig { config: next });
					cx.notify();
				},
			))
			.child(
				div()
					.mt_1()
					.flex()
					.items_center()
					.justify_between()
					.child(
						div()
							.text_xs()
							.text_color(rgb(0x838d9a))
							.child(format!("RIG JOINTS ({})", pointers.len())),
					)
					.child(action_button(cx, "Recenter", false, |this, _, cx| {
						if let Some(id) = this.selected_pointer.clone() {
							let mirror_x = this.state.mirror_x;
							this.dispatch(CoreRequest::RecenterPointer { id, mirror_x });
						} else {
							this.dispatch(CoreRequest::RecenterAll);
						}
						cx.notify();
					})),
			)
			.child(joint_list)
	}

	fn render_bottom_bar(&self, cx: &Context<Self>) -> impl IntoElement {
		let actions = match self.state.stage {
			RigStage::Front => div()
				.flex()
				.items_center()
				.gap_2()
				.child(action_button(cx, "Rotate 90°", false, |this, _, cx| {
					let next = (this.state.meta.facing_yaw + 90.0) % 360.0;
					this.dispatch(CoreRequest::SetFacingYaw { yaw_deg: next });
					this.camera.snap_front(next);
					this.rerender_viewport();
					cx.notify();
				}))
				.child(action_button(cx, "Flip 180°", false, |this, _, cx| {
					let next = (this.state.meta.facing_yaw + 180.0) % 360.0;
					this.dispatch(CoreRequest::SetFacingYaw { yaw_deg: next });
					this.camera.snap_front(next);
					this.rerender_viewport();
					cx.notify();
				}))
				.child(action_button(cx, "Close", false, |_, window, _| {
					window.remove_window();
				}))
				.child(action_button(
					cx,
					"Next: Body Joints",
					true,
					|this, _, cx| {
						this.dispatch(CoreRequest::SetStage {
							stage: RigStage::Body,
						});
						cx.notify();
					},
				)),
			RigStage::Body => {
				let wants_hands =
					self.state.config.include_fingers || self.state.config.include_toes;
				let next_label = if wants_hands {
					"Next: Fingers & Toes"
				} else {
					"Build Rig in Blender"
				};
				div()
					.flex()
					.items_center()
					.gap_2()
					.child(action_button(cx, "Recenter All", false, |this, _, cx| {
						this.dispatch(CoreRequest::RecenterAll);
						cx.notify();
					}))
					.child(action_button(cx, "Save Pattern", false, |this, _, cx| {
						let name = this.state.mesh_name.clone();
						this.dispatch(CoreRequest::SavePattern { name });
						cx.notify();
					}))
					.child(action_button(cx, "Back", false, |this, _, cx| {
						this.dispatch(CoreRequest::SetStage {
							stage: RigStage::Front,
						});
						cx.notify();
					}))
					.child(action_button(cx, next_label, true, move |this, _, cx| {
						if wants_hands {
							this.dispatch(CoreRequest::SetStage {
								stage: RigStage::Hands,
							});
						} else {
							this.dispatch(CoreRequest::BuildRig {
								push_to_blender: true,
							});
						}
						cx.notify();
					}))
			}
			RigStage::Hands => div()
				.flex()
				.items_center()
				.gap_2()
				.child(action_button(cx, "Back", false, |this, _, cx| {
					this.dispatch(CoreRequest::SetStage {
						stage: RigStage::Body,
					});
					cx.notify();
				}))
				.child(action_button(
					cx,
					"Build Rig in Blender",
					true,
					|this, _, cx| {
						this.dispatch(CoreRequest::BuildRig {
							push_to_blender: true,
						});
						cx.notify();
					},
				)),
			RigStage::PostEdit => div()
				.flex()
				.items_center()
				.gap_2()
				.child(action_button(cx, "Edit Bones", false, |this, _, cx| {
					this.dispatch(CoreRequest::QueueBlenderCommand {
						command: BlenderCommand::SetArmatureMode {
							mode: "EDIT".to_string(),
						},
					});
					cx.notify();
				}))
				.child(action_button(cx, "Test Pose", false, |this, _, cx| {
					this.dispatch(CoreRequest::QueueBlenderCommand {
						command: BlenderCommand::SetArmatureMode {
							mode: "POSE".to_string(),
						},
					});
					cx.notify();
				}))
				.child(action_button(cx, "Reset Pose", false, |this, _, cx| {
					this.dispatch(CoreRequest::ResetPose);
					cx.notify();
				}))
				.child(action_button(
					cx,
					"Re-Bind Weights",
					false,
					|this, _, cx| {
						this.dispatch(CoreRequest::QueueBlenderCommand {
							command: BlenderCommand::RebindWeights,
						});
						cx.notify();
					},
				))
				.child(action_button(cx, "Redo Pointers", false, |this, _, cx| {
					this.dispatch(CoreRequest::SetStage {
						stage: RigStage::Body,
					});
					cx.notify();
				}))
				.child(action_button(cx, "Finish", true, |_, window, _| {
					window.remove_window();
				})),
		};

		div()
			.flex()
			.items_center()
			.justify_between()
			.w_full()
			.h(px(54.0))
			.px_3()
			.bg(rgb(0x1e2127))
			.border_t_1()
			.border_color(rgb(0x2f343d))
			.child(
				div()
					.flex()
					.flex_col()
					.child(div().text_xs().text_color(rgb(0xe2e6ec)).child(format!(
						"{} / 4 · {}",
						self.state.stage.number(),
						self.state.stage.title()
					)))
					.child(
						div()
							.text_xs()
							.text_color(rgb(0x828c99))
							.child(self.status_line.clone()),
					),
			)
			.child(actions)
	}
}

impl Render for AutoRigApp {
	fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
		// Track approximate viewport bounds so mouse picking stays aligned across window resizes.
		let win_size = window.viewport_size();
		let win_w = f32::from(win_size.width);
		let win_h = f32::from(win_size.height);
		let inspector_w = if self.inspector_open { 280.0 } else { 0.0 };
		self.viewport_origin = (8.0, 86.0);
		self.viewport_size = (
			(win_w - inspector_w - 16.0).max(200.0),
			(win_h - 160.0).max(200.0),
		);

		// Dedicated AutoRig UI for Stage/PostEdit; standalone shell for future workspaces.
		if !matches!(self.mode, UiMode::Stage | UiMode::PostEdit) {
			return div()
				.flex()
				.flex_col()
				.size_full()
				.items_center()
				.justify_center()
				.gap_3()
				.bg(rgb(0x171a1f))
				.child(
					div()
						.text_lg()
						.text_color(rgb(0xe6e9ef))
						.child(format!("{} (Separate Workspace)", self.mode.label())),
				)
				.child(
					div()
						.text_xs()
						.text_color(rgb(0x8892a0))
						.child("This workspace launches separately from AutoRig once implemented."),
				)
				.child(action_button(
					cx,
					"Open AutoRig Instead",
					true,
					|this, _, cx| {
						this.mode = UiMode::Stage;
						cx.notify();
					},
				));
		}

		div()
			.flex()
			.flex_col()
			.size_full()
			.bg(rgb(0x161920))
			.child(self.render_top_bar(cx))
			.child(
				div()
					.flex()
					.flex_1()
					.gap_2()
					.p_2()
					.child(self.render_viewport(cx))
					.children(self.inspector_open.then(|| self.render_inspector(cx))),
			)
			.child(self.render_bottom_bar(cx))
	}
}

fn action_button(
	cx: &Context<AutoRigApp>,
	label: &'static str,
	active: bool,
	action: impl Fn(&mut AutoRigApp, &mut Window, &mut Context<AutoRigApp>) + 'static,
) -> impl IntoElement {
	div()
		.id(label)
		.flex()
		.items_center()
		.justify_center()
		.px_2()
		.py_1()
		.rounded_sm()
		.border_1()
		.border_color(rgb(if active { 0xc59a4a } else { 0x3b424d }))
		.bg(rgb(if active { 0x4a3b24 } else { 0x282d35 }))
		.text_color(rgb(if active { 0xf4d69b } else { 0xd4d8df }))
		.text_xs()
		.cursor_pointer()
		.child(label)
		.on_click(cx.listener(move |this, _, window, cx| {
			action(this, window, cx);
		}))
}

fn toggle_row(
	cx: &Context<AutoRigApp>,
	label: &'static str,
	enabled: bool,
	action: impl Fn(&mut AutoRigApp, &mut Context<AutoRigApp>) + 'static,
) -> impl IntoElement {
	div()
		.id(format!("toggle-{label}"))
		.flex()
		.items_center()
		.justify_between()
		.px_2()
		.py_1()
		.rounded_sm()
		.bg(rgb(0x252931))
		.cursor_pointer()
		.child(div().text_xs().text_color(rgb(0xc6ccd5)).child(label))
		.child(
			div()
				.px_2()
				.py_0p5()
				.rounded_sm()
				.bg(rgb(if enabled { 0x325a46 } else { 0x343942 }))
				.text_xs()
				.text_color(rgb(if enabled { 0x91e2b4 } else { 0x8e96a0 }))
				.child(if enabled { "ON" } else { "OFF" }),
		)
		.on_click(cx.listener(move |this, _, _, cx| {
			action(this, cx);
		}))
}

fn counter_row(
	cx: &Context<AutoRigApp>,
	label: &'static str,
	value: u8,
	maximum: u8,
	action: impl Fn(&mut AutoRigApp, i8, &mut Context<AutoRigApp>) + 'static,
) -> impl IntoElement {
	let value_text = format!("{value} / {maximum}");
	let action = Rc::new(action);
	let dec = Rc::clone(&action);
	let inc = action;
	div()
		.flex()
		.items_center()
		.justify_between()
		.px_2()
		.py_1()
		.rounded_sm()
		.bg(rgb(0x252931))
		.child(div().text_xs().text_color(rgb(0xc6ccd5)).child(label))
		.child(
			div()
				.flex()
				.items_center()
				.gap_2()
				.child(
					div()
						.id(format!("dec-{label}"))
						.px_1()
						.text_xs()
						.cursor_pointer()
						.child("−")
						.on_click(cx.listener(move |this, _, _, cx| {
							dec(this, -1, cx);
						})),
				)
				.child(div().text_xs().text_color(rgb(0xd5d9df)).child(value_text))
				.child(
					div()
						.id(format!("inc-{label}"))
						.px_1()
						.text_xs()
						.cursor_pointer()
						.child("+")
						.on_click(cx.listener(move |this, _, _, cx| {
							inc(this, 1, cx);
						})),
				),
		)
}

/// Launch the dedicated GPUI AutoRig Studio window.
pub fn run(mode: UiMode) {
	application().run(move |cx: &mut App| {
		let bounds = Bounds::centered(None, size(px(1280.0), px(820.0)), cx);
		cx.open_window(
			WindowOptions {
				window_bounds: Some(WindowBounds::Windowed(bounds)),
				..Default::default()
			},
			move |_, cx| cx.new(move |_| AutoRigApp::new(mode)),
		)
		.detach_and_log_err(cx);
		cx.activate(true);
	});
}
