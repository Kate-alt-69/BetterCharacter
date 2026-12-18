# BetterCharacter — Blender 4.2+ Extension Entry Point.

import importlib
import bpy

from . import pattern_engine
from . import rig_builder
from . import void_window
from . import face_module
from . import garment_module
from . import native_launcher
from . import ui_panel


def _reload_modules():
    for mod in (
        pattern_engine,
        rig_builder,
        void_window,
        face_module,
        garment_module,
        native_launcher,
        ui_panel,
    ):
        importlib.reload(mod)


def register():
    _reload_modules()
    for cls in ui_panel.CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.better_character = bpy.props.PointerProperty(type=ui_panel.BetterCharacterSettings)
    void_window.install_header_hook()


def unregister():
    void_window.uninstall_header_hook()
    if hasattr(bpy.types.Scene, "better_character"):
        del bpy.types.Scene.better_character
    for cls in reversed(ui_panel.CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
