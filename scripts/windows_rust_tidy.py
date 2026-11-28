"""Install the small Rust target into the same prepared source as the sidebar."""
from pathlib import Path
import os
import tempfile

from scripts.apply_windows_arc_workflow import ROOT, integrate

PATCH = ROOT / "patches/windows/rust-tidy-windows.patch"
ASSETS = ("BUILD.gn", "policy.rs", "tidy.rs")


def integrate_rust_tidy(source: Path, *, apply=False, revert=False) -> str:
    source = source.resolve(strict=True)
    dest = source / "chrome/browser/ui/helium/tidy"
    if dest.resolve() != dest or not dest.parent.is_dir():
        raise ValueError("Expected the prepared Arcium UI directory")
    if apply and revert:
        raise ValueError("Choose apply or revert")
    assets = {name: (ROOT / "native/tidy" / name).read_bytes() for name in ASSETS}
    present = dest.exists()
    if present and (not dest.is_dir() or
                    {p.name for p in dest.iterdir()} != set(assets) or
                    any((dest / n).is_symlink() or (dest / n).read_bytes() != data
                        for n, data in assets.items())):
        raise ValueError(f"Local Rust target differs from the candidate: {dest}")
    status = integrate(source, patch=PATCH)
    if revert:
        if not present:
            return integrate(source, patch=PATCH, revert=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            saved = Path(tmp) / "tidy"
            os.rename(dest, saved)
            try:
                return integrate(source, patch=PATCH, revert=True)
            except (OSError, ValueError, RuntimeError):
                os.rename(saved, dest)
                raise
    if not apply:
        return "APPLIED" if present and status == "APPLIED" else "READY"
    if not present:
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            staged = Path(tmp) / "tidy"
            staged.mkdir()
            for name, data in assets.items():
                (staged / name).write_bytes(data)
            staged.rename(dest)
    try:
        return integrate(source, patch=PATCH, apply=True)
    except Exception:
        if not present and all((dest / n).read_bytes() == data for n, data in assets.items()):
            for name in ASSETS:
                (dest / name).unlink()
            dest.rmdir()
        raise
