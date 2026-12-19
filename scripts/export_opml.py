#!/usr/bin/env python3
"""Export enabled feeds from feeds.json to a standard OPML 2.0 XML file."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
FEEDS_PATH = ROOT / "feeds.json"
OPML_PATH = ROOT / "feeds.opml"


def build_opml(config: dict) -> ET.ElementTree:
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "Signal Desk - First-Hand English Feeds"
    ET.SubElement(head, "dateCreated").text = dt.datetime.now(dt.timezone.utc).strftime(
        "%a, %d %b %Y %H:%M:%S GMT"
    )

    body = ET.SubElement(opml, "body")
    categories = config.get("categories", [])
    feeds = [f for f in config.get("feeds", []) if f.get("enabled", True)]

    cat_map: dict[str, ET.Element] = {}
    for cat in categories:
        label = cat["label"]
        node = ET.SubElement(body, "outline", {"text": label, "title": label})
        cat_map[cat["id"]] = node

    for feed in feeds:
        cat_id = feed.get("category", "uncategorized")
        parent = cat_map.get(cat_id)
        if parent is None:
            parent = ET.SubElement(body, "outline", {"text": cat_id, "title": cat_id})
            cat_map[cat_id] = parent

        xml_url = feed.get("opml_url") or feed["url"]
        attrs = {
            "type": "rss",
            "text": feed["name"],
            "title": feed["name"],
            "xmlUrl": xml_url,
        }
        if feed.get("site"):
            attrs["htmlUrl"] = feed["site"]
        if feed.get("note"):
            attrs["description"] = feed["note"]
        ET.SubElement(parent, "outline", attrs)

    tree = ET.ElementTree(opml)
    ET.indent(tree, space="  ")
    return tree


def main() -> None:
    config = json.loads(FEEDS_PATH.read_text(encoding="utf-8"))
    tree = build_opml(config)
    tree.write(OPML_PATH, encoding="utf-8", xml_declaration=True)
    count = len(tree.getroot().findall(".//outline[@xmlUrl]"))
    print(f"Exported {count} feeds to {OPML_PATH}")


if __name__ == "__main__":
    main()
