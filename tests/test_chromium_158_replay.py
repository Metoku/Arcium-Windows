from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import replay_chromium_158 as replay


def change(path, line):
    return f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+{line}\n"


class PinsReplayTest(unittest.TestCase):
    def test_partial_checkpoint_and_full_feature_have_distinct_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            upstream = root / "arcium"
            features = upstream / "patches/personal"
            ports = root / "patches/chromium-158"
            features.mkdir(parents=True)
            ports.mkdir(parents=True)
            first = features / "arcium-spaces.patch"
            first.write_text(change("chrome/spaces.cc", "spaces"))
            (features.parent / "series").write_text(
                f"personal/{first.name}\npersonal/{replay.PINS}\n")
            original = features / replay.PINS
            shared = "chrome/drag.cc"
            pending = "chrome/restore.cc"
            original.write_text(change(shared, "obsolete drag") +
                                change(replay.OLD_LAYOUT, "obsolete layout") +
                                change(pending, "upstream restore"))
            drag = ports / replay.PINS_DRAG
            drag.write_text(change(shared, "ported drag") +
                            change(replay.VERTICAL_LAYOUT, "ported layout"))
            with patch.object(replay, "ROOT", root):
                self.assertEqual(replay.feature_patches(upstream, replay.PINS_DRAG, root),
                                 [first, drag])
                before, full = replay.feature_patches(upstream, replay.PINS, root)
            self.assertEqual(before, first)
            self.assertEqual(full.read_text(), drag.read_text() + change(pending, "upstream restore"))
