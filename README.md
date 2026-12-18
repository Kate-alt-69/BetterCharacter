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

Linux builds use the native GPUI backend and are built on Ubuntu 22.04 (glibc 2.35) as a compatibility baseline. The Linux Complete platform archive includes the non-system X11/xkb runtime libraries and their package copyright notices, with a relative RPATH. The Linux Compact archive omits those sidecars; the launcher fetches only the matching Linux Complete archive when needed.

Linux still requires glibc 2.35 or newer, the ELF loader, a working X11 or Wayland session, and compatible host graphics drivers. glibc, the loader, EGL/OpenGL/Vulkan drivers and other OS graphics components are deliberately not bundled. Windows statically links the MSVC C runtime; macOS uses Apple system frameworks.

## Compact and Complete releases

Every native version has **two GitHub Releases**, with version-matched tags. For version 0.1.0:

- `v0.1.0-compact`
- `v0.1.0-complete`

Each release publishes a small index, one archive per supported platform, and a checksum archive:

- `bin.zip` — small versioned index containing `manifest.json`.
- `bin-windows-x86_64.zip` — Windows x64 executable and its channel-specific payload.
- `bin-linux-x86_64.zip` — Linux x64 executable and its channel-specific payload.
- `bin-macos-aarch64.zip` — macOS Apple Silicon executable and its channel-specific payload.
- `bin.sha.zip` — `SHA256SUMS` for the index, each platform archive, and every file inside those archives.

The Blender extension detects the current OS/CPU and downloads **only that platform's archive**. **Compact** contains that platform's executable but omits its declared sidecar dependencies. When needed, the launcher fetches those exact sidecars from the matching platform archive in the Complete release. **Complete** includes the executable and all runtime files staged for that platform. The other operating systems' binaries are not downloaded.

The Blender extension pins the repository, version and both release tags in `better_character/native_release.json`. On launch it checks the managed install, downloads the index, checksum list and selected platform archive from those exact tags, checks GitHub's advertised asset digest when available, verifies the index/platform archive hashes and every embedded file hash from `bin.sha.zip`, validates the release manifest and platform target, and rejects unsafe archive paths before extraction.

To add a redistributable runtime file, place it under the matching `native/runtime/<target>/` directory. The packaging script includes it in that platform's Complete archive and lists it as a requirement in the matching Compact archive. Do not bundle operating-system libraries, GPU drivers, credentials or user data.

**Packaging note:** Linux Complete bundles the non-system shared libraries collected by CI; Linux Compact downloads them only when needed. Windows statically links the MSVC runtime, and macOS uses Apple system frameworks, so neither currently needs sidecar libraries. Complete does not bundle host OS components such as glibc or graphics drivers.

### Publishing both releases

The **Native GPUI Companion** workflow builds the supported platform binaries on push/PR and validates the actual Compact and Complete archives before publishing is allowed. To publish, run it manually with:

1. A version matching `native/Cargo.toml` and `better_character/native_release.json`.
2. `publish = true`.

The workflow creates both channel releases, each with `bin.zip`, the three platform-specific archives, and `bin.sha.zip`.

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
