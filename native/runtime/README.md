# Native runtime payloads

Place redistributable, non-operating-system runtime files under a target folder:

- `runtime/windows-x86_64/`
- `runtime/linux-x86_64/`
- `runtime/macos-aarch64/`

The Complete release includes these files in `bin.zip`. The Compact release records the same required paths in `manifest.json` but omits the files; the Blender launcher fetches only those runtime members from the matching Complete release when they are missing.

Do not place operating-system-owned libraries, GPU drivers, credentials, or user data here. Those remain system prerequisites and must not be copied from a developer machine.
