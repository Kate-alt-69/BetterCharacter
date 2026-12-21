# BetterCharacter — Blender setup panel and AutoRig Studio / floating-window launchers.

import time
import bpy

from . import auto_updater
from . import core_bridge
from . import native_launcher
from . import texturing_bridge


def _is_mesh(self, obj):
	return obj is not None and obj.type == 'MESH'


class BetterCharacterSettings(bpy.types.PropertyGroup):
	"""Scene-level settings for the BetterCharacter Auto-Rigger & Studio."""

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
		description="Choose which dedicated interface to open",
		items=[
			("stage", "AutoRig Studio", "Dedicated AutoRig workflow with 2D3D/3D viewport"),
			("post-edit", "AutoRig · Post-Edit", "Rig editing and pose testing workspace"),
			("painting", "Painting", "Texture and weight painting workspace"),
			("garments", "Garments", "Garment and accessory workspace"),
			("states", "Character States", "Outfit and state management workspace"),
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
	"""Sync the selected mesh to core.exe and open the dedicated AutoRig GPUI Studio."""

	bl_idname = "better_character.launch_native_stage"
	bl_label = "Open AutoRig Studio"
	bl_options = {'REGISTER'}

	def execute(self, context):
		try:
			studio_bin = native_launcher.ensure_native_binary()
			# Start or reuse the warm core.exe daemon, then stream the selected character mesh.
			if native_launcher.ensure_core_running(studio_bin):
				for _ in range(15):
					if core_bridge.is_core_alive():
						break
					time.sleep(0.02)
				core_bridge.sync_scene_to_core(context)
				core_bridge.start_poll_timer()
			native_launcher.launch_native_ui(context.scene.better_character.native_ui)
		except native_launcher.NativeLaunchError as exc:
			self.report({'ERROR'}, str(exc))
			return {'CANCELLED'}

		self.report(
			{'INFO'},
			f"Opened BetterCharacter AutoRig ({native_launcher.current_edition()} edition)",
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
		box_native.label(text="AutoRig Studio", icon='WINDOW')
		box_native.label(text=f"Installed edition: {native_launcher.current_edition()}")
		box_native.prop(props, "native_ui", text="Workspace")
		row_go = box_native.row()
		row_go.scale_y = 1.4
		row_go.operator(
			BETTERCHAR_OT_launch_native_stage.bl_idname,
			text="Open AutoRig Studio",
			icon='WINDOW',
		)

		box_native.operator(
			BETTERCHAR_OT_launch_blender_stage.bl_idname,
			text="Open Floating Blender Stage",
			icon='VIEW3D',
		)

		box_tex = layout.box()
		bt_mod, bt_ver = texturing_bridge.find_installed_module()
		if bt_mod is not None:
			box_tex.label(text=f"BetterTexture-ing v{bt_ver}", icon='TEXTURE')
			row_prep = box_tex.row()
			row_prep.scale_y = 1.2
			row_prep.operator(
				"better_character.prepare_painting",
				text="Prepare Mesh for Painting",
				icon='TPAINT_HLT',
			)
			row_swap = box_tex.row(align=True)
			row_swap.operator(
				"better_character.install_texturing_disk",
				text="Swap Version (.zip)",
				icon='FILE_FOLDER',
			)
			row_swap.operator(
				"better_character.install_texturing_github",
				text="Update",
				icon='IMPORT',
			)
		else:
			box_tex.label(text="BetterTexture-ing (Optional)", icon='TEXTURE')
			row_inst = box_tex.row(align=True)
			row_inst.operator(
				"better_character.install_texturing_github",
				text="Auto-Install",
				icon='IMPORT',
			)
			row_inst.operator(
				"better_character.install_texturing_disk",
				text="Install from Disk",
				icon='FILE_FOLDER',
			)

		row_upd = layout.row(align=True)
		row_upd.label(text=auto_updater.get_status_line(), icon='URL')
		row_upd.operator("better_character.check_updates", text="", icon='FILE_REFRESH')


CLASSES = (
	BetterCharacterSettings,
	BETTERCHAR_OT_launch_native_stage,
	BETTERCHAR_OT_launch_blender_stage,
	BETTERCHAR_PT_autorig,
)
