"""Assemble the finished website in _site/: python -m pipeline.build_site

Needs only the standard library. The company files are derived from
data/members/, so they are built here and not kept in the repository.
"""
import json
import shutil
from pathlib import Path

from . import companies, config
from .store import Store

OUTPUT = config.ROOT / "_site"


def _write(path: Path, payload: dict) -> None:
    text = json.dumps({"schemaVersion": config.SCHEMA_VERSION, **payload},
                      ensure_ascii=False, separators=(",", ":"))
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def build(data_dir: Path = config.DATA_DIR, output: Path = OUTPUT) -> int:
    """Return the number of companies."""
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(config.ROOT / "site", output)
    shutil.copytree(data_dir / "members", output / "data" / "members")
    shutil.copy2(data_dir / "latest.json", output / "data")
    folder = output / "data" / "companies"
    folder.mkdir()
    index, shards = companies.build(Store(data_dir).member_records())
    _write(folder / "index.json", {"companies": index})
    for letter, shard in shards.items():
        _write(folder / f"{letter}.json", shard)
    return len(index)


if __name__ == "__main__":
    print(f"Built {OUTPUT} with {build()} companies")
