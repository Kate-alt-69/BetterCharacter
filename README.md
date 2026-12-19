# BetterCharacter

A Blender 4.2+ Extension for character creation, editing and dynamic auto-rigging.

The Blender extension remains the source of truth for scene data and Blender operations. The optional Rust companion provides a more flexible native interface using GPUI; it is not a separate character editor or a replacement for Blender.

## Current features

- **Character Stage:** Front confirmation, body pointer placement, hand/foot attachment, and rig post-edit workflow.
- **Dynamic Pattern Auto-Rigger:** Canonical space normalization and topology analysis for humanoid, multi-arm, radial and tentacle/tail characters.
- **Semantic pointers:** Root/Anchor, Core, Limb Joint, End-Joint/Tip and Pole/Bend-Direction markers.
- **Volume-centered placement:** BVH entry/exit raycasts, free camera-plane override, recentering and live X symmetry.
- **Modular rig builder:** RootBone, Deform/Controllers bone groups, optional Twist bones, Eye Aim controllers, optional Jaw and automatic heat-weight binding.

## BetterCharacter Studio

The extension can launch the Rust/GPUI Studio companion from the Blender N-panel. One executable contains the UI dispatcher; select a workspace using the --ui argument:

    better-character --ui stage
    better-character --ui painting
    better-character --ui garments
    better-character --ui states
    better-character --ui post-edit
    better-character --list-uis

Both argument forms are accepted:

    better-character --ui stage
    better-character --ui=stage

The current GPUI screen recreates the existing four-stage Character Stage controls and mirrors the Auto-Rigger settings from the Blender N-panel. Painting, Garments and Character States have registered workspace entry points, but their feature screens are not implemented yet.

The center viewport is currently a clearly labelled preview placeholder. The Blender IPC bridge is not implemented yet, so native controls do not modify the selected Blender mesh or rig. The original Blender-native floating Stage window remains available.

### Building Studio and the Blender add-on

Use the stable Rust toolchain and the native system dependencies required by GPUI for the target OS. The root build script can compile and stage the Rust sidecar, then package it with the Blender add-on.

    python build.py                         # local host-only development ZIP (debug sidecar)
    python build.py dev --profile release   # local host-only development ZIP (optimized sidecar)
    python build.py sidecar                # compile/stage only the host Rust sidecar
    python build.py sidecar --profile debug
    python build.py addon --edition complete --artifact-dir artifacts
    python build.py addon --edition compact --artifact-dir artifacts
    python build.py release --artifact-dir artifacts
    python build.py nightly --artifact-dir artifacts
    python build.py validate
    python -m unittest discover -s native/tests -v

**Build command behavior**

- `dev` (the default) builds only the current host's native sidecar and packages `dist/dev/better_character-<version>-dev.zip`. This is a host-only development package, **not** a Complete edition, and is not a GitHub Release.
- `sidecar` compiles only the Rust/GPUI companion and stages it under `dist/.cache/artifacts/native-<platform>/`. Linux builds also stage the required X11/xkb runtime files.
- `addon --edition compact|complete` packages one versioned edition from prebuilt Studio artifacts. Complete packaging requires the Windows x64, Linux x64, and macOS Apple Silicon binaries; it fails rather than silently producing a host-only Complete package.
- `release` packages and verifies `better_character-<version>-compact.zip` and `better_character-<version>-complete.zip`. The CI matrix first compiles Studio on native Windows, Linux, and macOS runners, then Complete embeds all three binaries and their required runtime sidecars. Compact and Complete are published separately from tags `v<version>-compact` and `v<version>-complete`.
- `nightly` packages the latest **debug/unoptimized** sidecars as a separate Nightly add-on. The CI master-push path builds each sidecar fresh with `--force-rust-build`, skips the test suite, and packages one `better_character-nightly.zip` with the Complete file layout. This command consumes the debug artifacts; it does not build the Rust targets itself.
- `--target` accepts a supported Rust target triple for `dev` and `sidecar`; those builds must run on the matching native OS/architecture. A single local `dev` build deliberately creates only a host development package. The multi-platform Complete and Nightly packages are assembled from separate native-runner builds. `--force-rust-build` removes the selected sidecar output before invoking Cargo.

**Nightly is not the stable Complete edition.** It is the latest source update packaged as a development build: `edition = nightly`, `layout = complete`, `profile = debug`, and `tested = false`. It embeds the full add-on scripts, floating Stage module, and all three platform Studio binaries/runtime sidecars, but the Rust binaries are unoptimized and the test suite is deliberately not run. The Blender launcher identifies it as **Nightly** and runs the embedded binary without consulting a stable release tag.

A push to `master` builds the fresh debug sidecars and uploads `better_character-nightly.zip` plus `SHA256SUMS` as the GitHub Actions artifact `bettercharacter-nightly`. This is the latest Nightly download; it is not a GitHub Release, pre-release, tag, or Compact/Complete stable edition. It does not publish or alter the versioned stable releases.

