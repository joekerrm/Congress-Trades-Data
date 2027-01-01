"""The installable website: every file it names must exist."""
import json
import re
import struct
import subprocess
import sys

from pipeline import config

SITE = config.ROOT / "site"


def test_manifest_icons_exist_at_their_stated_size():
    manifest = json.loads((SITE / "manifest.json").read_text("utf-8"))
    for icon in manifest["icons"]:
        header = (SITE / icon["src"]).read_bytes()[:24]
        assert "{}x{}".format(*struct.unpack(">II", header[16:24])) == icon["sizes"]
    for shortcut in manifest["shortcuts"]:
        assert (SITE / shortcut["url"].lstrip("/")).is_file()


def test_offline_list_covers_every_page():
    # One missing file would stop the whole service worker from installing.
    listed = set(re.findall(r'"/([\w.-]+)"', re.search(r"SHELL = \[.*?\]", (SITE / "sw.js").read_text("utf-8"), re.S)[0]))
    assert all((SITE / name).is_file() for name in listed)
    pages = {p.name for p in SITE.glob("*.html")}
    assert pages <= listed
    assert all('rel="manifest"' in (SITE / page).read_text("utf-8") for page in pages)


def test_build_needs_only_the_standard_library():
    # The deploy job installs no packages.
    code = ("import sys, pipeline.build_site; "
            "sys.exit(bool({'requests', 'pdfplumber', 'bs4'} & set(sys.modules)))")
    assert subprocess.run([sys.executable, "-c", code], cwd=config.ROOT).returncode == 0
