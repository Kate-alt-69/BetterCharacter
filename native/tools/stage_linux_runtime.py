#!/usr/bin/env python3
"""Collect non-OS Linux shared libraries for the Complete runtime payload.

The executable itself is built against Ubuntu 22.04 (glibc 2.35). This stages
application-level X11/xkb/GCC libraries beside the executable and sets a
relative RPATH. glibc, the dynamic loader, and graphics-driver libraries stay
provided by the host operating system.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


SYSTEM_LIB_PATTERNS = (
    re.compile(r"^libc\.so(?:\.|$)"),
    re.compile(r"^libm\.so(?:\.|$)"),
    re.compile(r"^libpthread\.so(?:\.|$)"),
    re.compile(r"^libdl\.so(?:\.|$)"),
    re.compile(r"^librt\.so(?:\.|$)"),
    re.compile(r"^libresolv\.so(?:\.|$)"),
    re.compile(r"^libutil\.so(?:\.|$)"),
    re.compile(r"^libanl\.so(?:\.|$)"),
    re.compile(r"^ld-linux"),
    re.compile(r"^libEGL"),
    re.compile(r"^libGL"),
    re.compile(r"^libvulkan"),
    re.compile(r"^libdrm"),
    re.compile(r"^libgbm"),
)


def is_host_library(soname: str) -> bool:
    return any(pattern.match(soname) for pattern in SYSTEM_LIB_PATTERNS)


def parse_ldd_output(output: str) -> list[tuple[str, Path]]:
    """Return (SONAME, resolved path) pairs from ldd output."""
    libraries: dict[str, Path] = {}
    for line in output.splitlines():
        if "=>" in line:
            left, right = line.split("=>", 1)
            soname = left.strip().split()[0]
            right = right.strip()
            if right.startswith("not found"):
                raise RuntimeError(f"Unresolved Linux dependency: {soname}")
            if not right.startswith("/"):
                continue
            resolved = Path(right.split()[0])
        else:
            # The ELF interpreter line is an OS loader, not an app sidecar.
            match = re.match(r"^\s*(/[^\s]+)", line)
            if not match:
                continue
            resolved = Path(match.group(1))
            soname = resolved.name

        if is_host_library(soname):
            continue
        if not resolved.is_file():
            raise RuntimeError(f"Dependency path does not exist: {resolved}")
        previous = libraries.get(soname)
        if previous is not None and previous.resolve() != resolved.resolve():
            raise RuntimeError(f"Conflicting files resolve to the same SONAME: {soname}")
        libraries[soname] = resolved

    return sorted(libraries.items())


def package_name_for(path: Path) -> str | None:
    candidates = (path, path.resolve())
    for candidate in candidates:
        result = subprocess.run(
            ["dpkg-query", "-S", str(candidate)],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            # dpkg-query returns "package:arch: /path" or "package: /path".
            owner = result.stdout.splitlines()[0].split(": ", 1)[0]
            return owner.split(":", 1)[0]
    return None


def collect(binary: Path, runtime_dir: Path) -> list[str]:
    binary = binary.resolve()
    runtime_dir.mkdir(parents=True, exist_ok=True)
    library_dir = runtime_dir / "lib"
    license_dir = runtime_dir / "licenses"
    library_dir.mkdir(parents=True, exist_ok=True)
    license_dir.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        ["ldd", str(binary)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ldd failed: {result.stderr.strip()}")

    libraries = parse_ldd_output(result.stdout)
    copied: list[str] = []
    packages: set[str] = set()

    for soname, source in libraries:
        destination = library_dir / soname
        shutil.copy2(source, destination, follow_symlinks=True)
        copied.append(soname)

        package = package_name_for(source)
        if package:
            packages.add(package)

    # Include package copyright notices for the redistributed runtime files.
    for package in sorted(packages):
        notice = Path("/usr/share/doc") / package / "copyright"
        if notice.is_file():
            shutil.copy2(notice, license_dir / f"{package}.copyright")

    (runtime_dir / "README.txt").write_text(
        "BetterCharacter Linux runtime sidecars.\n"
        "System glibc (2.35 or newer), the ELF loader, graphics drivers, and "
        "the host display server remain system-provided.\n"
        "See licenses/ for notices associated with bundled shared libraries.\n",
        encoding="utf-8",
    )

    # Validate the intended release layout before mutating the build artifact.
    with tempfile.TemporaryDirectory(prefix="better-character-ldcheck-") as temp:
        root = Path(temp)
        staged_binary = root / "bin" / "linux-x86_64" / binary.name
        staged_binary.parent.mkdir(parents=True)
        shutil.copy2(binary, staged_binary)
        staged_runtime = root / "runtime" / "linux-x86_64"
        shutil.copytree(runtime_dir, staged_runtime, dirs_exist_ok=True)

        rpath = "$ORIGIN/../../runtime/linux-x86_64/lib"
        subprocess.run(["patchelf", "--force-rpath", "--set-rpath", rpath, str(staged_binary)], check=True)
        check = subprocess.run(
            ["ldd", str(staged_binary)],
            check=False,
            capture_output=True,
            text=True,
        )
        if check.returncode != 0 or "not found" in check.stdout:
            raise RuntimeError(
                "Bundled Linux runtime did not resolve in the staged layout:\n"
                + check.stdout
                + check.stderr
            )

        sidecar_names = {path.name for path in library_dir.iterdir() if path.is_file()}
        resolved_sidecars = set()
        for line in check.stdout.splitlines():
            if "=>" not in line:
                continue
            soname, location = line.split("=>", 1)
            soname = soname.strip().split()[0]
            resolved = location.strip().split()[0]
            if soname in sidecar_names:
                resolved_path = Path(resolved).resolve()
                if not resolved_path.is_relative_to((staged_runtime / "lib").resolve()):
                    raise RuntimeError(
                        f"Sidecar {soname} resolved outside the bundled runtime directory: {resolved}"
                    )
                resolved_sidecars.add(soname)

        missing_sidecars = sorted(sidecar_names - resolved_sidecars)
        if missing_sidecars:
            raise RuntimeError(
                "The staged executable did not resolve these bundled sidecars: "
                + ", ".join(missing_sidecars)
            )

    subprocess.run(
        ["patchelf", "--force-rpath", "--set-rpath", "$ORIGIN/../../runtime/linux-x86_64/lib", str(binary)],
        check=True,
    )
    return copied


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--runtime-dir", required=True, type=Path)
    args = parser.parse_args()

    copied = collect(args.binary, args.runtime_dir)
    print(f"Staged {len(copied)} Linux runtime libraries:")
    for name in copied:
        print(f"  {name}")
    print(f"Runtime payload: {args.runtime_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
