# BetterCharacter (v0.1-beta)

A lightweight, native **Blender 4.2+** character creation & dynamic Auto-Rigging extension with a Dedicated Floating Character Stage Window.

## Features (v0.1-beta)
- **Dedicated Floating Character Stage Window:** Opens a borderless Void 3D Viewport with full **MMB orbit / Shift+MMB pan / Scroll zoom**, Ghost X-Ray toggle (`X`), and clean depth-aware 3D bone preview lines.
- **Dynamic Pattern Auto-Rigger:** Canonical Space normalization + multi-slice Reeb-Graph topology detection (adapts automatically across stylized, chibi, tall, multi-arm, and tentacle/tail meshes—immune to floating origins or non-unit scales).
- **5 Semantic Pointer Types:** Root/Anchor (Gold Diamond), Core/Spine (White), Limb Joint (Cyan L / Orange R / Purple Extra), End-Joint/Tip (Green Ring), and Pole/Bend-Direction Hint (Yellow Chevron).
- **Volume-Centered Placement:** Entry/Exit raycast midpoint dragging keeps pointers dead-center inside the mesh volume (`Shift + Drag` for free camera-plane override, `C` for 6-ray tube recentering, `M` for live X-Mirror symmetry).
- **Modular Rig Builder & Controller Presets:** Dedicated `RootBone`, separated `Deform` / `Controllers` Bone Collections, optional Twist bones, Camera-Rig-style **Eye Aim Look-At** controller, optional Basic Face (Jaw), Automatic Heat Diffusion Weight binding, and atomic `Ctrl+Z` / `Ctrl+Shift+Z` Undo/Redo.

## Installation (Blender 4.2+)
1. Run `python build.py` (or use `better_character_v0.1-beta.zip`).
2. In Blender: **Edit → Preferences → Get Extensions → ▾ → Install from Disk...**
3. Select `dist/better_character_v0.1-beta.zip`.

## Roadmap
- `face_module.py` — Facial Island/Cavity Detection (Eyes, Tongue, Teeth, Brows) + ARKit 52 Shape Keys.
- `garment_module.py` — On-Character Garment Extraction (Jackets, Pants, Hats), Under-Body Masking & Character States.

## License
MIT License — see `LICENSE`.
