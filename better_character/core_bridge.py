# BetterCharacter — Live Loopback IPC Bridge between Blender and core.exe (bc-core).
# Handles binary-fast mesh extraction, rig spec instantiation in Blender, and background
# command polling so Studio UI actions execute live inside the active Blender scene.

import json
import os
import socket
import struct
import sys
import tempfile
from pathlib import Path

_POLL_INTERVAL = 0.15
_TIMER_RUNNING = False
_LAST_MESH_OBJECTS = []
_LAST_RIG_OBJECT = None


def runtime_state_dir():
	"""Return the cross-platform runtime directory where core.exe writes core.json."""
	custom = os.environ.get("BETTER_CHARACTER_STATE_DIR", "").strip()
	if custom:
		return Path(custom)
	if sys.platform == "win32":
		local = os.environ.get("LOCALAPPDATA")
		if local:
			return Path(local) / "BetterCharacter"
	else:
		xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
		if xdg:
			return Path(xdg) / "better-character"
		home = os.environ.get("HOME", "").strip()
		if home:
			return Path(home) / ".cache" / "better-character"
	return Path(tempfile.gettempdir()) / "better-character"


def endpoint_file_path():
	"""Return the path to core.json written by the resident core.exe daemon."""
	return runtime_state_dir() / "core.json"


def read_endpoint():
	"""Read the active core.exe endpoint record, or return None if unavailable."""
	path = endpoint_file_path()
	if not path.is_file():
		return None
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
		if isinstance(data.get("port"), int) and data["port"] > 0:
			return data
	except (OSError, json.JSONDecodeError):
		return None
	return None


def _recv_exact(sock, size):
	buf = bytearray()
	while len(buf) < size:
		chunk = sock.recv(size - len(buf))
		if not chunk:
			raise ConnectionError("IPC connection closed unexpectedly")
		buf.extend(chunk)
	return bytes(buf)


def call_core(payload, timeout=3.0):
	"""Send one length-prefixed JSON request to core.exe and decode its response."""
	ep = read_endpoint()
	if ep is None:
		return None
	encoded = json.dumps(payload).encode("utf-8")
	frame = struct.pack("<I", len(encoded)) + encoded
	try:
		with socket.create_connection(("127.0.0.1", ep["port"]), timeout=timeout) as sock:
			sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
			sock.settimeout(timeout)
			sock.sendall(frame)
			header = _recv_exact(sock, 4)
			(resp_len,) = struct.unpack("<I", header)
			body = _recv_exact(sock, resp_len)
			return json.loads(body.decode("utf-8"))
	except (OSError, ValueError, ConnectionError):
		return None


def is_core_alive():
	"""Return True when a resident core.exe daemon responds to Ping."""
	resp = call_core({"op": "ping"}, timeout=0.4)
	return isinstance(resp, dict) and resp.get("status") == "pong"


def stop_core():
	"""Gracefully request core.exe shutdown if running."""
	call_core({"op": "shutdown"}, timeout=0.5)


def collect_target_meshes(context):
	"""Resolve the target character mesh(es) from BetterCharacterSettings or selection."""
	props = context.scene.better_character
	if props.target_mesh is not None and props.target_mesh.type == 'MESH':
		return [props.target_mesh]
	selected = [obj for obj in context.selected_objects if obj.type == 'MESH']
	if selected:
		return selected
	if context.active_object is not None and context.active_object.type == 'MESH':
		return [context.active_object]
	return []


def settings_to_core_config(props):
	"""Serialize Blender BetterCharacterSettings into the bc-ipc RigConfig schema."""
	return {
		"archetype": str(props.archetype),
		"include_fingers": bool(props.include_fingers),
		"include_toes": bool(props.include_toes),
		"extra_arm_pairs": int(props.extra_arm_pairs),
		"tentacle_count": int(props.tentacle_count),
		"tentacle_segments": int(props.tentacle_segments),
		"add_twist_bones": bool(props.add_twist_bones),
		"add_eye_aim": bool(props.add_eye_aim),
		"add_basic_face": bool(props.add_basic_face),
		"auto_bind_weights": bool(props.auto_bind_weights),
	}


