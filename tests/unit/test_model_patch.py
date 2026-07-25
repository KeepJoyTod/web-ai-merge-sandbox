"""Behavioral tests for the model patch safety precheck boundary."""

from __future__ import annotations

import unittest

from ai_merge_platform.model.patch import (
    PatchPrecheckError,
    precheck_unified_diff_patch,
)


SAFE_PATCH = """diff --git a/src/value.py b/src/value.py
index 1111111..2222222 100644
--- a/src/value.py
+++ b/src/value.py
@@ -1 +1 @@
-old
+new
"""


class UnifiedDiffPatchPrecheckTests(unittest.TestCase):
    def test_accepts_complete_text_patch_inside_declared_closure(self) -> None:
        result = precheck_unified_diff_patch(SAFE_PATCH, {"src/value.py"})

        self.assertEqual(result.touched_paths, ("src/value.py",))

    def test_rejects_nul_binary_mode_or_submodule_content(self) -> None:
        unsafe_patches = (
            SAFE_PATCH.replace("old", "old\x00"),
            SAFE_PATCH.replace("index 1111111..2222222 100644", "GIT binary patch"),
            SAFE_PATCH.replace("index 1111111..2222222 100644", "old mode 100644"),
            SAFE_PATCH.replace("old", "Subproject commit deadbeef"),
        )

        for patch in unsafe_patches:
            with self.subTest(patch=repr(patch)):
                with self.assertRaises(PatchPrecheckError):
                    precheck_unified_diff_patch(patch, {"src/value.py"})

    def test_rejects_incomplete_or_truncated_diff(self) -> None:
        truncated_patches = (
            "diff --git a/src/value.py b/src/value.py\n",
            SAFE_PATCH.rstrip("\n"),
            SAFE_PATCH.replace("+new", "+new\n+another"),
        )

        for patch in truncated_patches:
            with self.subTest(patch=repr(patch)):
                with self.assertRaises(PatchPrecheckError):
                    precheck_unified_diff_patch(patch, {"src/value.py"})

    def test_rejects_absolute_traversal_and_closure_escape_paths(self) -> None:
        unsafe_patches = (
            SAFE_PATCH.replace("a/src/value.py b/src/value.py", "a//etc/passwd b//etc/passwd"),
            SAFE_PATCH.replace("a/src/value.py b/src/value.py", "a/../secret.txt b/../secret.txt"),
            SAFE_PATCH.replace("a/src/value.py b/src/value.py", "a/src/other.py b/src/other.py"),
        )

        for patch in unsafe_patches:
            with self.subTest(patch=repr(patch)):
                with self.assertRaises(PatchPrecheckError):
                    precheck_unified_diff_patch(patch, {"src/value.py"})

    def test_rejects_rename_or_copy_source_or_target_outside_closure(self) -> None:
        rename = """diff --git a/src/value.py b/src/renamed.py
similarity index 100%
rename from src/value.py
rename to src/renamed.py
"""
        copy = """diff --git a/src/value.py b/src/copied.py
similarity index 100%
copy from src/value.py
copy to src/copied.py
"""

        with self.assertRaises(PatchPrecheckError):
            precheck_unified_diff_patch(rename, {"src/value.py"})
        with self.assertRaises(PatchPrecheckError):
            precheck_unified_diff_patch(copy, {"src/copied.py"})

    def test_accepts_rename_when_both_endpoints_are_in_closure(self) -> None:
        rename = """diff --git a/src/value.py b/src/renamed.py
similarity index 100%
rename from src/value.py
rename to src/renamed.py
"""

        result = precheck_unified_diff_patch(
            rename, {"src/value.py", "src/renamed.py"}
        )

        self.assertEqual(result.touched_paths, ("src/renamed.py", "src/value.py"))

    def test_rejects_content_changing_rename_without_hunks(self) -> None:
        truncated_rename = """diff --git a/src/value.py b/src/renamed.py
similarity index 75%
rename from src/value.py
rename to src/renamed.py
"""

        with self.assertRaises(PatchPrecheckError):
            precheck_unified_diff_patch(
                truncated_rename, {"src/value.py", "src/renamed.py"}
            )


if __name__ == "__main__":
    unittest.main()
