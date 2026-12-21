# BetterTexture-ing Standalone Extension (`BetterTexture-ing/`)

**BetterTexture-ing** is an independent, pure-Python + NumPy Blender 4.2+ extension (`id = "bettertexture_ing"`, `name = "BetterTexture-ing"`, `version = "0.1.0"`, ZIP `BetterTexture-ing-0.1.0.zip`). It requires zero native binaries, works on any Blender mesh without BetterCharacter installed, and integrates seamlessly into Blender's existing **UV / Image Editor** and **3D Viewport** N-panels.

## Features Inside the Add-on

### 1. Live GPU UV Overlap & Health Diagnostics (`uv_analyzer.py`, `overlay.py`)
- **Live Overlap & Flipped-UV Lines** (`bettertexture_ing.toggle_overlay`, `bettertexture_ing.refresh_overlay`): Draws real-time GPU lines directly in both the **UV Editor (2D)** and **3D Viewport (3D)** highlighting:
  - **Overlapping UV triangles** (exact 2D SAT/segment-intersection test with spatial grid acceleration — ignores shared vertices/edges of clean adjacent quads).
  - **Flipped / inverted UV faces** (negative signed 2D area).
  - **Out-of-bounds UVs** outside `[0, 1]` (respects `allow_udim` for UDIM tiles `1001+`).
- **Edit Mode & Object Mode safe**: Uses `bmesh.from_edit_mesh(mesh)` when in Edit Mode and `mesh.loop_triangles` in Object Mode so UV inspection never crashes with empty loop collections.

### 2. Scale-Aware Clean Auto-UV & UV Editing Tools (`scale_calc.py`, `uv_ops.py`)
- **Automatic Texture Scale Resolution**: Computes mesh height and surface area to pick the right resolution tier and pixel bleed margin automatically (`AUTO`), or lets you override manually:
  - `LOW_512` (512×512 · 4px margin) — small props / retro / low-poly
  - `LOW` (1024×1024 · 6px margin) — compact props & accessories
  - `MID` (2048×2048 · 8px margin) — standard characters & hero props
  - `HIGH` (4096×4096 · 12px margin) — large meshes & close-up hero assets
- **Clean Auto-UV** (`bettertexture_ing.auto_uv`):
  - Respects mesh vertices, edges, and faces without splitting every flat-shaded triangle into disconnected shards.
  - Uses angle-based continuous island projection (`smart_project`, configurable `seam_angle` in degrees) or existing manual seams (`keep_user_seams`), upright island rotation, equalized texel scale, pixel-bleed packing, and `seam_bleed` padding in Texture Paint settings so painted strokes never show grey triangle edge lines.
- **Practical UV Repair Operators**:
  - **Fix Overlaps & Repack** (`bettertexture_ing.fix_overlaps`): Fixes overlapping/inverted islands and repacks cleanly inside `[0, 1]` bounds.
  - **Select Problems** (`bettertexture_ing.select_problems`): Selects all overlapping, flipped, or out-of-bounds faces directly in Edit Mode.
  - **Equalize** (`bettertexture_ing.equalize_texels`): Averages UV island scale for uniform texel density.
  - **Straighten Selected UVs** (`bettertexture_ing.straighten_uv`): Aligns selected UV loops cleanly.

### 3. Blank Canvas Auto-Texture & Non-Destructive Surface Looks (`texture_ops.py`)
- **Blank Auto-Texture** (`bettertexture_ing.auto_texture`): Creates a clean flat **Blank Canvas** (custom `base_color`) or calibrated **Texel Grid** PNG image at the resolved scale tier and links it to the active material without baking any metallic, specular, or lighting artifacts into the texture pixels.
- **Non-Destructive Surface Look Presets** (`surface_look` dropdown / `bettertexture_ing.apply_surface_look`): Changes how the texture renders in Blender's shader graph **only** — the underlying painted PNG data stays 100% untouched:
  - `BLANK` (**Blank Canvas**): Flat unlit 1:1 canvas with zero specular or metallic properties.
  - `CLAY` (**Clay**): Soft matte sculpted clay shading.
  - `PAPER` (**Paper**): Matte fibrous paper look with subtle procedural grain.
  - `METALLIC` (**Metallic**): Clean brushed/polished metallic shader.
  - `DOODLE` (**Doodle**): Crisp 2-band cel/toon hand-drawn look.
- **Resize** (`bettertexture_ing.resize_texture`): Resizes the active paint texture to the selected scale tier.
- **Prepare Mesh for Painting** (`bettertexture_ing.prepare_paint` & public `prepare_mesh_for_painting()`): One-click pipeline that runs Clean Auto-UV (if needed), creates/binds the Blank Canvas texture, sets paint seam bleed, and switches to Texture Paint mode.

