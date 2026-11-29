"""Replay Arcium's leading 158 port patches over the matching Helium sources."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile

from scripts.check_patch_overlaps import discover_patch_paths, download_original, select_patch_sections
from scripts.check_windows_arc_import_patch import normalize_headers
from scripts.windows_port import ROOT, git, read_series

ENGINE = "158.0.8127.88"
HELIUM = "899843543084fa1511da1cfaae0e1b944daebaca"
WINDOWS = "292ebd0ea2f2963ec5bcc9853cc9e60250b659db"
ARCIUM = "ea530f4818599a12754b77daaea8e593feb0b443"


PINS = "arcium-pins.patch"
PINS_DRAG = "arcium-pins-drag.patch"
PINS_STORAGE = "arcium-pins-storage.patch"
PINS_SESSION = "arcium-pins-session.patch"
PINS_COLLECTIONS = "arcium-pins-collections.patch"
PINS_BUILD = "arcium-pins-build.patch"
PINS_SPACE_TEST_BUILD = "arcium-pins-space-test-build.patch"
PINS_CHECKPOINTS = (PINS_DRAG, PINS_STORAGE, PINS_SESSION, PINS_COLLECTIONS, PINS_BUILD)
# The storage checkpoint wires the model into startup. The full Pins patch
# still needs to port the rest of the service.
PINS_PARTLY_MIGRATED = {
    "chrome/browser/ui/helium/helium_space_service.cc",
}
OLD_LAYOUT = "chrome/browser/ui/views/tabs/common/unpinned_tab_container_view_layout.cc"
VERTICAL_LAYOUT = OLD_LAYOUT.replace("_view_layout.cc", "_view_vertical_layout.cc")


def feature_patches(arcium, through, work):
    personal = []
    ports = ROOT / "patches/chromium-158"
    for original in read_series(arcium / "patches/series"):
        if original.parent.name != "personal":
            continue
        port = ports / original.name
        if original.name == PINS and not port.exists():
            checkpoints = []
            for name in PINS_CHECKPOINTS:
                checkpoint = ports / name
                checkpoints.append(checkpoint)
                if through == name:
                    return personal + checkpoints
            # Keep partial patches in order. The model target extends the GN
            # file modified by the drag checkpoint.
            touched, _ = discover_patch_paths([original])
            covered, _ = discover_patch_paths(checkpoints)
            if OLD_LAYOUT not in touched or VERTICAL_LAYOUT not in covered:
                raise ValueError("Missing Pins vertical layout migration")
            remaining = touched - (covered - PINS_PARTLY_MIGRATED) - {OLD_LAYOUT}
            port = work / PINS
            residual = select_patch_sections(original.read_text(encoding="utf-8"), remaining)
            # Register the Space service tests only when their upstream source is present.
            registration = (ports / PINS_SPACE_TEST_BUILD).read_text(encoding="utf-8")
            port.write_text(residual + registration, encoding="utf-8")
            personal.extend(checkpoints)
        personal.append(port if port.is_file() else original)
        if original.name == through:
            return personal
    raise ValueError(f"Unknown Arcium feature patch: {through}")


def replay(helium, arcium, through, windows=None):
    pins = [(helium, HELIUM), (arcium, ARCIUM)]
    if windows is not None:
        pins.append((windows, WINDOWS))
    for path, revision in pins:
        if git("-C", path, "rev-parse", "HEAD") != revision or git("-C", path, "status", "--porcelain", "--untracked-files=no"):
            raise ValueError(f"Expected a clean checkout of {revision} at {path}")
    if (helium / "chromium_version.txt").read_text().strip() != ENGINE:
        raise ValueError("Helium engine version differs from the candidate")
    upstream = read_series(helium / "patches/series")
    platform = []
    if windows is not None:
        if git("-C", windows, "rev-parse", "HEAD:helium-chromium") != HELIUM:
            raise ValueError("The Windows checkout references a different Helium core")
        platform = read_series(windows / "patches/series")
    with tempfile.TemporaryDirectory(prefix="arcium-158-") as directory:
        work = Path(directory)
        personal = feature_patches(arcium, through, work)
        series = upstream + personal + platform
        targets, _ = discover_patch_paths(personal)
        _, created = discover_patch_paths(series)
        tree = work / "src"
        tree.mkdir()

        def fetch(path):
            download_original(ENGINE, path, tree / path, mirror_first=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(fetch, sorted(targets - created)))
        for patch in series:
            selected = select_patch_sections(patch.read_text(encoding="utf-8"), targets)
            if selected:
                result = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"],
                                        cwd=tree, input=normalize_headers(selected),
                                        text=True, encoding="utf-8", capture_output=True)
                if result.returncode:
                    raise RuntimeError(f"{patch.name}:\n{result.stderr}")
    if through in PINS_CHECKPOINTS:
        count = PINS_CHECKPOINTS.index(through) + 1
        print(f"Replayed {len(personal) - count} Arcium patches plus {count} "
              f"Pins checkpoints through {through} on {ENGINE}")
    else:
        print(f"Replayed Arcium patches through {through} on {ENGINE}")
    if windows is not None:
        platform_targets, _ = discover_patch_paths(platform)
        print(f"Applied Helium Windows patch sections for "
              f"{len(targets & platform_targets)} overlapping source files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--helium", type=Path, required=True)
    parser.add_argument("--arcium", type=Path, required=True)
    parser.add_argument("--windows", type=Path,
                        help="Also check Helium Windows patches on the selected files")
    parser.add_argument("--through", default=PINS_BUILD)
    args = parser.parse_args()
    replay(args.helium.resolve(), args.arcium.resolve(), args.through, args.windows)
