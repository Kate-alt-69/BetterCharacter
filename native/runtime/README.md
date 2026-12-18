# Native runtime payloads

The Complete release includes redistributable, non-operating-system runtime files in `bin.zip`. Compact lists the same required paths in its manifest but omits them; the Blender launcher fetches those exact members from the matching Complete release when needed.

## Linux

The Linux CI build runs on Ubuntu 22.04 (glibc 2.35) to keep the binary compatible with a broader range of Linux distributions. The workflow runs `native/tools/stage_linux_runtime.py` after linking. It collects non-system libraries reported by `ldd`, copies them to the target artifact under:

```
runtime/linux-x86_64/lib/
runtime/linux-x86_64/licenses/
```

The executable uses a relative RPATH to load those files after installation. The sidecar list includes the X11/xkb libraries and their transitive application dependencies, plus copyright notices from the Ubuntu packages where available.

The host must still provide glibc 2.35 or newer, the ELF loader, an X11 or Wayland session, and compatible graphics drivers. The workflow deliberately does not copy glibc, the dynamic loader, EGL/OpenGL/Vulkan drivers, or other host graphics components.

## Windows and macOS

Windows statically links the MSVC C runtime. macOS uses Apple system frameworks. No extra sidecar libraries are currently staged for either platform; those dependencies are supplied by Windows or macOS itself.

Do not place credentials, user data, or arbitrary files in this directory. If additional redistributable runtime files are introduced, keep them under the matching target folder, include their license notices, and verify their checksums through the release packager.
