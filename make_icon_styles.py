"""Generate icon-style JSON files that the Excel -> KML wizard can import (Step 6).

The wizard's "Style Presets File (JSON)" section exports a file shaped like this:

    {
      "default": {"icon": "blue-pushpin.png", "color": "#FFFF00", "opacity": 166,
                  "font_size": 1.0, "icon_size": 0.5},
      "categories": {
        "Type::Landmark": {"icon": "monument.png", "color": "#FF3300", "icon_size": 0.8},
        "Type::Park":     {"icon": "park.png", "icon_size": 0.6}
      }
    }

Category keys are "<CategoryHeader>::<Value>", exactly as the wizard shows them.
Only the fields you provide are changed; anything left out keeps the default.

Usage (no third-party packages needed):

    python3 make_icon_styles.py
        -> writes icon_styles.json with the default style and the icon list

    python3 make_icon_styles.py my_styles.json
        -> same, with a custom output name

    python3 make_icon_styles.py styles.json Regioned/1.abarkooh.xlsx Type Status
        -> one starter entry per unique value of each given column, with an icon
           guessed from the value's name (edit the JSON to taste, then import it)
"""

import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ICON_DIR = ROOT / "files"
ICON_SUFFIXES = (".png", ".jpg", ".jpeg")

DEFAULT_STYLE = {
    "icon": "blue-pushpin.png",
    "color": "#FFFF00",
    "opacity": 166,
    "font_size": 1.0,
    "icon_size": 0.5,
}

HELP = (
    "Import this file in Step 6 -> 'Style Presets File (JSON)'. Category keys are "
    "'<CategoryHeader>::<Value>'. Only the fields you provide are changed. "
    "'available_icons' is a reference list only and is ignored on import."
)

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def list_icons():
    if not ICON_DIR.is_dir():
        return []
    return sorted(p.name for p in ICON_DIR.iterdir() if p.suffix.lower() in ICON_SUFFIXES)


def _normalize(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def guess_icon(value, icons, fallback=DEFAULT_STYLE["icon"]):
    """Pick the icon whose file name looks most like the category value."""
    wanted = _normalize(value)
    if not wanted or not icons:
        return fallback

    stems = [(icon, _normalize(Path(icon).stem)) for icon in icons]
    for icon, stem in stems:
        if stem == wanted:
            return icon
    for icon, stem in stems:
        if stem and (stem in wanted or wanted in stem):
            return icon
    return fallback


def _cell_text(cell, shared):
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(f"{NS}t"))
    value = cell.find(f"{NS}v")
    if value is None or value.text is None:
        return ""
    if cell_type == "s":
        try:
            return shared[int(value.text)]
        except (ValueError, IndexError):
            return ""
    return value.text


def read_unique_values(xlsx_path, headers):
    """Return {header: [unique values in first-seen order]} using only the stdlib."""
    values = {header: [] for header in headers}
    with zipfile.ZipFile(xlsx_path) as archive:
        names = archive.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.iter(f"{NS}t"))
                      for item in root.findall(f"{NS}si")]

        sheet = next((n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), None)
        if sheet is None:
            raise ValueError(f"{xlsx_path} has no worksheet")
        root = ET.fromstring(archive.read(sheet))

    rows = []
    for row in root.iter(f"{NS}row"):
        cells = {}
        for cell in row.findall(f"{NS}c"):
            column = "".join(ch for ch in cell.get("r", "") if ch.isalpha())
            cells[column] = _cell_text(cell, shared)
        rows.append(cells)

    if not rows:
        return values

    header_row = rows[0]
    columns = {name.strip(): column for column, name in header_row.items() if name.strip()}
    for header in headers:
        column = columns.get(header)
        if column is None:
            print(f"warning: column '{header}' not found, skipping", file=sys.stderr)
            continue
        for cells in rows[1:]:
            value = (cells.get(column) or "").strip()
            if value and value not in values[header]:
                values[header].append(value)
    return values


def build_style_file(categories, icons):
    return {
        "_help": HELP,
        "default": dict(DEFAULT_STYLE),
        "categories": categories,
        "available_icons": icons,
    }


def main(argv):
    output = Path(argv[1]) if len(argv) > 1 else ROOT / "icon_styles.json"
    icons = list_icons()

    categories = {}
    if len(argv) > 3:
        xlsx_path = Path(argv[2])
        if not xlsx_path.is_absolute():
            xlsx_path = ROOT / xlsx_path
        headers = argv[3:]
        found = read_unique_values(xlsx_path, headers)
        for header, unique_values in found.items():
            for value in unique_values:
                categories[f"{header}::{value}"] = {"icon": guess_icon(value, icons)}

    output.write_text(json.dumps(build_style_file(categories, icons), indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(f"wrote {output} ({len(categories)} category style(s), {len(icons)} icons available)")


if __name__ == "__main__":
    main(sys.argv)