def export_blender_mesh(context, mesh_objects):
	"""Extract evaluated world-space vertices and triangulated indices for core.exe."""
	import bmesh

	depsgraph = context.evaluated_depsgraph_get()
	vertices = []
	triangles = []
	offset = 0

	for obj in mesh_objects:
		if obj is None or obj.type != 'MESH':
			continue
		eval_obj = obj.evaluated_get(depsgraph)
		mesh = eval_obj.to_mesh()
		if mesh is None:
			continue
		try:
			bm = bmesh.new()
			bm.from_mesh(mesh)
			bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
			bmesh.ops.triangulate(bm, faces=bm.faces[:])
			bm.verts.ensure_lookup_table()
			bm.verts.index_update()

			for v in bm.verts:
				vertices.append([float(v.co.x), float(v.co.y), float(v.co.z)])
			for f in bm.faces:
				if len(f.verts) == 3:
					triangles.append([
						offset + f.verts[0].index,
						offset + f.verts[1].index,
						offset + f.verts[2].index,
					])
			offset += len(bm.verts)
			bm.free()
		finally:
			eval_obj.to_mesh_clear()

	name = mesh_objects[0].name if mesh_objects else "Character"
	return {
		"name": name,
		"vertices": vertices,
		"triangles": triangles,
	}


def sync_scene_to_core(context):
	"""Push the active Blender character mesh and AutoRig settings into core.exe."""
	global _LAST_MESH_OBJECTS
	meshes = collect_target_meshes(context)
	_LAST_MESH_OBJECTS = list(meshes)
	if not meshes:
		return None
	mesh_payload = export_blender_mesh(context, meshes)
	config = settings_to_core_config(context.scene.better_character)
	return call_core(
		{
			"op": "load_mesh",
			"mesh": mesh_payload,
			"config": config,
			"from_blender": True,
		},
		timeout=5.0,
	)


def build_rig_from_spec(context, spec):
	"""Instantiate a core.exe RigSpec directly as a native Blender Armature."""
	global _LAST_RIG_OBJECT
	import bpy
	from mathutils import Vector

	bones_data = spec.get("bones") or []
	if not bones_data:
		return None

	rig_name = spec.get("rig_name") or "BetterCharacter_Rig"
	arm_data = bpy.data.armatures.new(rig_name)
	arm_obj = bpy.data.objects.new(rig_name, arm_data)
	context.scene.collection.objects.link(arm_obj)
	arm_obj.show_in_front = True

	def _ensure_col(col_name):
		col = arm_data.collections.get(col_name)
		if col is None:
			col = arm_data.collections.new(col_name)
		return col

	bpy.ops.object.select_all(action='DESELECT')
	arm_obj.select_set(True)
	context.view_layer.objects.active = arm_obj
	bpy.ops.object.mode_set(mode='EDIT')

	ebones = arm_data.edit_bones
	created = {}
	for b in bones_data:
		eb = ebones.new(b["name"])
		head = Vector(b["head"])
		tail = Vector(b["tail"])
		if (tail - head).length < 1e-4:
			tail = head + Vector((0.0, 0.0, 0.08))
		eb.head = head
		eb.tail = tail
		eb.use_deform = bool(b.get("deform", True))
		col = _ensure_col(b.get("collection") or "Deform")
		col.assign(eb)
		created[b["name"]] = eb

	for b in bones_data:
		parent_name = b.get("parent")
		eb = created.get(b["name"])
		parent_eb = created.get(parent_name) if parent_name else None
		if eb is not None and parent_eb is not None:
			eb.parent = parent_eb
			eb.use_connect = (eb.head - parent_eb.tail).length < 1e-3
		roll = b.get("roll_axis")
		if eb is not None and roll is not None:
			roll_vec = Vector(roll)
			if roll_vec.length > 1e-4:
				eb.align_roll(roll_vec)

	bpy.ops.object.mode_set(mode='OBJECT')

	for con_spec in spec.get("constraints") or []:
		pb = arm_obj.pose.bones.get(con_spec.get("bone_name", ""))
		if pb is not None:
			con = pb.constraints.new(con_spec.get("kind", "DAMPED_TRACK"))
			con.target = arm_obj
			con.subtarget = con_spec.get("subtarget", "")
			con.track_axis = con_spec.get("track_axis", "TRACK_Y")

	if spec.get("auto_bind_weights", True) and _LAST_MESH_OBJECTS:
		bpy.ops.object.select_all(action='DESELECT')
		for mobj in _LAST_MESH_OBJECTS:
			if mobj is not None and mobj.name in bpy.data.objects and mobj.type == 'MESH':
				mobj.select_set(True)
		arm_obj.select_set(True)
		context.view_layer.objects.active = arm_obj
		try:
			bpy.ops.object.parent_set(type='ARMATURE_AUTO')
		except RuntimeError:
			bpy.ops.object.parent_set(type='ARMATURE_NAME')

	_LAST_RIG_OBJECT = arm_obj
	return arm_obj


