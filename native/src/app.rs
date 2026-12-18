use gpui::{
    App, Bounds, Context, IntoElement, Render, SharedString, TaskExt, Window, WindowBounds,
    WindowOptions, div, prelude::*, px, rgb, size,
};
use gpui_platform::application;
use std::rc::Rc;

use crate::ui_mode::UiMode;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Stage {
    Front,
    Body,
    Hands,
    PostEdit,
}

impl Stage {
    const fn number(self) -> u8 {
        match self {
            Self::Front => 1,
            Self::Body => 2,
            Self::Hands => 3,
            Self::PostEdit => 4,
        }
    }

    const fn title(self) -> &'static str {
        match self {
            Self::Front => "Front orientation",
            Self::Body => "Body joints",
            Self::Hands => "Fingers & toes",
            Self::PostEdit => "Post-edit rig",
        }
    }

    const fn description(self) -> &'static str {
        match self {
            Self::Front => {
                "Confirm which side of the character is the front before placing joints."
            }
            Self::Body => {
                "Place the body pointers inside the mesh volume. Mirror X keeps paired joints aligned."
            }
            Self::Hands => {
                "Fine-tune finger and toe chains from the confirmed wrist and ankle positions."
            }
            Self::PostEdit => {
                "Review the generated rig, test its pose and adjust the generated bones."
            }
        }
    }
}

struct BetterCharacterApp {
    mode: UiMode,
    stage: Stage,
    facing_yaw: i32,
    mirror_x: bool,
    xray: bool,
    include_fingers: bool,
    include_toes: bool,
    extra_arm_pairs: u8,
    tentacle_count: u8,
    tentacle_segments: u8,
    pattern_index: u8,
    add_twist_bones: bool,
    add_eye_aim: bool,
    add_basic_face: bool,
    auto_bind_weights: bool,
    notice: SharedString,
}

impl BetterCharacterApp {
    fn new(mode: UiMode) -> Self {
        let stage = if mode == UiMode::PostEdit {
            Stage::PostEdit
        } else {
            Stage::Front
        };

        Self {
            mode,
            stage,
            facing_yaw: 0,
            mirror_x: true,
            xray: true,
            include_fingers: false,
            include_toes: false,
            extra_arm_pairs: 0,
            tentacle_count: 0,
            tentacle_segments: 5,
            pattern_index: 0,
            add_twist_bones: true,
            add_eye_aim: true,
            add_basic_face: false,
            auto_bind_weights: true,
            notice: "Waiting for the Blender extension to connect.".into(),
        }
    }

    fn set_mode(&mut self, mode: UiMode) {
        self.mode = mode;
        if mode == UiMode::PostEdit {
            self.stage = Stage::PostEdit;
        } else if self.stage == Stage::PostEdit {
            self.stage = Stage::Front;
        }
    }

