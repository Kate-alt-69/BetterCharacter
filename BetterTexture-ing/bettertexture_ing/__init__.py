"""BetterTexture-ing — Standalone pure-Python Blender 4.2+ UV & texturing extension."""

from __future__ import annotations

import importlib
import bpy

from . import auto_updater
from . import overlay
from . import scale_calc
from . import texture_ops
from . import ui_panels
from . import uv_analyzer
from . import uv_raster
from . import uv_ops


API_VERSION = 1
VERSION = "0.1.0"


def _reload_modules() -> None:
	for mod in (auto_updater, scale_calc, uv_analyzer, uv_raster, overlay, uv_ops, texture_ops, ui_panels):
		importlib.reload(mod)


def _all_classes():
	return (*auto_updater.CLASSES, *uv_ops.CLASSES, *texture_ops.CLASSES, *ui_panels.CLASSES)


def prepare_mesh_for_painting(context, obj=None, *, scale_mode="AUTO", fill_mode="BLANK_CANVAS", enter_paint_mode=True):
	"""Public bridge entry point callable from BetterCharacter or external scripts."""
	return texture_ops.prepare_mesh_for_painting(
		context,
		obj=obj,
		scale_mode=scale_mode,
		fill_mode=fill_mode,
		enter_paint_mode=enter_paint_mode,
	)


def register() -> None:
	_reload_modules()
	for cls in _all_classes():
		bpy.utils.register_class(cls)
	bpy.types.Scene.bettertexture_ing = bpy.props.PointerProperty(
		type=ui_panels.BetterTexturingSettings
	)
	auto_updater.start_auto_updater()


def unregister() -> None:
	auto_updater.stop_auto_updater()
	overlay.disable()
	if hasattr(bpy.types.Scene, "bettertexture_ing"):
		del bpy.types.Scene.bettertexture_ing
	for cls in reversed(_all_classes()):
		try:
			bpy.utils.unregister_class(cls)
		except RuntimeError:
			pass