def _execute_blender_command(cmd):
	"""Execute one BlenderCommand dequeued from core.exe inside Blender's main thread."""
	import bpy

	kind = cmd.get("cmd")
	ctx = bpy.context
	if kind == "build_rig":
		build_rig_from_spec(ctx, cmd.get("spec") or {})
	elif kind == "set_armature_mode":
		if _LAST_RIG_OBJECT is not None and _LAST_RIG_OBJECT.name in bpy.data.objects:
			bpy.ops.object.select_all(action='DESELECT')
			_LAST_RIG_OBJECT.select_set(True)
			ctx.view_layer.objects.active = _LAST_RIG_OBJECT
			mode = cmd.get("mode", "POSE")
			try:
				bpy.ops.object.mode_set(mode=mode)
			except RuntimeError:
				pass
	elif kind == "reset_pose":
		if _LAST_RIG_OBJECT is not None and _LAST_RIG_OBJECT.name in bpy.data.objects:
			for pb in _LAST_RIG_OBJECT.pose.bones:
				pb.location = (0.0, 0.0, 0.0)
				pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
				pb.rotation_euler = (0.0, 0.0, 0.0)
				pb.scale = (1.0, 1.0, 1.0)
	elif kind == "rebind_weights":
		if _LAST_RIG_OBJECT is not None and _LAST_MESH_OBJECTS:
			bpy.ops.object.select_all(action='DESELECT')
			for mobj in _LAST_MESH_OBJECTS:
				if mobj is not None and mobj.name in bpy.data.objects:
					mobj.select_set(True)
			_LAST_RIG_OBJECT.select_set(True)
			ctx.view_layer.objects.active = _LAST_RIG_OBJECT
			try:
				bpy.ops.object.parent_set(type='ARMATURE_AUTO')
			except RuntimeError:
				pass
	elif kind == "sync_mesh_request":
		sync_scene_to_core(ctx)


def _poll_timer_callback():
	"""Periodic Blender timer polling core.exe for queued Studio commands."""
	global _TIMER_RUNNING
	if not _TIMER_RUNNING:
		return None
	resp = call_core({"op": "poll_blender_commands"}, timeout=0.25)
	if isinstance(resp, dict) and resp.get("status") == "blender_commands":
		for cmd in resp.get("commands") or []:
			try:
				_execute_blender_command(cmd)
			except Exception as exc:
				print(f"[BetterCharacter] Failed executing core command: {exc}")
	return _POLL_INTERVAL


def start_poll_timer():
	"""Register the lightweight Blender background poll timer if not already active."""
	global _TIMER_RUNNING
	if _TIMER_RUNNING:
		return
	try:
		import bpy
		_TIMER_RUNNING = True
		bpy.app.timers.register(_poll_timer_callback, first_interval=_POLL_INTERVAL, persistent=True)
	except ImportError:
		pass


def stop_poll_timer():
	"""Stop polling core.exe when BetterCharacter unregisters."""
	global _TIMER_RUNNING
	_TIMER_RUNNING = False
