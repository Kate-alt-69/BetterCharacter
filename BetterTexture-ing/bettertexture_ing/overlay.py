"""Live GPU overlay drawing UV overlap and inverted-face lines in Blender.

Draws directly inside both the existing UV / Image Editor (`SpaceImageEditor`) and
3D Viewport (`SpaceView3D`) using cached line segments — zero mesh mutation and zero
per-frame heavy geometry work.
"""

from __future__ import annotations

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import uv_analyzer


_OVERLAP_COLOR = (1.0, 0.18, 0.22, 0.95)
_INVERTED_COLOR = (1.0, 0.72, 0.14, 0.90)


class _OverlayState:
	enabled: bool = False
	object_name: str = ""
	report: uv_analyzer.UVAnalysisReport = uv_analyzer.UVAnalysisReport()
	handle_uv = None
	handle_3d = None


_STATE = _OverlayState()


def get_report() -> uv_analyzer.UVAnalysisReport:
	"""Return the most recently computed UV analysis report."""
	return _STATE.report


def is_enabled() -> bool:
	"""Return True when the live overlap line overlay is active."""
	return _STATE.enabled


def _tag_redraw() -> None:
	wm = getattr(bpy.context, "window_manager", None)
	if wm is None:
		return
	for win in wm.windows:
		for area in win.screen.areas:
			if area.type in {"IMAGE_EDITOR", "VIEW_3D"}:
				area.tag_redraw()


def refresh(obj=None, *, allow_udim: bool = False) -> uv_analyzer.UVAnalysisReport:
	"""Recompute UV overlap/inverted lines for `obj` (or active object) and redraw."""
	target = obj or getattr(bpy.context, "active_object", None)
	if target is None or target.type != "MESH":
		_STATE.object_name = ""
		_STATE.report = uv_analyzer.UVAnalysisReport()
		_tag_redraw()
		return _STATE.report

	_STATE.object_name = target.name
	_STATE.report = uv_analyzer.analyze_blender_object(target, allow_udim=allow_udim)
	_tag_redraw()
	return _STATE.report


def _draw_uv_overlay() -> None:
	if not _STATE.enabled:
		return
	report = _STATE.report
	if not report.overlap_lines_2d and not report.inverted_lines_2d:
		return

	shader = gpu.shader.from_builtin("UNIFORM_COLOR")
	gpu.state.blend_set("ALPHA")
	gpu.state.line_width_set(2.0)
	try:
		if report.inverted_lines_2d:
			batch = batch_for_shader(shader, "LINES", {"pos": report.inverted_lines_2d})
			shader.bind()
			shader.uniform_float("color", _INVERTED_COLOR)
			batch.draw(shader)
		if report.overlap_lines_2d:
			batch = batch_for_shader(shader, "LINES", {"pos": report.overlap_lines_2d})
			shader.bind()
			shader.uniform_float("color", _OVERLAP_COLOR)
			batch.draw(shader)
	finally:
		gpu.state.line_width_set(1.0)
		gpu.state.blend_set("NONE")


def _draw_3d_overlay() -> None:
	if not _STATE.enabled:
		return
	report = _STATE.report
	if not report.overlap_lines_3d and not report.inverted_lines_3d:
		return

	shader = gpu.shader.from_builtin("UNIFORM_COLOR")
	gpu.state.blend_set("ALPHA")
	gpu.state.depth_test_set("LESS_EQUAL")
	gpu.state.line_width_set(2.5)
	try:
		if report.inverted_lines_3d:
			batch = batch_for_shader(shader, "LINES", {"pos": report.inverted_lines_3d})
			shader.bind()
			shader.uniform_float("color", _INVERTED_COLOR)
			batch.draw(shader)
		if report.overlap_lines_3d:
			batch = batch_for_shader(shader, "LINES", {"pos": report.overlap_lines_3d})
			shader.bind()
			shader.uniform_float("color", _OVERLAP_COLOR)
			batch.draw(shader)
	finally:
		gpu.state.line_width_set(1.0)
		gpu.state.depth_test_set("NONE")
		gpu.state.blend_set("NONE")


def enable(obj=None, *, allow_udim: bool = False) -> uv_analyzer.UVAnalysisReport:
	"""Enable UV Editor + 3D Viewport overlap line drawing and compute fresh lines."""
	if _STATE.handle_uv is None:
		_STATE.handle_uv = bpy.types.SpaceImageEditor.draw_handler_add(
			_draw_uv_overlay, (), "WINDOW", "POST_VIEW"
		)
	if _STATE.handle_3d is None:
		_STATE.handle_3d = bpy.types.SpaceView3D.draw_handler_add(
			_draw_3d_overlay, (), "WINDOW", "POST_VIEW"
		)
	_STATE.enabled = True
	return refresh(obj, allow_udim=allow_udim)


def disable() -> None:
	"""Disable and unregister both GPU overlay draw handlers cleanly."""
	_STATE.enabled = False
	if _STATE.handle_uv is not None:
		try:
			bpy.types.SpaceImageEditor.draw_handler_remove(_STATE.handle_uv, "WINDOW")
		except Exception:
			pass
		_STATE.handle_uv = None
	if _STATE.handle_3d is not None:
		try:
			bpy.types.SpaceView3D.draw_handler_remove(_STATE.handle_3d, "WINDOW")
		except Exception:
			pass
		_STATE.handle_3d = None
	_tag_redraw()
