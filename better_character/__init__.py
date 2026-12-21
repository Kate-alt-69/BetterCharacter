# BetterCharacter — Blender 4.2+ Extension Entry Point.

import importlib
import bpy

from . import auto_updater
from . import core_bridge
from . import pattern_engine
from . import rig_builder
from . import face_module
from . import garment_module
from . import native_launcher
from . import texturing_bridge
from . import ui_panel


def _reload_modules():
	for mod in (
		auto_updater,
		core_bridge,
		pattern_engine,
		rig_builder,
		face_module,
		garment_module,
		native_launcher,
		texturing_bridge,
		ui_panel,
	):
		importlib.reload(mod)


def _all_classes():
	return (*auto_updater.CLASSES, *texturing_bridge.CLASSES, *ui_panel.CLASSES)


def register():
	_reload_modules()
	for cls in _all_classes():
		bpy.utils.register_class(cls)
	bpy.types.Scene.better_character = bpy.props.PointerProperty(type=ui_panel.BetterCharacterSettings)
	auto_updater.start_auto_updater()


def unregister():
	auto_updater.stop_auto_updater()
	core_bridge.stop_poll_timer()
	native_launcher.unregister_stage_window()
	if hasattr(bpy.types.Scene, "better_character"):
		del bpy.types.Scene.better_character
	for cls in reversed(_all_classes()):
		try:
			bpy.utils.unregister_class(cls)
		except RuntimeError:
			pass
