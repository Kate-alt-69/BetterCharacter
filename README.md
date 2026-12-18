# BetterCharacter

A Blender 4.2+ Extension for character creation, editing and dynamic auto-rigging.

The Blender extension remains the source of truth for scene data and Blender operations. The optional Rust companion provides a more flexible native interface using GPUI; it is not a separate character editor or a replacement for Blender.

## Current features

- **Character Stage:** Front confirmation, body pointer placement, hand/foot attachment, and rig post-edit workflow.
- **Dynamic Pattern Auto-Rigger:** Canonical space normalization and topology analysis for humanoid, multi-arm, radial and tentacle/tail characters.
- **Semantic pointers:** Root/Anchor, Core, Limb Joint, End-Joint/Tip and Pole/Bend-Direction markers.
- **Volume-centered placement:** BVH entry/exit raycasts, free camera-plane override, recentering and live X symmetry.
- **Modular rig builder:** RootBone, Deform/Controllers bone groups, optional Twist bones, Eye Aim controllers, optional Jaw and automatic heat-weight binding.

## Native GPUI companion

The extension can launch the Rust/GPUI companion from the Blender N-panel. One executable contains the UI dispatcher; choose the UI using the `--ui` argument:

```sh
better-character --ui stage
better-character --ui painting
better-character --ui garments
better-character --ui states
better-character --ui post-edit
better-character --list-uis
```

The default UI is `stage`. Both argument forms are accepted:

```sh
better-character --ui stage
better-character --ui=stage
```

### Native UI status

The current GPUI screen recreates the existing four-stage Character Stage controls and mirrors the Auto-Rigger settings from the Blender N-panel. Painting, Garments and Character States have registered workspace entry points, but their feature screens are not implemented yet.

The center viewport is currently a clearly labelled preview placeholder. The Blender IPC bridge is the next integration task; until that is complete, native buttons update the UI state and report that Blender operations are queued, but they do not edit the actual mesh or rig. The original Blender-native Character Stage remains available as a fallback.

### Building the native companion

Use the latest stable Rust toolchain and the native system dependencies required by GPUI for the target OS.

```sh
cargo run --manifest-path native/Cargo.toml -- --ui stage
cargo test --manifest-path native/Cargo.toml
python -m unittest discover -s native/tests -v
```

GPUI is pinned to a specific upstream commit in `native/Cargo.toml`; do not replace that pin with a floating branch without updating and testing the API.

The release build currently targets:

| Platform | Target |
|---|---|
| Windows x64 | `x86_64-pc-windows-msvc` |
| Linux x64 | `x86_64-unknown-linux-gnu` |
| macOS Apple Silicon | `aarch64-apple-darwin` |

Linux builds use the native GPUI backend and are built on Ubuntu 22.04 (glibc 2.35) as a compatibility baseline. The workflow collects non-system X11/xkb runtime libraries and their package copyright notices into the Complete bundle and sets a relative RPATH. Compact downloads those exact sidecars from the matching Complete release.

Linux still requires glibc 2.35 or newer, the ELF loader, a working X11 or Wayland session, and compatible host graphics drivers. glibc, the loader, EGL/OpenGL/Vulkan drivers and other OS graphics components are deliberately not bundled. Windows statically links the MSVC C runtime; macOS uses Apple system frameworks.

## Compact and Complete releases

Every native version has **two GitHub Releases**, with version-matched tags. For version 0.1.0:

- `v0.1.0-compact`
- `v0.1.0-complete`

Each release contains exactly these required bundle assets:

- `bin.zip` — executable(s), release manifest and, for Complete, staged runtime files.
- `bin.sha.zip` — a ZIP containing `SHA256SUMS` for the full `bin.zip` archive and every file inside it.

**Compact** carries the native executable but omits files declared as runtime dependencies. If its manifest declares any, the launcher downloads only those files from the matching Complete release. **Complete** carries the executable and all runtime files staged under `native/runtime/<target>/`.

The Blender extension pins the repository, version and both release tags in `better_character/native_release.json`. On launch it checks the managed install, downloads missing assets from those exact tags, checks GitHub's advertised asset digest when available, verifies the `bin.zip` SHA-256 and every embedded file hash from `bin.sha.zip`, validates the release manifest and platform target, and rejects unsafe archive paths before extraction.

To add a redistributable runtime file, place it under the matching `native/runtime/<target>/` directory. The packaging script includes it in Complete and lists it as a requirement in Compact. Do not bundle operating-system libraries, GPU drivers, credentials or user data.

**Packaging note:** Linux Complete bundles the non-system shared libraries collected by CI; Compact downloads them only when needed. Windows and macOS currently need no additional sidecar files. Complete does not bundle host OS components such as glibc or graphics drivers.

### Publishing both releases

The **Native GPUI Companion** workflow builds the supported platform binaries on push/PR. To publish, run it manually with:

1. A version matching `native/Cargo.toml` and `better_character/native_release.json`.
2. `publish = true`.

The workflow creates both channel releases and uploads `bin.zip` and `bin.sha.zip` to each.

## Blender installation

1. Run `python build.py` (or use the published extension ZIP).
2. In Blender 4.2+: **Edit → Preferences → Get Extensions → ▾ → Install from Disk...**
3. Select the BetterCharacter extension ZIP and enable it.
4. Select a character mesh, choose Compact or Complete, select a workspace in the BetterCharacter N-panel, then open Native UI. The Character Stage opens by default.

The native companion is installed on demand into Blender's user configuration area. It is not copied into the project folder or the .blend file.

## Roadmap

- `face_module.py` — Facial island/cavity detection and shape-key generation.
- `garment_module.py` — Garment extraction, accessories, bone sockets and Character States.
- Rust/GPUI — Blender IPC, live mesh viewport, connected pointer editing and additional workspace UIs.

## License

MIT License — see `LICENSE`.
