"""BetterTexture-ing — Standalone pure-Python Blender 4.2+ UV & texturing extension."""

from __future__ import annotations

import importlib
import bpy

from . import overlay
from . import scale_calc
from . import texture_ops
from . import ui_panels
from . import uv_analyzer
from . import uv_ops


API_VERSION = 1
VERSION = "0.1.0"


def _reload_modules() -> None:
	for mod in (scale_calc, uv_analyzer, overlay, uv_ops, texture_ops, ui_panels):
		importlib.reload(mod)


def _all_classes():
	return (*uv_ops.CLASSES, *texture_ops.CLASSES, *ui_panels.CLASSES)


def prepare_mesh_for_painting(context, obj=None, *, scale_mode="AUTO", fill_mode="NEUTRAL_CLAY", enter_paint_mode=True):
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
	bpy.types.Scene.better_texturing = bpy.props.PointerProperty(
		type=ui_panels.BetterTexturingSettings
	)


def unregister() -> None:
	overlay.disable()
	if hasattr(bpy.types.Scene, "better_texturing"):
		del bpy.types.Scene.better_texturing
	for cls in reversed(_all_classes()):
		try:
			bpy.utils.unregister_class(cls)
		except RuntimeError:
			pass
