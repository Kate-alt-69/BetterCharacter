# BetterCharacter Blender Extension (`better_character/`)

**BetterCharacter** is a Blender 4.2+ extension (`id = "better_character"`, `version = "0.1.0"`) for automatic character rigging with a dedicated Rust/GPUI Studio sidecar, an optional floating Blender Stage window, and a built-in bridge/installer for **BetterTexture-ing**.

## Features Inside the Add-on

### 1. 3D Viewport N-Panel (`View3D → Sidebar → BetterCharacter`)
Defined in `better_character/ui_panel.py` (`BETTERCHAR_PT_autorig`):

- **Character Mesh & Pattern**:
  - `target_mesh`: Optional primary mesh picker (leave blank to auto-collect all selected meshes).
  - `archetype`: Topology classification pattern — `AUTO` (Auto Detect), `HUMANOID`, `MULTI_ARM`, or `RADIAL` (Radial / Tentacle).
- **Limbs & Appendages**:
  - `include_fingers` / `include_toes`: Toggle 5-finger hand and toe joint/tip pointers.
  - `extra_arm_pairs` (`0..4`): Generate symmetric extra arm pairs (e.g., 4-armed characters).
  - `tentacle_count` (`0..12`) & `tentacle_segments` (`2..16`): Generate radial tail or tentacle chains.
- **Controllers & Binding**:
  - `add_twist_bones`: Smooth helper twist bones on arms and legs.
  - `add_eye_aim`: Camera-rig-style Look-At Master + L/R Eye Aim controllers.
  - `add_basic_face`: Basic Jaw deform bone for quick lip-sync.
  - `auto_bind_weights`: Automatically bind character meshes via Blender Automatic Heat Diffusion Weights.
- **AutoRig Studio & Floating Stage Launchers**:
  - `native_ui`: Target Studio workspace (`stage`, `post-edit`, `painting`, `garments`, `states`).
  - **Open AutoRig Studio** (`better_character.launch_native_stage`): Ensures the platform Studio binary is available, starts/reuses `core.exe`, streams the selected mesh over IPC, starts the Blender command poll timer, and opens GPUI Studio.
  - **Open Floating Blender Stage** (`better_character.launch_blender_stage`): Loads `void_window.py` (downloading `stage-window.zip` on demand in Compact edition) and opens the floating Blender-native Stage window.
- **BetterTexture-ing Integration Box**:
  - When **BetterTexture-ing** is installed: displays its version, a 1-click **Prepare Mesh for Painting** button (`better_character.prepare_painting`), **Swap Version (.zip)** (`better_character.install_texturing_disk`), and **Update** (`better_character.install_texturing_github`).
  - When not installed: offers **Auto-Install** from GitHub Releases or **Install from Disk** (version-agnostic `.zip` installer).
- **Post-Release Auto-Updater Footer**:
  - Shows `v0.1.0-0001 · <status>` and a manual refresh button (`better_character.check_updates`).

### 2. Compact vs. Complete Editions (`native_release.json`)
- **Compact (`v<version>-compact`)**: Lightweight Python extension ZIP (`better_character-<version>-compact.zip`). Excludes `void_window.py` and `native/` binaries; downloads only the current OS's `studio-<target>.zip` and `stage-window.zip` on first use with strict SHA-256 verification against `payload_manifest.json`.
- **Complete (`v<version>-complete`)**: Self-contained offline ZIP (`better_character-<version>-complete.zip`) bundling all Python scripts, `void_window.py`, and prebuilt `better-character` + `core` binaries + Linux runtime sidecars for Windows (`x86_64`), Linux (`x86_64`), and macOS (`aarch64`).

### 3. Floating Blender Stage Window (`void_window.py`)
An optional Blender-native floating workspace (`better_character.character_stage`, `better_character.stage_action`) that installs a clean header hook (`install_header_hook` / `uninstall_header_hook`) for stage-by-stage pointer editing directly inside Blender without requiring the external GPUI window.