### 4. Blockbench-Style 2D Unfolded UV-Shape Guide & PNG Export (`uv_raster.py`, `texture_ops.py`)
- **UV-Shape Guide Overlay** (`bettertexture_ing.toggle_uv_guide`): Pure Python + NumPy software rasterizer that draws a transparent-background 2D unfolded mesh template (translucent island fills + crisp outer island borders + subtle interior wireframe edges) and composites it non-destructively over your canvas via a shader Mix node (your painted PNG is never modified).
- **Export UV PNG** (`bettertexture_ing.export_uv_shapes`): Exports the rasterized 2D UV-Shape template directly as a transparent PNG for external painting apps.

### 5. Ucupaint Read-Only Compatibility & Auto-Updater
- **Ucupaint Layer Detection** (`detect_ucupaint_layers`): Automatically detects Ucupaint layer stacks on the active material and displays up to 6 layers with visibility icons in the panel without modifying Ucupaint's node tree.
- **Background Auto-Updater** (`auto_updater.py`): Periodically checks GitHub Release `bt-v<version>` (`release-meta.json`) on a background thread and updates automatically when a newer post-release (e.g. `0.1.0-0002`) is published.

## Module-by-Module Reference

| File | Responsibility | Key Symbols |
| --- | --- | --- |
| `__init__.py` | Extension entry point, public `prepare_mesh_for_painting()` bridge API, and `auto_updater` lifecycle. | `API_VERSION`, `VERSION`, `prepare_mesh_for_painting()`, `register()`, `unregister()` |
| `blender_manifest.toml` | Blender 4.2+ manifest (`id = "bettertexture_ing"`, `name = "BetterTexture-ing"`, `version = "0.1.0"`). | — |
| `ui_panels.py` | Shared N-panel layout rendered in both `IMAGE_EDITOR` (`BETTERTEX_PT_uv_editor`) and `VIEW_3D` (`BETTERTEX_PT_view3d`). | `BetterTexturingSettings`, `BETTERTEX_PT_uv_editor`, `BETTERTEX_PT_view3d` |
| `scale_calc.py` | Mesh dimension analysis, resolution tier presets, texel density estimation, and pixel bleed UV margin math. | `ScalePreset`, `resolve_scale()`, `estimate_texel_density()`, `compute_mesh_dimensions()` |
| `uv_analyzer.py` | Spatial-hashed 2D triangle overlap detector, signed-area inversion checker, and UDIM-aware bounds checker. | `UVTriangle`, `UVAnalysisReport`, `triangles_overlap_2d()`, `analyze_uv_triangles()`, `extract_mesh_uv_triangles()`, `analyze_blender_object()` |
| `overlay.py` | Blender `gpu` draw handlers for 2D UV Editor and 3D Viewport diagnostic lines. | `enable()`, `disable()`, `refresh()`, `is_enabled()`, `get_report()` |
| `uv_ops.py` | Auto-UV, overlap repair, problem selection, texel equalization, straightening, and overlay toggle operators. | `run_auto_uv()`, `BETTERTEX_OT_auto_uv`, `BETTERTEX_OT_fix_overlaps`, `BETTERTEX_OT_select_problems`, `BETTERTEX_OT_equalize_texels`, `BETTERTEX_OT_straighten_uv`, `BETTERTEX_OT_toggle_overlay`, `BETTERTEX_OT_refresh_overlay` |
| `texture_ops.py` | Blank Canvas / Texel Grid creation, non-destructive Surface Look node builders, UV-Shape Guide toggle/export, resize, and Ucupaint inspection. | `apply_surface_look()`, `run_auto_texture()`, `prepare_mesh_for_painting()`, `detect_ucupaint_layers()`, `build_uv_guide_image()`, `is_uv_guide_enabled()` |
| `uv_raster.py` | Vectorized NumPy 2D UV template rasterizer (transparent RGBA buffer with island fills, outer borders, and interior edges). | `rasterize_uv_template()` |
| `auto_updater.py` | Standalone background post-release updater + `BetterTexturingPreferences`. | `BETTERTEX_OT_check_updates`, `BetterTexturingPreferences`, `start_auto_updater()`, `stop_auto_updater()`, `is_newer_post_release()` |
| `build.py` | Standalone validator, test runner, and ZIP packager with `--post-version` and `release-meta.json` generation. | `validate_python_files()`, `package_addon()`, `run_tests()` |
