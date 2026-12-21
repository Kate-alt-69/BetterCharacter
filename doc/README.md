# BetterCharacter Documentation

Complete technical and feature documentation for **Kate-alt-69/BetterCharacter** — covering both Blender 4.2+ extensions (**BetterCharacter** and standalone **BetterTexture-ing**), the Rust/GPUI Studio + headless `core` daemon, the IPC protocol, cross-OS build tooling, dynamic post-release GitHub Actions, and the background auto-updater.

## Documentation Index

| Document | Scope |
| --- | --- |
| [`better-character-addon.md`](better-character-addon.md) | BetterCharacter Blender 4.2+ extension: Auto-Rigging workflow, UI panel, floating Stage window, Compact vs. Complete editions, BetterTexture-ing bridge, slotted v0.2 modules, and full module reference. |
| [`bettertexture-ing.md`](bettertexture-ing.md) | Standalone **BetterTexture-ing** extension: Live GPU UV Overlap Lines, Scale-Aware Clean Auto-UV, Blank Canvas Auto-Texture, non-destructive Surface Look presets, 2D Unfolded UV-Shape Guide & PNG export, Ucupaint detection, and module reference. |
| [`native-studio-and-core.md`](native-studio-and-core.md) | Rust workspace (`native/`): GPUI Studio (`better-character`), headless daemon (`core` / `bc-core`), 2D3D/3D software viewport (`bc-engine`), length-prefixed JSON IPC protocol (`bc-ipc`), and CLI contract. |
| [`build-and-releases.md`](build-and-releases.md) | `build.py`, `BetterTexture-ing/build.py`, `native/tools/*`, Compact/Complete/Nightly bundle verification, dynamic `<version>-<post-version>` hotfix branches (`release/v*`, `release/bt-v*`), and GitHub Actions workflows. |
| [`auto-updater-and-testing.md`](auto-updater-and-testing.md) | Background post-release auto-updater internals (ETag caching, SHA-256 verification, `core.exe` shutdown, preferences) and the complete Python/Rust test suite. |

## Repository Map

```text
BetterCharacter/
├── build.py                         # Unified local & CI build script (BetterCharacter + BetterTexture-ing)
├── better_character/                # Main Blender 4.2+ Auto-Rigging extension (id: better_character)
├── BetterTexture-ing/               # Standalone pure-Python + NumPy UV & texturing extension (id: bettertexture_ing)
│   ├── build.py                     # Independent validator, test runner, and ZIP packager
│   ├── bettertexture_ing/           # Extension source package
│   └── tests/                       # Unit tests for UV analysis, scale calc, rasterizer, packager & updater
├── native/                          # Rust Cargo workspace for Studio UI + headless core daemon
│   ├── src/                         # `better-character` GPUI Studio binary
│   ├── crates/
│   │   ├── bc-ipc/                  # Shared wire protocol, data models, and localhost TCP client
│   │   ├── bc-core/                 # Headless BVH, math3d, joint solver, rig spec builder & TCP server
│   │   ├── bc-core-bin/             # Standalone `core` / `core.exe` daemon executable
│   │   └── bc-engine/               # Orbit camera + 2D3D/3D software rasterizer & pointer hit-tester
│   ├── tools/                       # Release packager, verifier, Linux runtime stager & post-release metadata CLI
│   └── tests/                       # 27 Python regression tests for CLI, launcher, packaging & verification
├── .github/workflows/
│   ├── native-release.yml           # 3-OS Studio + Compact/Complete/Nightly + `release/v*` hotfix updates
│   └── better-texturing-release.yml # Standalone BetterTexture-ing CI + `release/bt-v*` hotfix updates
└── doc/                             # Complete project documentation (this folder)
```

## High-Level Architecture

```mermaid
flowchart LR
	subgraph Blender["Blender 4.2+"]
		BC["better_character\n(AutoRig Panel & Bridge)"]
		BT["bettertexture_ing\n(Standalone UV & Texture)"]
		BC -. "optional bridge / dual installer" .-> BT
	end

	subgraph Native["Rust Sidecar (native/)"]
		CORE["core / core.exe\n(bc-core + bc-core-bin)\nHeadless BVH & Solver"]
		UI["better-character\n(GPUI Studio + bc-engine)"]
	end

	BC <-- "Length-prefixed JSON\n127.0.0.1 (bc-ipc)" --> CORE
	UI <-- "Length-prefixed JSON\n127.0.0.1 (bc-ipc)" --> CORE
```

- **Decoupled core daemon**: `core` (`core.exe` on Windows) holds the active mesh, BVH, rig pointers, and solver state in memory over localhost TCP (`127.0.0.1`), allowing Blender and the GPUI Studio window to stay synchronized in sub-millisecond latency without freezing Blender's UI.
- **Standalone BetterTexture-ing**: Lives in `BetterTexture-ing/` with zero Rust dependency (pure Python + Blender's bundled NumPy). It installs and runs completely on its own, and BetterCharacter detects it automatically when both are installed.
- **Dynamic post-releases**: `blender_manifest.toml` stays strict SemVer (`0.1.0`) while internal post-release counters (`0.1.0-0001`, `0.1.0-0002`, ...) update GitHub Releases in-place from `release/v*` and `release/bt-v*` branches for automatic background hotfixes.
