# Build System, Packaging & Dynamic Post-Releases

All build, validation, and packaging logic is implemented natively in cross-platform Python (zero `.ps1`, `.bat`, or `.sh` wrapper scripts).

## 1. Root Build Script (`build.py`)

```bash
python build.py [mode] [options]
```

| Mode | What It Does |
| --- | --- |
| `dev` *(default)* | Validates Python, compiles the native host Rust binaries (`better-character` + `core`) in `debug` profile (or `--profile release`), builds a host-only development ZIP (`dist/dev/better_character-<ver>-dev.zip`), and packages `dist/texturing/BetterTexture-ing-<ver>.zip`. |
| `sidecar` | Compiles and stages only the native host Rust binaries into `dist/.cache/artifacts/native-<platform>/` with `build-info.json` and (on Linux) collected non-OS shared libraries. |
| `addon --edition compact\|complete` | Packages a single versioned edition from prebuilt 3-OS artifacts. |
| `release` | In CI (with all 3 OS artifacts present): builds and SHA-256-verifies both `dist/compact/` and `dist/complete/` plus `BetterTexture-ing`. Locally (when only the host OS is present): falls back cleanly to an optimized `--profile release` host build + `BetterTexture-ing`. |
| `nightly` | Packages prebuilt 3-OS `debug` artifacts into `dist/nightly/better_character-nightly.zip` (Complete layout, untested) + `BetterTexture-ing`. |
| `validate` | AST-parses all `better_character/` and `BetterTexture-ing/` Python files, enforces no mixed tab/space indentation, and verifies `Cargo.toml`, `blender_manifest.toml`, and `native_release.json` versions match. |

Supported native Studio targets (each built on its matching OS runner):
- `x86_64-pc-windows-msvc` → `windows-x86_64` (`better-character.exe`, `core.exe`, linked with `+crt-static`)
- `x86_64-unknown-linux-gnu` → `linux-x86_64` (`better-character`, `core` + non-OS shared libs via `stage_linux_runtime.py`)
- `aarch64-apple-darwin` → `macos-aarch64` (`better-character`, `core`)

## 2. Standalone BetterTexture-ing Build Script (`BetterTexture-ing/build.py`)

```bash
python BetterTexture-ing/build.py validate
python BetterTexture-ing/build.py test
python BetterTexture-ing/build.py package --output-dir BetterTexture-ing/dist --post-version 1 --commit <sha>
```

- Embeds `bettertexture_ing/release_meta.json` inside `BetterTexture-ing-<version>.zip`.
- Writes `release-meta.json` (containing the ZIP's exact SHA-256) and `SHA256SUMS` beside the ZIP.
- Keeps `blender_manifest.toml` strictly at base SemVer (`0.1.0`).

## 3. Packaging & Verification Tools (`native/tools/`)

| Script | Responsibility |
| --- | --- |
| `package_release.py` | Builds Compact (`better_character-<ver>-compact.zip`), Complete (`better_character-<ver>-complete.zip`, `studio-<target>.zip`, `stage-window.zip`), Nightly ZIPs, `payload_manifest.json`, and `SHA256SUMS`. |
| `verify_release_bundles.py` | Strict verifier (`verify_release_root`, `verify_nightly_bundle`) validating manifest schema, file sets, path traversal safety, component archive hashes, and `SHA256SUMS`. |
| `stage_linux_runtime.py` | Parses `ldd` output on Linux binaries and stages application-level X11/XKB/Wayland runtime libraries while filtering host libc/loader/GPU stacks. |
| `release_meta.py` | Dynamic `<base_version>-<post_version>` CLI: `next-post --tag <tag> --repo <owner/repo>` queries the live GitHub Release's `release-meta.json` and prints the next 4-digit counter (`0001`, `0002`, ...); `write` emits `release-meta.json` with exact SHA-256 and UTC timestamp. |

## 4. Dynamic Post-Releases & Release Branches (GitHub Actions)

Blender 4.2+ requires strict SemVer (`0.1.0`) in `blender_manifest.toml`, so post-release hotfixes are tracked internally as `<base_version>-<post_version>` (e.g., `0.1.0-0001` → `0.1.0-0002`) via `release-meta.json` attached to each GitHub Release.

### Workflow 1: `.github/workflows/native-release.yml`
- **Triggers**:
  - `push` to `master` → Untested debug **Nightly** build (Actions artifact only; does not touch GitHub Releases).
  - `pull_request` → Full validation, 27 Python regression tests, `cargo fmt --check`, `cargo test`, and release packaging check.
  - `push` to `release/v*` (e.g., `release/v0.1.0`) → Full tested 3-OS release build, auto-increments `post_version` via `release_meta.py next-post`, writes `release-meta.json`, and **updates `v0.1.0-compact` and `v0.1.0-complete` GitHub Releases in-place**.
  - `workflow_dispatch` (`version`, `publish: true|false`) → Manual stable release publish.

### Workflow 2: `.github/workflows/better-texturing-release.yml`
- **Triggers**:
  - `push` to `master` or `pull_request` → Validates Python/manifest, runs unit tests, and uploads `better-texturing-addon` artifact.
  - `push` to `release/bt-v*` (e.g., `release/bt-v0.1.0`) → Validates, runs tests, auto-increments `post_version` via `release_meta.py next-post --tag bt-v0.1.0`, stamps `release_meta.json`, and **updates the `bt-v0.1.0` GitHub Release in-place** with `BetterTexture-ing-0.1.0.zip`, `release-meta.json`, and `SHA256SUMS`.
  - `workflow_dispatch` (`publish: true|false`) → Manual standalone release publish.

### Hotfix Workflow (Day-to-Day)
1. Create a release branch from your tested commit:
   - `git checkout -b release/v0.1.0` (for BetterCharacter) or `git checkout -b release/bt-v0.1.0` (for BetterTexture-ing).
2. Push bug fixes or critical patches to that branch.
3. GitHub Actions automatically tests, builds, increments `0.1.0-0001` → `0.1.0-0002`, and replaces the GitHub Release assets in-place.
4. Users' installed Blender extensions automatically detect `0.1.0-0002` in the background and update themselves.
