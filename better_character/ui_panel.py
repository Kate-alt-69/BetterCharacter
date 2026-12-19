# BetterCharacter — Blender setup panel and Studio / floating-window launchers.

import bpy

from . import native_launcher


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

	native_ui: bpy.props.EnumProperty(
		name="Workspace",
		description="Choose which interface to open in BetterCharacter Studio",
		items=[
			("stage", "Character Stage", "Front, body, hands/feet and post-edit workflow"),
			("painting", "Painting", "Texture and weight painting workspace"),
			("garments", "Garments", "Garment and accessory workspace"),
			("states", "Character States", "Outfit and state management workspace"),
			("post-edit", "Post-Edit", "Rig editing and pose testing workspace"),
		],
		default="stage",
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
	"""Open the GPUI-powered BetterCharacter Studio companion."""

	bl_idname = "better_character.launch_native_stage"
	bl_label = "Open BetterCharacter Studio"
	bl_options = {'REGISTER'}

	def execute(self, context):
		try:
			native_launcher.launch_native_ui(context.scene.better_character.native_ui)
		except native_launcher.NativeLaunchError as exc:
			self.report({'ERROR'}, str(exc))
			return {'CANCELLED'}

		self.report(
			{'INFO'},
			f"Started BetterCharacter Studio ({native_launcher.current_edition()} edition)",
		)
		return {'FINISHED'}


class BETTERCHAR_OT_launch_blender_stage(bpy.types.Operator):
	"""Open the floating Blender-native Stage window, downloading it in Compact when needed."""

	bl_idname = "better_character.launch_blender_stage"
	bl_label = "Open Blender Stage Window"
	bl_options = {'REGISTER'}

	def execute(self, context):
		try:
			native_launcher.register_stage_window()
			bpy.ops.better_character.character_stage('INVOKE_DEFAULT')
		except Exception as exc:
			self.report({'ERROR'}, f"Could not open the Blender Stage window: {exc}")
			return {'CANCELLED'}
		return {'FINISHED'}


class BETTERCHAR_PT_autorig(bpy.types.Panel):
	"""Blender setup panel for BetterCharacter's Auto-Rigger and Studio companion."""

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
		box_native.label(text="Studio", icon='WINDOW')
		box_native.label(text=f"Installed edition: {native_launcher.current_edition()}")
		box_native.prop(props, "native_ui", text="Workspace")
		row_go = box_native.row()
		row_go.scale_y = 1.4
		row_go.operator(
			BETTERCHAR_OT_launch_native_stage.bl_idname,
			text="Open Studio",
			icon='WINDOW',
		)

		box_native.operator(
			BETTERCHAR_OT_launch_blender_stage.bl_idname,
			text="Open Floating Blender Stage",
			icon='VIEW3D',
		)


CLASSES = (
	BetterCharacterSettings,
	BETTERCHAR_OT_launch_native_stage,
	BETTERCHAR_OT_launch_blender_stage,
	BETTERCHAR_PT_autorig,
)
