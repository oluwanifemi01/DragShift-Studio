"""The version is written once, in dragshift/__init__.py; everything else must read it."""
import re
from pathlib import Path

from dragshift import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_not_repeated_in_build_files():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    for name in ("DragShift.spec", "installer/DragShift.iss", "installer/version_info.txt",
                 "packaging/linux/build-deb.sh"):
        assert __version__ not in (ROOT / name).read_text(encoding="utf-8"), f"{name} repeats the version"


def test_windows_details_template_has_placeholders():
    text = (ROOT / "installer/version_info.txt").read_text(encoding="utf-8")
    assert text.count("@TUPLE@") == 2 and text.count("@VERSION@") == 2


def test_licenses_are_shipped():
    assert "AFFERO" in (ROOT / "LICENSE").read_text(encoding="utf-8")[:200]
    assert "DragShift contributors" in (ROOT / "LICENSE-MIT").read_text(encoding="utf-8")
    spec = (ROOT / "DragShift.spec").read_text(encoding="utf-8")
    assert all(n in spec for n in ('"LICENSE"', '"LICENSE-MIT"', '"THIRD_PARTY.md"'))