### 4. Slotted v0.2 Roadmap Modules
- `face_module.py`: Planned Facial Island & Mouth-Cavity Detector + non-destructive ARKit 52 Shape-Key Builder (disconnected island scan for eyes/tongue/teeth/eyebrows, frontal raycast landmarks, temporary deform rig baked to FACS/ARKit shape keys).
- `garment_module.py`: Planned On-Character Garment/Accessory Builder & Character States Switcher (1-click shell extraction with non-destructive Solidify + Under-Body Masking, auto weight transfer, rigid bone-snap sockets, bone spring chains, keyframeable Character States).

## Module-by-Module Reference

| File | Responsibility | Key Symbols |
| --- | --- | --- |
| `__init__.py` | Extension entry point: module reload, class registration, Scene property binding, and `auto_updater` lifecycle. | `register()`, `unregister()` |
| `blender_manifest.toml` | Blender 4.2+ extension manifest (`id = "better_character"`, `version = "0.1.0"`, `network` permission). | — |
| `native_release.json` | Schema v2 edition and on-demand component pin configuration (`compact`, `complete`, `studio-{target}.zip`, `stage-window.zip`). | — |
| `ui_panel.py` | Scene settings `PropertyGroup`, Studio/Stage launch operators, and `BETTERCHAR_PT_autorig` panel. | `BetterCharacterSettings`, `BETTERCHAR_OT_launch_native_stage`, `BETTERCHAR_OT_launch_blender_stage`, `BETTERCHAR_PT_autorig` |
| `core_bridge.py` | Localhost TCP client talking to `core.exe` (`bc-ipc` framing), mesh exporter, Blender command poller (`bpy.app.timers`), and `RigSpec` → Blender Armature builder. | `call_core()`, `is_core_alive()`, `stop_core()`, `export_blender_mesh()`, `sync_scene_to_core()`, `build_rig_from_spec()`, `start_poll_timer()`, `stop_poll_timer()` |
| `native_launcher.py` | Edition detector, payload SHA-256 verifier, on-demand Compact component downloader, `core` daemon spawner, and Studio process launcher. | `current_edition()`, `ensure_native_binary()`, `find_core_binary()`, `ensure_core_running()`, `launch_native_ui()`, `register_stage_window()` |
| `pattern_engine.py` | Pure-Blender BVH builder, volume raycast recentering, character bounds, body/hand/foot pointer detection, X-mirroring, and JSON pattern memory persistence. | `build_combined_bvh()`, `raycast_volume_center()`, `recenter_inside_volume()`, `detect_body_pointers()`, `generate_hand_foot_pointers()`, `save_pattern_memory()` |
| `rig_builder.py` | Builds Blender armatures, deform/control bones, IK/twist/eye-aim constraints, and automatic weight binding from joint pointers. | `build_rig_from_pointers()` |
| `void_window.py` | Floating Blender-native Character Stage window and header hook (bundled in Complete, on-demand in Compact). | `BETTERCHAR_OT_character_stage`, `BETTERCHAR_OT_stage_action`, `is_stage_window()` |
| `texturing_bridge.py` | Runtime detection of `bettertexture_ing` plus dual installer (GitHub Release `bt-v*` auto-install and version-agnostic safe ZIP install from disk). | `validate_texturing_zip()`, `find_installed_module()`, `install_from_disk()`, `download_latest_github_zip()` |
| `auto_updater.py` | Background post-release updater with ETag caching, SHA-256 validation, `core.exe` shutdown, and `AddonPreferences`. | `BETTERCHAR_OT_check_updates`, `BetterCharacterPreferences`, `start_auto_updater()`, `stop_auto_updater()`, `is_newer_post_release()` |
| `face_module.py` | Slotted v0.2 facial rig & ARKit shape-key module placeholder. | — |
| `garment_module.py` | Slotted v0.2 garment extraction & Character States module placeholder. | — |
