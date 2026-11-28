from pathlib import Path
import tempfile
import unittest

from scripts.windows_rust_tidy import ASSETS, PATCH, integrate_rust_tidy
from tests.test_windows_extension_services import hunk_preimages


class RustTidyTests(unittest.TestCase):
    def test_install_reapply_conflict_and_revert(self):
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                dest = root / "chrome/browser/ui/helium/tidy"
                dest.parent.mkdir(parents=True)
                (root / "BUILD.gn").touch()
                originals = {}
                for name, data in hunk_preimages(PATCH.read_text()).items():
                    path = root / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    originals[path] = data.replace(b"\n", eol)
                    path.write_bytes(originals[path])
                self.assertEqual(integrate_rust_tidy(root), "READY")
                self.assertFalse(dest.exists())
                self.assertEqual(integrate_rust_tidy(root, apply=True), "APPLIED")
                times = {p: p.stat().st_mtime_ns for p in (*originals, *dest.iterdir())}
                self.assertEqual(integrate_rust_tidy(root, apply=True), "APPLIED")
                self.assertEqual(times, {p: p.stat().st_mtime_ns for p in times})
                self.assertEqual(set(ASSETS), {p.name for p in dest.iterdir()})
                extra = dest / "local.rs"
                extra.touch()
                with self.assertRaisesRegex(ValueError, "differs"):
                    integrate_rust_tidy(root, revert=True)
                self.assertTrue(extra.exists())
                extra.unlink()
                self.assertEqual(integrate_rust_tidy(root, revert=True), "READY")
                self.assertFalse(dest.exists())
                self.assertEqual(originals, {p: p.read_bytes() for p in originals})
