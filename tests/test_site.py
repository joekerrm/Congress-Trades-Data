"""The installable website: every file it names must exist."""
import json
import re
import struct
import subprocess
import sys

from pipeline import config
from pipeline.build_site import _version_files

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


def test_a_changed_script_gets_a_new_address(tmp_path):
    # Browsers keep app.js for 30 days, so an old one would otherwise run on a new page.
    def address(script):
        (tmp_path / "index.html").write_text('<script src="app.js" defer></script>', "utf-8")
        for name, text in {"app.js": script, "style.css": "", "icon.svg": "", "apple-touch-icon.png": ""}.items():
            (tmp_path / name).write_text(text, "utf-8")
        _version_files(tmp_path)
        return re.search(r'src="(app\.js\?v=\w{8})"', (tmp_path / "index.html").read_text("utf-8"))[1]
    assert address("one") == address("one") != address("two")
    for page in SITE.glob("*.html"):
        assert 'src="app.js"' in page.read_text("utf-8") or "<script" not in page.read_text("utf-8")


def test_build_needs_only_the_standard_library():
    # The deploy job installs no packages.
    code = ("import sys, pipeline.build_site; "
            "sys.exit(bool({'requests', 'pdfplumber', 'bs4'} & set(sys.modules)))")
    assert subprocess.run([sys.executable, "-c", code], cwd=config.ROOT).returncode == 0
