from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from tools.stage_linux_runtime import is_host_library, parse_ldd_output


class LinuxRuntimeStagingTests(unittest.TestCase):
    def test_filters_system_libc_loader_and_gpu_stack(self):
        for soname in (
            "libc.so.6",
            "libm.so.6",
            "ld-linux-x86-64.so.2",
            "libEGL.so.1",
            "libGL.so.1",
            "libvulkan.so.1",
            "libdrm.so.2",
        ):
            with self.subTest(soname=soname):
                self.assertTrue(is_host_library(soname))

    def test_keeps_application_level_x11_and_xkb_runtime(self):
        for soname in (
            "libxcb.so.1",
            "libxkbcommon.so.0",
            "libxkbcommon-x11.so.0",
            "libgcc_s.so.1",
        ):
            with self.subTest(soname=soname):
                self.assertFalse(is_host_library(soname))

    def test_parses_transitive_runtime_and_skips_vdso(self):
        output = (
            "linux-vdso.so.1 (0x00007fff0000)\n"
            "libxcb.so.1 => /usr/lib/x86_64-linux-gnu/libxcb.so.1 (0x00007f0000)\n"
            "libxkbcommon.so.0 => /usr/lib/x86_64-linux-gnu/libxkbcommon.so.0 (0x00007f1000)\n"
            "libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x00007f2000)\n"
            "/lib64/ld-linux-x86-64.so.2 (0x00007f3000)\n"
        )
        parsed = parse_ldd_output(output)
        self.assertEqual(
            [name for name, _path in parsed],
            ["libxcb.so.1", "libxkbcommon.so.0"],
        )

    def test_fails_when_a_dependency_is_missing(self):
        with self.assertRaisesRegex(RuntimeError, "Unresolved Linux dependency"):
            parse_ldd_output("libmissing.so.1 => not found\n")


if __name__ == "__main__":
    unittest.main()
