# Native Rust Studio & Headless Core (`native/`)

The `native/` directory is a multi-crate Rust Cargo workspace that builds two executables per platform:
1. **`better-character`** (`better-character.exe` on Windows): Native GPUI Studio desktop window.
2. **`core`** (`core.exe` on Windows): Standalone headless AutoRig engine and localhost IPC daemon.

## Workspace Crates

| Crate | Path | Role |
| --- | --- | --- |
| `better-character` (root bin) | `native/src/` | GPUI Studio desktop application (`main.rs`, `app.rs`, `cli.rs`, `ui_mode.rs`). |
| `bc-ipc` | `native/crates/bc-ipc/` | Wire protocol, shared data structures (`MeshData`, `RigConfig`, `RigPointer`, `RigSpec`, `SessionState`), endpoint discovery (`core.json`), and synchronous TCP `CoreClient`. |
| `bc-core` | `native/crates/bc-core/` | Headless 3D math (`math3d.rs`), triangle BVH & volume raycaster (`bvh.rs`), joint/pointer & armature solver (`solver.rs`), and multi-threaded TCP server (`server.rs`). |
| `bc-core-bin` (`core` bin) | `native/crates/bc-core-bin/` | CLI entry point for the persistent headless `core` daemon (`--port`, `--idle-secs`). |
| `bc-engine` | `native/crates/bc-engine/` | Orbit camera (`camera.rs`) and CPU software rasterizer (`raster.rs`) rendering both **2D3D** (stylized flat/silhouetted 2.5D) and **3D** shaded character viewports with interactive pointer hit-testing. |

## Studio CLI Contract (`native/src/cli.rs` & `ui_mode.rs`)

```text
better-character [--ui <name>]
better-character --ui=<name>
better-character --list-uis
better-character --help | -h
```

Registered `UiMode` values (verified by `native/tests/test_cli_contract.py`):

| `--ui` value | Aliases | Window Label | Description |
| --- | --- | --- | --- |
| `stage` *(default)* | `character-stage`, `autorig`, `auto-rig` | `AutoRig` | Dedicated AutoRig Studio with interactive 2D3D/3D viewport & joint pointer editing. |
| `post-edit` | `post_edit` | `AutoRig · Post-Edit` | Rig post-edit and pose testing workspace. |
| `painting` | `paint` | `Painting` | Texture and weight painting workspace. |
| `garments` | `garment`, `accessories` | `Garments` | Garment and accessory workspace. |
| `states` | `state` | `Character States` | Character States management workspace. |

## Headless Core Engine (`bc-core` & `bc-core-bin`)

- **`math3d.rs`**: `Vec3` vector math (`dot`, `cross`, `normalized`, `lerp`, `rotate_z`) and `Aabb` ray-box intersection.
- **`bvh.rs`**: `MeshBvh` SAH/midpoint triangle BVH supporting fast `ray_cast`, `raycast_volume_center`, and `recenter_inside_volume` so dragged joint pointers snap cleanly to the interior volume of a mesh.
- **`solver.rs`**:
  - `compute_bounds`: Character bounding box and height/width metrics.
  - `detect_body_pointers`: Automatic body joint placement for Humanoid, Multi-Arm, and Radial/Tentacle archetypes.
  - `generate_hand_foot_pointers`: 5-finger and toe chain generation.
  - `mirror_world_point` / `mirror_pointer_id`: Live X-axis symmetry editing.
  - `build_rig_spec`: Generates complete `RigSpec` (deform bones, helper twist bones, eye-aim controllers, jaw bone, and `ConstraintSpec` entries).
  - `save_pattern_memory`: Saves reusable pointer patterns to disk.
  - `build_default_humanoid_mesh`: Built-in preview mesh when Studio is launched standalone without Blender connected.
- **`server.rs`**: `CoreSession` + `serve()` listens on `127.0.0.1:<ephemeral_port>` and writes `EndpointFile` (`pid`, `port`, `version`) to `runtime_state_dir()/core.json`:
  - Windows: `%LOCALAPPDATA%\BetterCharacter\core.json`
  - Linux/macOS: `$XDG_CACHE_HOME/better-character/core.json` (or `~/.cache/better-character/core.json`)
  - Override: `BETTER_CHARACTER_STATE_DIR` environment variable.

## 2D3D / 3D Viewport Engine (`bc-engine`)

- **`camera.rs`**: `OrbitCamera` with `frame_character`, `snap_front`, `snap_side`, `snap_back`, `orbit`, `zoom`, `project`, and `screen_ray` for picking.
- **`raster.rs`**: `FrameBuffer` + `render_viewport()` supporting `RenderMode` switching (2D3D flat/silhouette vs. full 3D shaded), wireframe/bone overlays, projected joint pointers (`ProjectedPointer`), and `pick_pointer()` screen-space hit-testing.

## IPC Wire Protocol (`bc-ipc`)

All messages between Blender (`core_bridge.py`), GPUI Studio (`app.rs`), and `core` (`server.rs`) use a simple **length-prefixed JSON** frame over localhost TCP:
- 4-byte little-endian `u32` payload length (capped at `MAX_FRAME_BYTES`) followed by UTF-8 JSON.

### `CoreRequest` Operations (`"op"` tag, `snake_case`)

| Request | Purpose |
| --- | --- |
| `ping` | Health check returning `version`, `pid`, `revision`, and `has_mesh`. |
| `get_state` / `get_mesh` | Fetch current `SessionState` snapshot or raw `MeshData`. |
| `load_mesh` | Stream Blender mesh vertices/triangles + `RigConfig` into `core`. |
| `update_config` | Update `RigConfig` (archetype, fingers, toes, extra arms, tentacles, twist/eye/face flags). |
| `set_facing_yaw` / `set_mirror_x` / `set_stage` | Adjust character facing rotation, X-symmetry, or active `RigStage`. |
| `move_pointer` / `raycast_move_pointer` | Move a joint pointer directly or by raycasting + volume-centering against the mesh BVH. |
| `recenter_pointer` / `recenter_all` | Snap one or all pointers back to the mesh volume interior. |
| `set_pose_bone` / `reset_pose` | Test live pose rotations in Post-Edit mode or reset pose. |
| `build_rig` | Compile `RigSpec` and optionally enqueue `BlenderCommand::BuildRig` for Blender. |
| `queue_blender_command` / `poll_blender_commands` | Command queue drained by Blender's `core_bridge` poll timer (`build_rig`, `set_armature_mode`, `reset_pose`, `rebind_weights`, `sync_mesh_request`). |
| `save_pattern` | Persist current pointer layout to pattern memory. |
| `wake_ui` / `poll_ui_wake` | Focus or switch workspace in an already-running Studio instance. |
| `shutdown` | Gracefully terminate `core` (used by `stop_core()` and the auto-updater before swapping binaries on Windows). |