    fn render_top_bar(&self) -> impl IntoElement {
        div()
            .flex()
            .items_center()
            .justify_between()
            .h(px(52.0))
            .px(px(18.0))
            .bg(rgb(0x202328))
            .border_1()
            .border_color(rgb(0x30343b))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap_2()
                    .child(
                        div()
                            .size(px(26.0))
                            .rounded_sm()
                            .bg(rgb(0xd7a84b))
                            .items_center()
                            .justify_center()
                            .child(div().text_color(rgb(0x17191d)).text_sm().child("B")),
                    )
                    .child(
                        div()
                            .text_color(rgb(0xf0f1f3))
                            .text_sm()
                            .child("BetterCharacter"),
                    )
                    .child(div().text_color(rgb(0x858b96)).text_xs().child("/"))
                    .child(
                        div()
                            .text_color(rgb(0xb8bdc6))
                            .text_xs()
                            .child(self.mode.label()),
                    ),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap_2()
                    .child(div().size(px(7.0)).rounded_full().bg(rgb(0xd6a449)))
                    .child(
                        div()
                            .text_color(rgb(0xd7d9de))
                            .text_xs()
                            .child("BLENDER NOT CONNECTED"),
                    )
                    .child(
                        div()
                            .ml(px(12.0))
                            .text_color(rgb(0x777f8b))
                            .text_xs()
                            .child("v0.1.0"),
                    ),
            )
    }

    fn render_mode_nav(&self, cx: &Context<Self>) -> impl IntoElement {
        let modes = [
            (UiMode::Stage, "01", "Character Stage"),
            (UiMode::Painting, "02", "Painting"),
            (UiMode::Garments, "03", "Garments"),
            (UiMode::States, "04", "Character States"),
        ];

        let mut nav = div().flex().flex_col().gap_2();

        nav = nav.child(
            div()
                .text_color(rgb(0x7f8793))
                .text_xs()
                .child("WORKSPACES"),
        );

        for (mode, number, label) in modes {
            let active = self.mode == mode;
            let foreground = if active { 0xf0f2f5 } else { 0xa0a6b0 };
            let background = if active { 0x343a43 } else { 0x25292f };
            nav = nav.child(
                div()
                    .id(mode.as_str())
                    .flex()
                    .items_center()
                    .gap_2()
                    .px_2()
                    .py_3()
                    .rounded_sm()
                    .bg(rgb(background))
                    .text_color(rgb(foreground))
                    .cursor_pointer()
                    .child(div().text_xs().text_color(rgb(0x858d99)).child(number))
                    .child(div().text_sm().child(label))
                    .on_click(cx.listener(move |this, _, _, cx| {
                        this.set_mode(mode);
                        cx.notify();
                    })),
            );
        }

        nav.child(
            div()
                .mt(px(12.0))
                .p_2()
                .rounded_sm()
                .bg(rgb(0x25292f))
                .child(div().text_xs().text_color(rgb(0x8d95a0)).child("SESSION"))
                .child(
                    div()
                        .mt(px(6.0))
                        .text_sm()
                        .text_color(rgb(0xd9dce1))
                        .child("Waiting for Blender"),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_xs()
                        .text_color(rgb(0x858d99))
                        .child("The viewport and controls are ready. Mesh operations activate after IPC connects."),
                ),
        )
    }

    fn render_stage_list(&self, cx: &Context<Self>) -> impl IntoElement {
        let entries = [
            (Stage::Front, "01", "Front"),
            (Stage::Body, "02", "Body joints"),
            (Stage::Hands, "03", "Fingers & toes"),
            (Stage::PostEdit, "04", "Post-edit"),
        ];

        let mut list = div().flex().flex_col().gap_2();
        for (stage, number, label) in entries {
            let active = self.stage == stage;
            let color = if active { 0xe3b45c } else { 0x68717d };
            let text_color = if active { 0xf1f2f4 } else { 0x9ca3ad };
            list = list.child(
                div()
                    .id(format!("stage-{number}"))
                    .flex()
                    .items_center()
                    .gap_2()
                    .p_2()
                    .rounded_sm()
                    .bg(rgb(if active { 0x343a43 } else { 0x25292f }))
                    .cursor_pointer()
                    .child(
                        div()
                            .size(px(24.0))
                            .rounded_full()
                            .border_1()
                            .border_color(rgb(color))
                            .items_center()
                            .justify_center()
                            .child(div().text_xs().text_color(rgb(color)).child(number)),
                    )
                    .child(div().text_sm().text_color(rgb(text_color)).child(label))
                    .on_click(cx.listener(move |this, _, _, cx| {
                        this.stage = stage;
                        this.mode = if stage == Stage::PostEdit {
                            UiMode::PostEdit
                        } else {
                            UiMode::Stage
                        };
                        cx.notify();
                    })),
            );
        }
        list
    }

    fn render_sidebar(&self, cx: &Context<Self>) -> impl IntoElement {
        div()
            .flex()
            .flex_col()
            .w(px(204.0))
            .h_full()
            .p_3()
            .gap_3()
            .bg(rgb(0x202328))
            .border_1()
            .border_color(rgb(0x30343b))
            .child(self.render_mode_nav(cx))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap_2()
                    .mt(px(4.0))
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(0x7f8793))
                            .child("CHARACTER STAGE"),
                    )
                    .child(self.render_stage_list(cx)),
            )
    }

    fn render_viewport(&self) -> impl IntoElement {
        let focus_text = match self.stage {
            Stage::Front => format!("FRONT VIEW · {}°", self.facing_yaw),
            Stage::Body => "BODY POINTER PLACEMENT".to_string(),
            Stage::Hands => "HAND / FOOT DETAIL".to_string(),
            Stage::PostEdit => "RIG PREVIEW".to_string(),
        };

        let marker_row = div()
            .flex()
            .items_center()
            .gap_2()
            .child(marker(0xf0c15d))
            .child(marker(0xe9edf2))
            .child(marker(0x45c8ef))
            .child(marker(0xf28c50))
            .child(marker(0xb887ee))
            .child(marker(0x56d99b));

        let mannequin = div()
            .flex()
            .flex_col()
            .items_center()
            .gap_1()
            .child(
                div()
                    .size(px(34.0))
                    .rounded_full()
                    .border_2()
                    .border_color(rgb(0xb9c0ca)),
            )
            .child(div().w(px(15.0)).h(px(58.0)).rounded_sm().bg(rgb(0x8b939e)))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap_1()
                    .child(
                        div()
                            .w(px(42.0))
                            .h(px(7.0))
                            .rounded_full()
                            .bg(rgb(0x8b939e)),
                    )
                    .child(
                        div()
                            .w(px(11.0))
                            .h(px(7.0))
                            .rounded_full()
                            .bg(rgb(0x8b939e)),
                    )
                    .child(
                        div()
                            .w(px(42.0))
                            .h(px(7.0))
                            .rounded_full()
                            .bg(rgb(0x8b939e)),
                    ),
            )
            .child(
                div()
                    .flex()
                    .gap_3()
                    .child(
                        div()
                            .w(px(8.0))
                            .h(px(72.0))
                            .rounded_full()
                            .bg(rgb(0x8b939e)),
                    )
                    .child(
                        div()
                            .w(px(8.0))
                            .h(px(72.0))
                            .rounded_full()
                            .bg(rgb(0x8b939e)),
                    ),
            );

        div()
            .flex()
            .flex_col()
            .flex_1()
            .h_full()
            .p_3()
            .gap_2()
            .bg(rgb(0x171a1f))
            .border_1()
            .border_color(rgb(0x30343b))
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_between()
                    .child(div().text_xs().text_color(rgb(0x929aa5)).child(focus_text))
                    .child(
                        div()
                            .px_2()
                            .py_1()
                            .rounded_sm()
                            .bg(rgb(0x292e35))
                            .text_xs()
                            .text_color(rgb(0xb5bbc4))
                            .child(if self.xray { "X-RAY ON" } else { "X-RAY OFF" }),
                    ),
            )
            .child(
                div()
                    .text_xs()
                    .text_color(rgb(0x858e9a))
                    .child(self.stage.description()),
            )
            .child(
                div()
                    .flex()
                    .flex_1()
                    .items_center()
                    .justify_center()
                    .rounded_md()
                    .bg(rgb(0x1d2229))
                    .border_1()
                    .border_color(rgb(0x343b45))
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .items_center()
                            .gap_3()
                            .child(mannequin)
                            .child(marker_row)
                            .child(
                                div()
                                    .text_xs()
                                    .text_color(rgb(0xd4d8de))
                                    .child("Character preview placeholder"),
                            )
                            .child(
                                div()
                                    .text_xs()
                                    .text_color(rgb(0x7f8996))
                                    .child("Live mesh preview appears when Blender connects."),
                            ),
                    ),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_between()
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(0x858e9a))
                            .child("Viewport input activates after Blender connects."),
                    )
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(0x858e9a))
                            .child("Pointer editing is waiting for IPC."),
                    ),
            )
    }

    fn render_inspector(&self, cx: &Context<Self>) -> impl IntoElement {
        div()
            .flex()
            .flex_col()
            .w(px(270.0))
            .h_full()
            .p_3()
            .gap_3()
            .bg(rgb(0x202328))
            .border_1()
            .border_color(rgb(0x30343b))
            .child(
                div()
                    .text_color(rgb(0xe5e8ed))
                    .text_sm()
                    .child("Character Setup"),
            )
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap_1()
                    .p_2()
                    .rounded_sm()
                    .bg(rgb(0x25292f))
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(0x828b97))
                            .child("CHARACTER MESH"),
                    )
                    .child(
                        div()
                            .text_sm()
                            .text_color(rgb(0xd5d9df))
                            .child("Waiting for Blender selection"),
                    ),
            )
            .child(div().text_xs().text_color(rgb(0x828b97)).child("PATTERN"))
            .child(action_button(
                cx,
                match self.pattern_index {
                    0 => "Auto Detect  ▾",
                    1 => "Humanoid  ▾",
                    2 => "Multi-Arm  ▾",
                    _ => "Radial / Tentacle  ▾",
                },
                false,
                |this, cx| {
                    this.pattern_index = (this.pattern_index + 1) % 4;
                    this.notice =
                        "Pattern choice will be sent to Blender when the bridge connects.".into();
                    cx.notify();
                },
            ))
            .child(
                div()
                    .text_xs()
                    .text_color(rgb(0x828b97))
                    .child("LIMBS & APPENDAGES"),
            )
            .child(toggle_row(
                cx,
                "Fingers",
                self.include_fingers,
                |this, cx| {
                    this.include_fingers = !this.include_fingers;
                    cx.notify();
                },
            ))
            .child(toggle_row(cx, "Toes", self.include_toes, |this, cx| {
                this.include_toes = !this.include_toes;
                cx.notify();
            }))
            .child(counter_row(
                cx,
                "Extra arm pairs",
                self.extra_arm_pairs,
                4,
                |this, delta, cx| {
                    this.extra_arm_pairs = if delta > 0 {
                        this.extra_arm_pairs.saturating_add(1).min(4)
                    } else {
                        this.extra_arm_pairs.saturating_sub(1)
                    };
                    cx.notify();
                },
            ))
            .child(counter_row(
                cx,
                "Tentacles / tails",
                self.tentacle_count,
                12,
                |this, delta, cx| {
                    this.tentacle_count = if delta > 0 {
                        this.tentacle_count.saturating_add(1).min(12)
                    } else {
                        this.tentacle_count.saturating_sub(1)
                    };
                    cx.notify();
                },
            ))
            .children((self.tentacle_count > 0).then(|| {
                counter_row(
                    cx,
                    "Chain segments",
                    self.tentacle_segments,
                    16,
                    |this, delta, cx| {
                        this.tentacle_segments = if delta > 0 {
                            this.tentacle_segments.saturating_add(1).min(16)
                        } else {
                            this.tentacle_segments.saturating_sub(1).max(2)
                        };
                        cx.notify();
                    },
                )
            }))
            .child(
                div()
                    .text_xs()
                    .text_color(rgb(0x828b97))
                    .child("CONTROLLERS & BINDING"),
            )
            .child(toggle_row(
                cx,
                "Twist bones",
                self.add_twist_bones,
                |this, cx| {
                    this.add_twist_bones = !this.add_twist_bones;
                    cx.notify();
                },
            ))
            .child(toggle_row(
                cx,
                "Eye aim rig",
                self.add_eye_aim,
                |this, cx| {
                    this.add_eye_aim = !this.add_eye_aim;
                    cx.notify();
                },
            ))
            .child(toggle_row(
                cx,
                "Basic face (jaw)",
                self.add_basic_face,
                |this, cx| {
                    this.add_basic_face = !this.add_basic_face;
                    cx.notify();
                },
            ))
            .child(toggle_row(
                cx,
                "Automatic weights",
                self.auto_bind_weights,
                |this, cx| {
                    this.auto_bind_weights = !this.auto_bind_weights;
                    cx.notify();
                },
            ))
            .child(
                div()
                    .mt(px(6.0))
                    .text_xs()
                    .text_color(rgb(0x7d8793))
                    .child("Changes are local until the Blender bridge is connected."),
            )
    }

    fn render_bottom_bar(&self, cx: &Context<Self>) -> impl IntoElement {
        let actions = match self.stage {
            Stage::Front => div()
                .flex()
                .items_center()
                .gap_2()
                .child(action_button(cx, "Rotate 90°", false, |this, cx| {
                    this.facing_yaw = (this.facing_yaw + 90) % 360;
                    this.notice = format!("Facing direction: {}°", this.facing_yaw).into();
                    cx.notify();
                }))
                .child(action_button(cx, "Flip 180°", false, |this, cx| {
                    this.facing_yaw = (this.facing_yaw + 180) % 360;
                    this.notice = format!("Facing direction: {}°", this.facing_yaw).into();
                    cx.notify();
                }))
                .child(action_button(cx, "Cancel  (Esc)", false, |this, cx| {
                    this.notice = "Stage cancelled. No Blender data was changed.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Yes, Next: Body", true, |this, cx| {
                    this.stage = Stage::Body;
                    this.mode = UiMode::Stage;
                    this.notice =
                        "Body pointer placement selected. Waiting for Blender mesh data.".into();
                    cx.notify();
                })),
            Stage::Body => {
                let next_label = if self.include_fingers || self.include_toes {
                    "Next: Fingers / Toes"
                } else {
                    "Build & Post-Edit"
                };
                div()
                    .flex()
                    .items_center()
                    .gap_2()
                    .child(action_button(cx, "Mirror X", self.mirror_x, |this, cx| {
                        this.mirror_x = !this.mirror_x;
                        cx.notify();
                    }))
                    .child(action_button(cx, "X-Ray", self.xray, |this, cx| {
                        this.xray = !this.xray;
                        cx.notify();
                    }))
                    .child(action_button(cx, "Recenter", false, |this, cx| {
                        this.notice = "Recenter queued for the Blender bridge.".into();
                        cx.notify();
                    }))
                    .child(action_button(cx, "Save Pattern", false, |this, cx| {
                        this.notice =
                            "Pattern Memory will be stored by the Blender extension.".into();
                        cx.notify();
                    }))
                    .child(action_button(cx, "Back", false, |this, cx| {
                        this.stage = Stage::Front;
                        cx.notify();
                    }))
                    .child(action_button(cx, next_label, true, |this, cx| {
                        this.stage = if this.include_fingers || this.include_toes {
                            Stage::Hands
                        } else {
                            Stage::PostEdit
                        };
                        this.mode = if this.stage == Stage::PostEdit {
                            UiMode::PostEdit
                        } else {
                            UiMode::Stage
                        };
                        this.notice =
                            "Stage advanced. Rig generation waits for Blender IPC.".into();
                        cx.notify();
                    }))
            }
            Stage::Hands => div()
                .flex()
                .items_center()
                .gap_2()
                .child(action_button(cx, "Mirror X", self.mirror_x, |this, cx| {
                    this.mirror_x = !this.mirror_x;
                    cx.notify();
                }))
                .child(action_button(cx, "X-Ray", self.xray, |this, cx| {
                    this.xray = !this.xray;
                    cx.notify();
                }))
                .child(action_button(cx, "Focus Hand", false, |this, cx| {
                    this.notice = "Hand focus queued for the Blender viewport.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Focus Foot", false, |this, cx| {
                    this.notice = "Foot focus queued for the Blender viewport.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Full Body", false, |this, cx| {
                    this.notice = "Full-body framing queued for the Blender viewport.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Back", false, |this, cx| {
                    this.stage = Stage::Body;
                    this.mode = UiMode::Stage;
                    cx.notify();
                }))
                .child(action_button(
                    cx,
                    "Build & Post-Edit  (Enter)",
                    true,
                    |this, cx| {
                        this.stage = Stage::PostEdit;
                        this.mode = UiMode::PostEdit;
                        this.notice = "Rig generation waits for Blender IPC.".into();
                        cx.notify();
                    },
                )),
            Stage::PostEdit => div()
                .flex()
                .items_center()
                .gap_2()
                .child(action_button(cx, "Edit Bones", false, |this, cx| {
                    this.notice = "Edit Bones command queued for Blender.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Test Pose", false, |this, cx| {
                    this.notice = "Pose Mode command queued for Blender.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Reset Pose", false, |this, cx| {
                    this.notice = "Reset Pose command queued for Blender.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Re-Bind Weights", false, |this, cx| {
                    this.notice = "Weight rebind command queued for Blender.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Redo Pointers", false, |this, cx| {
                    this.stage = Stage::Body;
                    this.mode = UiMode::Stage;
                    this.notice = "Returned to body pointer placement.".into();
                    cx.notify();
                }))
                .child(action_button(cx, "Finish", true, |this, cx| {
                    this.notice = "Character Stage finished. Waiting for Blender bridge.".into();
                    cx.notify();
                })),
        };

        div()
            .flex()
            .items_center()
            .justify_between()
            .w_full()
            .h(px(68.0))
            .px(px(16.0))
            .bg(rgb(0x202328))
            .border_1()
            .border_color(rgb(0x30343b))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap_1()
                    .child(div().text_sm().text_color(rgb(0xe1e4e9)).child(format!(
                        "{} / 4 · {}",
                        self.stage.number(),
                        self.stage.title()
                    )))
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(0x7e8793))
                            .child(self.notice.clone()),
                    ),
            )
            .child(actions)
    }

    fn render_placeholder_workspace(&self, cx: &Context<Self>) -> impl IntoElement {
        let description = match self.mode {
            UiMode::Painting => "Texture and weight painting tools will live here.",
            UiMode::Garments => "Garment extraction, accessories and bone sockets will live here.",
            UiMode::States => {
                "Create reusable outfits, expressions and character configurations here."
            }
            UiMode::PostEdit => {
                "Rig post-edit tools are available from the Character Stage workflow."
            }
            UiMode::Stage => "",
        };

        div()
            .flex()
            .flex_col()
            .flex_1()
            .h_full()
            .items_center()
            .justify_center()
            .gap_3()
            .bg(rgb(0x171a1f))
            .child(
                div()
                    .text_lg()
                    .text_color(rgb(0xe4e7eb))
                    .child(self.mode.label()),
            )
            .child(div().text_sm().text_color(rgb(0x8d96a2)).child(description))
            .child(action_button(
                cx,
                "Return to Character Stage",
                false,
                |this, cx| {
                    this.set_mode(UiMode::Stage);
                    cx.notify();
                },
            ))
    }
}

impl Render for BetterCharacterApp {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let in_stage_workspace = matches!(self.mode, UiMode::Stage | UiMode::PostEdit);
        let workspace = if in_stage_workspace {
            div()
                .flex()
                .flex_1()
                .gap_2()
                .child(self.render_viewport())
                .child(self.render_inspector(cx))
        } else {
            div()
                .flex()
                .flex_1()
                .gap_2()
                .child(self.render_placeholder_workspace(cx))
        };

        let footer =
            if in_stage_workspace {
                div().w_full().child(self.render_bottom_bar(cx))
            } else {
                div().w_full().child(
                    div()
                        .h(px(40.0))
                        .w_full()
                        .px(px(16.0))
                        .bg(rgb(0x202328))
                        .items_center()
                        .justify_center()
                        .child(div().text_xs().text_color(rgb(0x858e9a)).child(
                            "Workspace shell ready — Blender operations are not wired yet.",
                        )),
                )
            };

        div()
            .flex()
            .flex_col()
            .size_full()
            .bg(rgb(0x171a1f))
            .child(self.render_top_bar())
            .child(
                div()
                    .flex()
                    .flex_1()
                    .gap_2()
                    .p_2()
                    .child(self.render_sidebar(cx))
                    .child(workspace),
            )
            .child(footer)
    }
}

fn action_button(
    cx: &Context<BetterCharacterApp>,
    label: &'static str,
    active: bool,
    action: impl Fn(&mut BetterCharacterApp, &mut Context<BetterCharacterApp>) + 'static,
) -> impl IntoElement {
    div()
        .id(label)
        .flex()
        .items_center()
        .justify_center()
        .px_3()
        .py_2()
        .rounded_sm()
        .border_1()
        .border_color(rgb(if active { 0xc59a4a } else { 0x414852 }))
        .bg(rgb(if active { 0x4a3b24 } else { 0x2b3037 }))
        .text_color(rgb(if active { 0xf4d69b } else { 0xd4d8df }))
        .text_xs()
        .cursor_pointer()
        .child(label)
        .on_click(cx.listener(move |this, _, _, cx| {
            action(this, cx);
            cx.notify();
        }))
}

fn toggle_row(
    cx: &Context<BetterCharacterApp>,
    label: &'static str,
    enabled: bool,
    action: impl Fn(&mut BetterCharacterApp, &mut Context<BetterCharacterApp>) + 'static,
) -> impl IntoElement {
    div()
        .id(format!("toggle-{label}"))
        .flex()
        .items_center()
        .justify_between()
        .px_2()
        .py_2()
        .rounded_sm()
        .bg(rgb(0x25292f))
        .cursor_pointer()
        .child(div().text_sm().text_color(rgb(0xc5cad2)).child(label))
        .child(
            div()
                .px_2()
                .py_1()
                .rounded_sm()
                .bg(rgb(if enabled { 0x385e4b } else { 0x34383e }))
                .text_xs()
                .text_color(rgb(if enabled { 0x91e2b4 } else { 0x8e96a0 }))
                .child(if enabled { "ON" } else { "OFF" }),
        )
        .on_click(cx.listener(move |this, _, _, cx| {
            action(this, cx);
            cx.notify();
        }))
}

fn counter_row(
    cx: &Context<BetterCharacterApp>,
    label: &'static str,
    value: u8,
    maximum: u8,
    action: impl Fn(&mut BetterCharacterApp, i8, &mut Context<BetterCharacterApp>) + 'static,
) -> impl IntoElement {
    let value_text = format!("{value} / {maximum}");
    let action = Rc::new(action);
    let decrement_action = Rc::clone(&action);
    let increment_action = action;
    div()
        .flex()
        .items_center()
        .justify_between()
        .px_2()
        .py_2()
        .rounded_sm()
        .bg(rgb(0x25292f))
        .child(div().text_sm().text_color(rgb(0xc5cad2)).child(label))
        .child(
            div()
                .flex()
                .items_center()
                .gap_2()
                .child(
                    div()
                        .id(format!("decrement-{label}"))
                        .px_2()
                        .text_sm()
                        .cursor_pointer()
                        .child("−")
                        .on_click(cx.listener(move |this, _, _, cx| {
                            decrement_action(this, -1, cx);
                            cx.notify();
                        })),
                )
                .child(div().text_xs().text_color(rgb(0xd5d9df)).child(value_text))
                .child(
                    div()
                        .id(format!("increment-{label}"))
                        .px_2()
                        .text_sm()
                        .cursor_pointer()
                        .child("+")
                        .on_click(cx.listener(move |this, _, _, cx| {
                            increment_action(this, 1, cx);
                            cx.notify();
                        })),
                ),
        )
}

fn marker(color: u32) -> impl IntoElement {
    div().size(px(9.0)).rounded_full().bg(rgb(color))
}

pub fn run(mode: UiMode) {
    application().run(move |cx: &mut App| {
        let bounds = Bounds::centered(None, size(px(1440.0), px(900.0)), cx);
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                ..Default::default()
            },
            move |_, cx| cx.new(move |_| BetterCharacterApp::new(mode)),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
