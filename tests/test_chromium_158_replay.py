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
            service = "chrome/browser/ui/helium/helium_space_service.cc"
            ui_build = "chrome/browser/ui/BUILD.gn"
            original.write_text(change(ui_build, "obsolete build rules") +
                                change(shared, "obsolete drag") +
                                change(replay.OLD_LAYOUT, "obsolete layout") +
                                change(pending, "upstream restore") +
                                change(service, "full service"))
            drag = ports / replay.PINS_DRAG
            drag.write_text(change(shared, "ported drag") +
                            change(replay.VERTICAL_LAYOUT, "ported layout"))
            model = ports / replay.PINS_STORAGE
            model.write_text(change("chrome/model.cc", "ported model") +
                             change(service, "storage startup"))
            session = ports / replay.PINS_SESSION
            session.write_text(change("chrome/session.cc", "ported session"))
            collections = ports / replay.PINS_COLLECTIONS
            collections.write_text(change("chrome/collections.cc", "ported collections"))
            build = ports / replay.PINS_BUILD
            build.write_text(change(ui_build, "ported build rules"))
            registration = change(ui_build, "register Space service tests")
            (ports / replay.PINS_SPACE_TEST_BUILD).write_text(registration)
            with patch.object(replay, "ROOT", root):
                self.assertEqual(replay.feature_patches(upstream, replay.PINS_DRAG, root),
                                 [first, drag])
                self.assertEqual(replay.feature_patches(upstream, replay.PINS_STORAGE, root),
                                 [first, drag, model])
                self.assertEqual(replay.feature_patches(upstream, replay.PINS_SESSION, root),
                                 [first, drag, model, session])
                self.assertEqual(replay.feature_patches(upstream, replay.PINS_COLLECTIONS, root),
                                 [first, drag, model, session, collections])
                self.assertEqual(replay.feature_patches(upstream, replay.PINS_BUILD, root),
                                 [first, drag, model, session, collections, build])
                *checkpoints, full = replay.feature_patches(upstream, replay.PINS, root)
            self.assertEqual(checkpoints, [first, drag, model, session, collections, build])
            self.assertEqual(full.read_text(), change(pending, "upstream restore") +
                             change(service, "full service") + registration)
