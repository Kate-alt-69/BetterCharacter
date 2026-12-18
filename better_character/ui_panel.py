# BetterCharacter — Blender setup panel and GPUI native-stage launcher.

import bpy

from . import native_launcher
from . import void_window


def _is_mesh(self, obj):
    return obj is not None and obj.type == 'MESH'


class BetterCharacterSettings(bpy.types.PropertyGroup):
    """Scene-level settings for the BetterCharacter Auto-Rigger & Stage Window."""

    target_mesh: bpy.props.PointerProperty(
        name="Mesh",
        description="Primary character mesh (leave empty to use all currently selected meshes)",
        type=bpy.types.Object,
        poll=_is_mesh,
    )

    archetype: bpy.props.EnumProperty(
        name="Pattern",
        description="Dynamic topology pattern used to seed 3D joint pointers",
        items=[
            ("AUTO", "Auto Detect", "Automatically classify topology (Humanoid, Multi-Arm, Radial/Tentacle)"),
            ("HUMANOID", "Humanoid", "Standard bipedal humanoid character"),
            ("MULTI_ARM", "Multi-Arm", "Humanoid with extra arm pairs"),
            ("RADIAL", "Radial / Tentacle", "Creature with radial tentacle or tail chains"),
        ],
        default="AUTO",
    )

    native_distribution: bpy.props.EnumProperty(
        name="Desktop Bundle",
        description="Compact downloads required runtime files on demand; Complete includes bundled runtime files",
        items=[
            ("COMPACT", "Compact", "Smaller download; required runtime files are fetched from the matching Complete release"),
            ("COMPLETE", "Complete", "Download the native executable and all bundled runtime files together"),
        ],
        default="COMPACT",
    )

    include_fingers: bpy.props.BoolProperty(
        name="Fingers",
        description="Generate 5-finger joint & tip pointers on each hand",
        default=False,
    )

    include_toes: bpy.props.BoolProperty(
        name="Toes",
        description="Generate toe joint & tip pointers on each foot",
        default=False,
    )

    extra_arm_pairs: bpy.props.IntProperty(
        name="Extra Arm Pairs",
        description="Add additional symmetric arm pairs (e.g., 1 = 4-armed character)",
        default=0,
        min=0,
        max=4,
    )

    tentacle_count: bpy.props.IntProperty(
        name="Tentacles / Tails",
        description="Number of extra tentacle or tail chains (1 = tail, 8 = octopus)",
        default=0,
        min=0,
        max=12,
    )

    tentacle_segments: bpy.props.IntProperty(
        name="Chain Segments",
        description="Number of bones per tentacle or tail chain",
        default=5,
        min=2,
        max=16,
    )

    add_twist_bones: bpy.props.BoolProperty(
        name="Twist Bones",
        description="Include smooth helper Twist bones on arms and legs",
        default=True,
    )

    add_eye_aim: bpy.props.BoolProperty(
        name="Eye Aim Rig",
        description="Add Camera-Rig-style Look-At Master + L/R Eye Aim controllers",
        default=True,
    )

    add_basic_face: bpy.props.BoolProperty(
        name="Basic Face (Jaw)",
        description="Add a Jaw deform bone for quick lip-sync",
        default=False,
    )

    auto_bind_weights: bpy.props.BoolProperty(
        name="Auto-Bind Weights",
        description="Bind character mesh(es) using Blender's Automatic Heat Diffusion Weights",
        default=True,
    )


class BETTERCHAR_OT_launch_native_stage(bpy.types.Operator):
    """Open the GPUI-powered Character Stage in BetterCharacter's native companion."""

    bl_idname = "better_character.launch_native_stage"
    bl_label = "Open Native Character Stage"
    bl_options = {'REGISTER'}

    def execute(self, context):
        distribution = context.scene.better_character.native_distribution.lower()
        try:
            native_launcher.launch_native_ui("stage", distribution)
        except native_launcher.NativeLaunchError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

        self.report({'INFO'}, f"Started BetterCharacter ({distribution.title()})")
        return {'FINISHED'}


class BETTERCHAR_PT_autorig(bpy.types.Panel):
    """Blender setup panel for BetterCharacter's native GPUI Character Stage."""

    bl_label = "BetterCharacter"
    bl_idname = "BETTERCHAR_PT_autorig"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BetterCharacter"

    def draw(self, context):
        layout = self.layout
        props = context.scene.better_character

        col = layout.column(align=True)
        col.use_property_split = True
        col.use_property_decorate = False
        col.prop(props, "target_mesh", text="Character Mesh")
        col.prop(props, "archetype", text="Pattern")

        box_limbs = layout.box()
        box_limbs.label(text="Limbs & Appendages", icon='ARMATURE_DATA')
        row_ft = box_limbs.row(align=True)
        row_ft.prop(props, "include_fingers", toggle=True)
        row_ft.prop(props, "include_toes", toggle=True)

        col_ex = box_limbs.column(align=True)
        col_ex.use_property_split = True
        col_ex.use_property_decorate = False
        col_ex.prop(props, "extra_arm_pairs", text="Extra Arm Pairs")
        col_ex.prop(props, "tentacle_count", text="Tentacles / Tails")
        if props.tentacle_count > 0:
            col_ex.prop(props, "tentacle_segments", text="Segments")

        box_ctrl = layout.box()
        box_ctrl.label(text="Controllers & Binding", icon='CONSTRAINT_BONE')
        col_c = box_ctrl.column(align=True)
        col_c.prop(props, "add_twist_bones")
        col_c.prop(props, "add_eye_aim")
        col_c.prop(props, "add_basic_face")
        col_c.prop(props, "auto_bind_weights")

        box_native = layout.box()
        box_native.label(text="Native UI", icon='WINDOW')
        box_native.prop(props, "native_distribution", text="Bundle")
        row_go = box_native.row()
        row_go.scale_y = 1.4
        row_go.operator(
            BETTERCHAR_OT_launch_native_stage.bl_idname,
            text="Open Character Stage",
            icon='WINDOW',
        )

        box_native.operator(
            void_window.BETTERCHAR_OT_character_stage.bl_idname,
            text="Open Blender Stage (Fallback)",
            icon='VIEW3D',
        )


CLASSES = (
    BetterCharacterSettings,
    void_window.BETTERCHAR_OT_stage_action,
    void_window.BETTERCHAR_OT_character_stage,
    BETTERCHAR_OT_launch_native_stage,
    BETTERCHAR_PT_autorig,
)
