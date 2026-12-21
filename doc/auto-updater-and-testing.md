# Background Auto-Updater & Test Suite

## 1. Background Post-Release Auto-Updater

Both **BetterCharacter** (`better_character/auto_updater.py`) and **BetterTexture-ing** (`BetterTexture-ing/bettertexture_ing/auto_updater.py`) include a non-blocking background auto-updater designed for automatic hotfixes (`0.1.0-0001` → `0.1.0-0002`).

### How It Works
1. **Scheduled Check**: On extension `register()`, `start_auto_updater()` registers a lightweight `bpy.app.timers` callback (first check 6–8 seconds after Blender startup, then repeating every `check_interval_hours`, defaulting to **6 hours**).
2. **Background Thread (Zero UI Freeze)**: Network checks run on a daemon `threading.Thread`, respecting Blender 4.2+'s `bpy.app.online_access` toggle and caching HTTP `ETag` headers + `last_checked` timestamps in Blender's user config directory (`updater_state.json`) to avoid GitHub rate limits.
3. **Version Comparison**: Fetches `https://github.com/Kate-alt-69/BetterCharacter/releases/download/<tag>/release-meta.json` and compares `(base_version, post_version)` against the locally installed metadata (`release_meta.json`, persisted `installed_meta.json`, or `blender_manifest.toml` fallback at post `0001`). Mismatched `addon_id` payloads are rejected.
4. **Integrity Verification**: Downloads the release ZIP into a temporary staging folder, verifies the exact 64-char **SHA-256** digest from `release-meta.json`, and runs `zipfile.ZipFile.testzip()` CRC verification before touching Blender.
5. **Safe Main-Thread Swap**:
   - Schedules `_apply_staged_update_main_thread()` via `bpy.app.timers`.
   - In **BetterCharacter**, gracefully shuts down `core.exe` over IPC first so Windows releases any file lock on the binary.
   - Installs the verified ZIP via `bpy.ops.extensions.package_install_files(..., repo="user_default", enable_on_install=True)`, persists `installed_meta.json`, and cleans up temporary files.

### User Controls
- **Add-on Preferences** (`Edit → Preferences → Add-ons → BetterCharacter / BetterTexture-ing`):
  - `auto_update_enabled` (default `True`): Enable or disable automatic background hotfixes.
  - `check_interval_hours` (default `6.0`, range `0.5..168.0`): Check cadence in hours.
  - **Check Post-Release Updates** button (`better_character.check_updates` / `bettertexture_ing.check_updates`): Forces an immediate uncached check.
- **N-Panel Footer**: Both extensions show `v0.1.0-0001 · <status>` and a compact refresh icon button.

## 2. Test Suite Reference

Run all tests from the repository root:

```bash
# Validate Python syntax, indentation, and version alignment
python build.py validate

# BetterCharacter Python regression suite (27 tests)
python -m unittest discover -s native/tests -v

# BetterTexture-ing unit test suite (9 tests)
python BetterTexture-ing/build.py test

# Native Rust unit tests (requires Rust toolchain)
cargo test --manifest-path native/Cargo.toml --workspace
```

### `native/tests/` (27 Tests)
| Test File | Coverage |
| --- | --- |
| `test_build_script.py` | Host development ZIP packaging, embedded sidecar verification, missing sidecar error handling. |
| `test_cli_contract.py` | `--ui <name>` and `--ui=<name>` argument forms and full `UiMode::ALL` registry contract. |
| `test_native_launcher.py` | Edition pin parsing, Compact on-demand component download/reuse, Complete embedded binary checks, host-only rejection, Nightly isolation, path traversal/duplicate/hash rejection. |
| `test_package_release.py` | Compact & Complete release generation, Nightly debug bundle isolation, Cargo/manifest version sync enforcement, tampered component detection. |
| `test_stage_linux_runtime.py` | `ldd` transitive dependency parsing, vDSO/libc/GPU filtering, X11/XKB retention, missing dependency failure. |

### `BetterTexture-ing/tests/test_better_texturing.py` (9 Tests)
| Test Class | Coverage |
| --- | --- |
| `ScaleCalcTests` | Auto scale tier resolution (`512`, `1024`, `2048`, `4096`) and pixel bleed UV margin calculation. |
| `UVAnalyzerTests` | Clean adjacent quads (0 overlaps), overlapping 2D/3D line emission, inverted/flipped faces, and strict vs. UDIM-safe bounds. |
| `PackagingAndDiskInstallTests` | Standalone ZIP build with `--post-version`, embedded `release_meta.json` + sidecar SHA-256 verification, version-agnostic custom ZIP disk install, and path-traversal rejection. |
| `PostReleaseAndAutoUpdaterTests` | 4-digit post-version formatting, monotonic `(base_version, post_version)` comparison, `addon_id` isolation, and manifest fallback to `0.1.0-0001`. |
| `UVRasterTests` | NumPy 2D UV-Shape template rasterizer (transparent background, translucent island fill, crisp outer border pixels). |