GPUI is pinned to a specific upstream commit in native/Cargo.toml; do not replace that pin with a floating branch without updating and testing the API.

Supported Studio binaries:

| Platform | Rust target |
|---|---|
| Windows x64 | x86_64-pc-windows-msvc |
| Linux x64 | x86_64-unknown-linux-gnu |
| macOS Apple Silicon | aarch64-apple-darwin |

Linux Studio is built on Ubuntu 22.04 (glibc 2.35) as a compatibility baseline. Its release component contains the non-system X11/xkb runtime libraries and their package copyright notices, with a relative RPATH. Linux still requires glibc 2.35 or newer, a working X11 or Wayland session, and compatible host graphics drivers. glibc, the ELF loader, EGL/OpenGL/Vulkan drivers and other OS graphics components are not bundled. Windows statically links the MSVC C runtime; macOS uses Apple system frameworks.

## Compact and Complete add-on editions

These are two different Blender extension packages, not two runtime choices for the same package. Each version has its own GitHub Release:

- `v0.1.0-compact` publishes `better_character-0.1.0-compact.zip`.
- `v0.1.0-complete` publishes `better_character-0.1.0-complete.zip`.

### Compact

Compact is the smaller extension download. It includes the Blender add-on's core Python modules, setup panel, auto-rigging code and release-aware installer, but does not embed the Studio executable or the separate floating Stage window module.

Those components are downloaded only when requested:

- Opening Studio downloads only the binary/runtime bundle for the current OS and CPU.
- Opening Floating Blender Stage downloads void_window.py when that fallback is first used.
- Downloaded files are stored under Blender's user configuration directory, not inside the project or blend file.

Compact does not download the Windows, Linux and macOS binaries together. It fetches only the platform it is running on.

### Complete

Complete is the self-contained extension package. Its ZIP includes:

- Every BetterCharacter Python script, including the floating Blender Stage window module.
- The Studio executable for Windows x64.
- The Studio executable for Linux x64 and its staged runtime sidecars.
- The Studio executable for macOS Apple Silicon.
- Supporting package/runtime files included by the release build.

Complete can open Studio and the floating Blender Stage window without downloading those components after installation. Host-provided system libraries, graphics drivers and other OS components remain host responsibilities.

### Integrity and component delivery

Both packages contain a versioned payload manifest. The Compact manifest pins the Studio and floating-window component assets from the matching Complete release and records SHA-256 hashes for each archive member. The launcher validates the release tag, asset hash, ZIP member list and individual file hashes before installing a downloaded component. The Complete package also verifies the hashes of its bundled addon files and binaries.

The Complete GitHub Release exposes the same Studio and floating-window payloads as separate assets so Compact can install just the component it needs. These separate assets do not make Complete a runtime download-only package: the Complete add-on ZIP itself already contains them all.

### Publishing

The BetterCharacter Add-on Editions workflow builds optimized, tested Studio binaries and verifies the stable Compact and Complete packages on every PR and manual stable build. A push to `master` follows a separate path: it builds fresh, unoptimized debug binaries without running tests, then uploads a distinct **Nightly** ZIP that uses the Complete file layout.

To publish a versioned release, manually dispatch the workflow with a version matching `native/Cargo.toml`, `better_character/blender_manifest.toml` and `better_character/native_release.json`, then set `publish = true`. The workflow creates two separate GitHub Releases from distinct tags:

- `v<version>-compact` — smaller add-on; downloads the current platform's Studio component and floating Stage module on demand.
- `v<version>-complete` — self-contained add-on with every script, all Studio platform binaries and runtime sidecars.

These are versioned stable releases, not Nightlies. Stable Complete is optimized and tested before publishing. Nightly is a separate unoptimized, untested development package using the Complete layout; it is identified as Nightly by its own payload manifest and launcher behavior. It is tied to the latest master source commit and does not create or move release tags.

## Blender installation

1. Download the Compact or Complete ZIP from its matching GitHub Release.
2. In Blender 4.2+: Edit → Preferences → Get Extensions → Install from Disk...
3. Select the downloaded ZIP and enable BetterCharacter.
4. Select a character mesh and open the BetterCharacter N-panel.
5. Choose a Studio workspace and open Studio, or open the floating Blender Stage window.

For local development, run `python build.py dev` (or simply `python build.py`). It produces `better_character-<version>-dev.zip` under `dist/dev/`, with the locally compiled Studio sidecar embedded for the current host. It is intentionally not named Complete because it contains only that host's binary. The stable Complete and Nightly packages contain the Windows, Linux, and macOS binaries. The Nightly Actions artifact is also a development build, but contains debug binaries for all supported platforms. The versioned stable Complete release is a separate optimized and tested package.

## Roadmap

- face_module.py — Facial island/cavity detection and shape-key generation.
- garment_module.py — Garment extraction, accessories, bone sockets and Character States.
- Rust/GPUI — Blender IPC, live mesh viewport, connected pointer editing and additional workspace UIs.

## License

MIT License — see LICENSE.
