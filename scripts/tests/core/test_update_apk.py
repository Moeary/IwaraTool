"""Which release APK the update prompt offers a phone."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "tools"))


class ApkChoiceTests(unittest.TestCase):
    APKS = {
        "IwaraTool-Android-arm64-v8a-v1.3.0.apk": "https://x/arm64",
        "IwaraTool-Android-armeabi-v7a-v1.3.0.apk": "https://x/v7a",
        "IwaraTool-Android-x86_64-v1.3.0.apk": "https://x/x86_64",
        "IwaraTool-Android-universal-v1.3.0.apk": "https://x/universal",
    }

    def test_the_device_abi_first_then_universal(self):
        from app.presentation.updates import apk_for

        self.assertEqual(apk_for(self.APKS, ["arm64-v8a", "armeabi-v7a", "armeabi"]), "https://x/arm64")
        self.assertEqual(apk_for(self.APKS, ["armeabi-v7a", "armeabi"]), "https://x/v7a")
        self.assertEqual(apk_for(self.APKS, ["mips"]), "https://x/universal")
        self.assertEqual(apk_for(self.APKS, []), "https://x/universal")
        self.assertEqual(apk_for({}, ["arm64-v8a"]), "")

    def test_x86_64_devices_find_the_amd64_apk(self):
        from app.presentation.updates import apk_for

        apks = {"IwaraTool-Android-amd64-v1.4.1.apk": "https://x/amd64",
                "IwaraTool-Android-universal-v1.4.1.apk": "https://x/universal"}
        self.assertEqual(apk_for(apks, ["x86_64", "x86"]), "https://x/amd64")
        self.assertEqual(apk_for(self.APKS, ["x86_64"]), "https://x/x86_64")  # releases before v1.4.1

    def test_build_names_each_apk_by_its_abi(self):
        import build

        self.assertEqual(build.apk_abi(Path("app-arm64-v8a-release.apk")), "arm64-v8a")
        self.assertEqual(build.apk_abi(Path("app-armeabi-v7a-release.apk")), "armeabi-v7a")
        self.assertEqual(build.apk_abi(Path("app-x86_64-release.apk")), "x86_64")
        self.assertEqual(build.apk_abi(Path("app-release.apk")), "universal")
        self.assertEqual(build.ANDROID_ABI_LABELS[build.apk_abi(Path("app-x86_64-release.apk"))], "amd64")

    def test_linux_links_against_the_systems_libraries_first(self):
        import linux_link

        env = linux_link.environment({"LDFLAGS": "-Wl,-z,now", "HOME": "/h"}, "x86_64")
        self.assertEqual(env["LDFLAGS"], "-Wl,-z,now -Wl,-rpath-link,/usr/lib/x86_64-linux-gnu")
        self.assertEqual(env["HOME"], "/h")
        self.assertEqual(linux_link.environment({}, "aarch64")["LDFLAGS"],
                         "-Wl,-rpath-link,/usr/lib/aarch64-linux-gnu")

    def test_x86_64_is_amd64_on_every_platform(self):
        import build

        for machine, label in (("AMD64", "amd64"), ("x86_64", "amd64"), ("arm64", "arm64"), ("aarch64", "arm64")):
            self.assertEqual(build.arch_label(machine), label)


if __name__ == "__main__":
    unittest.main()
