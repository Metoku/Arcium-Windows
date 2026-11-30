"""Summarize sampled on-CPU stacks exported by PerfView for arcium-shell."""
from collections import Counter
import json
from pathlib import Path
import sys
from xml.etree import ElementTree
from zipfile import ZipFile


def summarize(path):
    with ZipFile(path) as archive:
        xml, = [item for item in archive.namelist() if item.lower().endswith(".xml")]
        with archive.open(xml) as stream:
            source = ElementTree.parse(stream).find(".//StackSource")
    frames = {f.get("ID"): f.text for f in source.findall("Frames/Frame")}
    stacks = {s.get("ID"): (frames[s.get("FrameID")], s.get("CallerID"))
              for s in source.findall("Stacks/Stack")}
    samples = Counter(s.get("StackID") for s in source.findall("Samples/Sample"))
    leaves, inclusive, paths = Counter(), Counter(), Counter()
    for stack, count in samples.items():
        chain = []
        while stack in stacks:
            frame, stack = stacks[stack]
            chain.append(frame)
        if not chain:
            raise ValueError("Sample has no stack")
        leaves[chain[0]] += count
        for frame in set(chain):
            inclusive[frame] += count
        paths[tuple(chain[:12])] += count
    total = sum(samples.values())
    if not total:
        raise ValueError(f"No shell CPU samples in {path.name}")
    return {"trace": path.name, "samples": total, "leaf_frames": leaves.most_common(20),
            "inclusive_frames": inclusive.most_common(25), "leaf_to_root": paths.most_common(12)}


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    files = sorted(directory.glob("*.perfView.xml.zip"))
    if len(files) != 2:
        raise SystemExit(f"Expected two shell captures, found {files}")
    results = [summarize(path) for path in files]
    print(json.dumps(results), flush=True)
    (directory / "summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
