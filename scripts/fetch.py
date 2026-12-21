#!/usr/bin/env python3
"""Zero-dependency fetcher for Signal Desk first-hand English RSS/Atom & HN feeds.

Extracts compact snapshots to data/raw/{date}.json AND gitignored full-text +
candidate-image caches to data/cache/{date}.json for 2-stage deep compilation.
Uses Python 3 standard library only.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import email.utils
import gzip
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import ssl
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
FEEDS_PATH = ROOT / "feeds.json"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) SignalDesk/1.0"

BLOCK_TAGS = {
    "p",
    "div",
    "section",
    "article",
    "main",
    "header",
    "footer",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "br",
    "blockquote",
    "tr",
    "pre",
}
DROP_TAGS = {"script", "style", "noscript", "svg", "iframe", "nav", "footer", "aside", "form", "button"}

BAD_IMG_EXTS = (".mp3", ".m4a", ".wav", ".ogg", ".mp4", ".mov", ".webm", ".pdf", ".zip", ".svg", ".ico")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif")
BAD_IMG_KEYWORDS = (
    "avatar",
    "gravatar",
    "logo",
    "icon",
    "favicon",
    "emoji",
    "pixel",
    "tracker",
    "tracking",
    "beacon",
    "1x1",
    "spacer",
    "badge",
    "button",
    "subscribe",
    "sponsor",
    "advert",
    "doubleclick",
    "share",
    "profile-pic",
    "author",
    "substack-app",
)
TINY_SUBSTACK_WIDTHS = ("w_36", "w_48", "w_64", "w_100", "w_144")


class _TextExtractor(HTMLParser):
    def __init__(self, drop_layout: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.drop_layout = drop_layout
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.drop_layout and tag in DROP_TAGS:
            self._skip_depth += 1
            return
        if not self.drop_layout and tag in {"script", "style", "noscript"}:
            self._skip_depth += 1
            return
        if self._skip_depth == 0 and tag in BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.drop_layout and tag in DROP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if not self.drop_layout and tag in {"script", "style", "noscript"}:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth == 0 and tag in BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = html.unescape(raw)
        raw = raw.replace("\xa0", " ")
        lines = []
        for line in raw.splitlines():
            cleaned = re.sub(r"[ \t\r\f\v]+", " ", line).strip()
            if cleaned:
                lines.append(cleaned)
        return "\n".join(lines)


def _parse_dim(raw: str | None) -> int | None:
    if not raw:
        return None
    m = re.search(r"\d+", str(raw))
    return int(m.group(0)) if m else None


def is_good_image_url(
    url: str,
    alt: str = "",
    width: str | None = None,
    height: str | None = None,
) -> bool:
    u = (url or "").strip()
    if not re.match(r"^https?://", u, flags=re.I):
        return False
    low_u = u.lower()
    low_alt = (alt or "").lower()
    path = urllib.parse.urlsplit(low_u).path
    if any(path.endswith(ext) for ext in BAD_IMG_EXTS):
        return False
    if any(kw in low_u for kw in BAD_IMG_KEYWORDS) or any(kw in low_alt for kw in BAD_IMG_KEYWORDS):
        return False
    if any(tok in low_u for tok in TINY_SUBSTACK_WIDTHS):
        return False
    w = _parse_dim(width)
    h = _parse_dim(height)
    if w is not None and 0 < w < 220:
        return False
    if h is not None and 0 < h < 140:
        return False
    return True


class _ImageExtractor(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.article_depth = 0
        self.skip_depth = 0
        self.in_figure = False
        self.in_caption = False
        self.cur_fig_imgs: list[dict] = []
        self.cur_cap_parts: list[str] = []
        self.og_images: list[dict] = []
        self.article_images: list[dict] = []
        self.other_images: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        d = {k.lower(): (v or "") for k, v in attrs}

        if t == "meta":
            prop = d.get("property", "").lower()
            name = d.get("name", "").lower()
            content = d.get("content", "").strip()
            if content and (prop == "og:image" or name == "twitter:image"):
                resolved = urllib.parse.urljoin(self.base_url, content)
                if is_good_image_url(resolved):
                    self.og_images.append({"url": resolved, "alt": "", "caption": ""})
            return

        if t in ("nav", "header", "footer", "aside", "form", "script", "style", "noscript"):
            self.skip_depth += 1
            return

        if t in ("article", "main"):
            self.article_depth += 1

        if t == "figure":
            self.in_figure = True
            self.cur_fig_imgs = []
            self.cur_cap_parts = []
            return

        if t == "figcaption" and self.in_figure:
            self.in_caption = True
            return

        if t == "img" and self.skip_depth == 0:
            src = (
                d.get("src")
                or d.get("data-src")
                or d.get("data-lazy-src")
                or d.get("data-original")
                or ""
            ).strip()
            if not src or src.startswith("data:"):
                return
            resolved = urllib.parse.urljoin(self.base_url, src)
            alt = re.sub(r"\s+", " ", d.get("alt", "")).strip()[:160]
            if not is_good_image_url(resolved, alt=alt, width=d.get("width"), height=d.get("height")):
                return
            entry = {"url": resolved, "alt": alt, "caption": ""}
            if self.in_figure:
                self.cur_fig_imgs.append(entry)
            if self.article_depth > 0:
                self.article_images.append(entry)
            else:
                self.other_images.append(entry)

    def handle_data(self, data: str) -> None:
        if self.in_caption and self.skip_depth == 0:
            self.cur_cap_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("nav", "header", "footer", "aside", "form", "script", "style", "noscript"):
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if t in ("article", "main") and self.article_depth > 0:
            self.article_depth -= 1
        if t == "figcaption":
            self.in_caption = False
            cap = re.sub(r"\s+", " ", "".join(self.cur_cap_parts)).strip()[:200]
            if cap:
                for img in self.cur_fig_imgs:
                    img["caption"] = cap
        if t == "figure":
            self.in_figure = False
            self.cur_fig_imgs = []
            self.cur_cap_parts = []


def extract_images_from_html(
    raw_html: str,
    base_url: str,
    prefer_article: bool = False,
    max_images: int = 8,
) -> list[dict]:
    if not raw_html:
        return []
    parser = _ImageExtractor(base_url=base_url)
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        pass

    ordered: list[dict] = []
    if prefer_article:
        ordered.extend(parser.article_images)
        if len(ordered) < 2:
            ordered.extend(parser.og_images)
        if not ordered:
            ordered.extend(parser.other_images)
    else:
        ordered.extend(parser.article_images)
        ordered.extend(parser.other_images)
        if len(ordered) < 2:
            ordered.extend(parser.og_images)

    deduped: list[dict] = []
    seen: set[str] = set()
    for item in ordered:
        u = item.get("url", "").strip()
        if not u or u in seen:
            continue
        seen.add(u)
        deduped.append(
            {
                "url": u,
                "alt": (item.get("alt") or "").strip(),
                "caption": (item.get("caption") or "").strip(),
            }
        )
        if len(deduped) >= max_images:
            break
    return deduped


def strip_html(raw_html: str, drop_layout: bool = False) -> str:
    if not raw_html:
        return ""
    parser = _TextExtractor(drop_layout=drop_layout)
    try:
        parser.feed(raw_html)
        parser.close()
        return parser.get_text()
    except Exception:
        text = re.sub(r"<[^>]+>", " ", raw_html)
        return re.sub(r"\s+", " ", html.unescape(text)).strip()


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    if ":" in tag:
        return tag.split(":", 1)[1].lower()
    return tag.lower()


def canonical_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urllib.parse.urlsplit(url)
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
    filtered = [
        (k, v)
        for k, v in query_pairs
        if not k.lower().startswith("utm_")
        and k.lower() not in {"ref", "source", "fbclid", "gclid", "mc_cid", "mc_eid"}
    ]
    new_query = urllib.parse.urlencode(filtered)
    path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, new_query, ""))


def parse_timestamp(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    if not raw:
        return None
    iso_candidate = raw.replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(iso_candidate)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=dt.timezone.utc)
    return None


def iso_utc(ts: dt.datetime | None) -> str:
    if ts is None:
        return ""
    return ts.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_get_bytes(url: str, timeout: int = 15) -> tuple[bytes, str]:
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, text/html;q=0.9, */*;q=0.8",
            "Accept-Encoding": "gzip, identity",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        data = resp.read()
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding or data[:2] == b"\x1f\x8b":
            try:
                data = gzip.decompress(data)
            except OSError:
                pass
        charset = resp.headers.get_content_charset() or "utf-8"
        return data, charset


def parse_hn_algolia(feed: dict, data: bytes, now_utc: dt.datetime, limit: int) -> tuple[list[dict], dict[str, dict]]:
    payload = json.loads(data.decode("utf-8", errors="replace"))
    items: list[dict] = []
    cache_entries: dict[str, dict] = {}
    for hit in payload.get("hits", [])[:limit]:
        title = (hit.get("title") or "").strip()
        object_id = str(hit.get("objectID") or "").strip()
        discussion_url = f"https://news.ycombinator.com/item?id={object_id}" if object_id else ""
        url = (hit.get("url") or "").strip() or discussion_url
        if not title or not url:
            continue
        ts = parse_timestamp(hit.get("created_at"))
        age_hours = max(0.0, round((now_utc - ts).total_seconds() / 3600.0, 1)) if ts else None
        points = hit.get("points") or 0
        num_comments = hit.get("num_comments") or 0
        story_text = strip_html(hit.get("story_text") or "")
        excerpt_parts = [f"Hacker News 热度：{points} points · {num_comments} comments"]
        if story_text:
            excerpt_parts.append(story_text)
        full_text = "\n".join(excerpt_parts)
        excerpt = full_text[:3200]
        items.append(
            {
                "feed_id": feed["id"],
                "source": feed["name"],
                "category": feed["category"],
                "title": title,
                "url": url,
                "discussion_url": discussion_url,
                "published": iso_utc(ts),
                "age_hours": age_hours,
                "points": points,
                "num_comments": num_comments,
                "word_count_estimate": len(story_text.split()) if story_text else 0,
                "excerpt": excerpt,
                "images": [],
            }
        )
        cu = canonical_url(url)
        if cu and story_text:
            cache_entries[cu] = {"text": full_text[:28000], "images": []}
    return items, cache_entries


def _find_child_texts(node: ET.Element) -> dict[str, list[ET.Element]]:
    children: dict[str, list[ET.Element]] = {}
    for child in node:
        name = local_name(child.tag)
        children.setdefault(name, []).append(child)
    return children


def _first_text(children: dict[str, list[ET.Element]], keys: tuple[str, ...]) -> str:
    for key in keys:
        for el in children.get(key, []):
            txt = "".join(el.itertext()).strip()
            if txt:
                return txt
    return ""


def _extract_entry_url(children: dict[str, list[ET.Element]]) -> str:
    links = children.get("link", [])
    alternate = ""
    fallback = ""
    for el in links:
        href = (el.attrib.get("href") or "").strip()
        rel = (el.attrib.get("rel") or "alternate").lower()
        txt = "".join(el.itertext()).strip()
        if href:
            if rel == "alternate" and not alternate:
                alternate = href
            elif not fallback:
                fallback = href
        elif txt and not fallback:
            fallback = txt
    if alternate:
        return alternate
    if fallback:
        return fallback
    return _first_text(children, ("guid", "id"))


def _extract_media_images(children: dict[str, list[ET.Element]], base_url: str) -> list[dict]:
    found: list[dict] = []
    for key in ("enclosure", "content", "thumbnail"):
        for el in children.get(key, []):
            tag_raw = el.tag.lower()
            if key == "content" and "media" not in tag_raw:
                continue
            media_url = (el.attrib.get("url") or "").strip()
            if not media_url:
                continue
            mtype = (el.attrib.get("type") or "").lower()
            resolved = urllib.parse.urljoin(base_url, media_url)
            path = urllib.parse.urlsplit(resolved.lower()).path
            is_img_type = mtype.startswith("image/") or any(path.endswith(ext) for ext in IMAGE_EXTS)
            if not is_img_type:
                continue
            if is_good_image_url(
                resolved,
                width=el.attrib.get("width"),
                height=el.attrib.get("height"),
            ):
                found.append({"url": resolved, "alt": "", "caption": ""})
    return found


def parse_rss_or_atom(feed: dict, data: bytes, now_utc: dt.datetime, limit: int) -> tuple[list[dict], dict[str, dict]]:
    text = data.decode("utf-8", errors="replace").lstrip("\ufeff \t\r\n")
    root = ET.fromstring(text)
    entries: list[ET.Element] = []
    for elem in root.iter():
        if local_name(elem.tag) in {"item", "entry"}:
            entries.append(elem)

    items: list[dict] = []
    cache_entries: dict[str, dict] = {}
    for entry in entries[: max(limit * 3, limit)]:
        children = _find_child_texts(entry)
        title = strip_html(_first_text(children, ("title",)))
        url = _extract_entry_url(children)
        if not title or not url:
            continue
        ts_raw = _first_text(children, ("pubdate", "published", "updated", "date"))
        ts = parse_timestamp(ts_raw)
        age_hours = max(0.0, round((now_utc - ts).total_seconds() / 3600.0, 1)) if ts else None

        rich_candidates = []
        for key in ("encoded", "content", "description", "summary"):
            for el in children.get(key, []):
                raw = "".join(el.itertext()).strip()
                if raw:
                    rich_candidates.append(raw)
        best_raw = max(rich_candidates, key=len) if rich_candidates else ""
        cleaned = strip_html(best_raw)
        word_count = len(cleaned.split())
        excerpt = cleaned[:3200]

        media_imgs = _extract_media_images(children, url)
        html_imgs = extract_images_from_html(best_raw, url, prefer_article=False, max_images=10)
        merged_imgs: list[dict] = []
        seen_img: set[str] = set()
        for img in html_imgs + media_imgs:
            u = img.get("url", "").strip()
            if u and u not in seen_img:
                seen_img.add(u)
                merged_imgs.append(img)
            if len(merged_imgs) >= 10:
                break

        items.append(
            {
                "feed_id": feed["id"],
                "source": feed["name"],
                "category": feed["category"],
                "title": title,
                "url": url,
                "discussion_url": "",
                "published": iso_utc(ts),
                "age_hours": age_hours,
                "word_count_estimate": word_count,
                "excerpt": excerpt,
                "images": merged_imgs[:4],
            }
        )
        cu = canonical_url(url)
        if cu:
            cache_entries[cu] = {
                "text": cleaned[:28000],
                "images": merged_imgs[:10],
            }
        if len(items) >= limit:
            break
    return items, cache_entries


def fetch_one_feed(feed: dict, now_utc: dt.datetime, limit: int) -> tuple[dict, list[dict], dict[str, dict], str | None]:
    try:
        data, _charset = http_get_bytes(feed["url"], timeout=15)
        if feed.get("type") == "hn_algolia":
            items, cache_entries = parse_hn_algolia(feed, data, now_utc, limit)
        else:
            items, cache_entries = parse_rss_or_atom(feed, data, now_utc, limit)
        return feed, items, cache_entries, None
    except Exception as exc:
        return feed, [], {}, str(exc)


def fetch_article_bundle(url: str, max_chars: int = 26000, max_images: int = 8) -> dict:
    data, charset = http_get_bytes(url, timeout=15)
    raw_html = data.decode(charset, errors="replace")
    article_match = re.search(r"<article\b[^>]*>(.*?)</article>", raw_html, flags=re.I | re.S)
    main_match = re.search(r"<main\b[^>]*>(.*?)</main>", raw_html, flags=re.I | re.S)
    best_html = raw_html
    if article_match and len(article_match.group(1)) > 800:
        best_html = article_match.group(1)
    elif main_match and len(main_match.group(1)) > 800:
        best_html = main_match.group(1)
    text = strip_html(best_html, drop_layout=True)[:max_chars]
    images = extract_images_from_html(raw_html, url, prefer_article=True, max_images=max_images)
    return {"text": text, "images": images}


def fetch_article_text(url: str, max_chars: int = 12000) -> str:
    return fetch_article_bundle(url, max_chars=max_chars, max_images=0)["text"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch first-hand English RSS/Atom & HN feeds.")
    parser.add_argument("--date", default=dt.date.today().isoformat(), help="Snapshot date (YYYY-MM-DD)")
    parser.add_argument("--days", type=int, default=14, help="Keep items newer than N days (undated kept)")
    parser.add_argument("--limit-per-feed", type=int, default=5, help="Max items kept per feed")
    parser.add_argument("--out", default="", help="Output JSON path (default data/raw/{date}.json)")
    parser.add_argument("--fetch-article", default="", help="Fetch and print clean readable text of one URL")
    parser.add_argument("--max-chars", type=int, default=12000, help="Max chars for --fetch-article")
    args = parser.parse_args()

    if args.fetch_article:
        try:
            text = fetch_article_text(args.fetch_article, max_chars=args.max_chars)
            print(text)
            return
        except Exception as exc:
            print(f"ERROR fetching article {args.fetch_article}: {exc}", file=sys.stderr)
            sys.exit(1)

    config = json.loads(FEEDS_PATH.read_text(encoding="utf-8"))
    enabled_feeds = [f for f in config.get("feeds", []) if f.get("enabled", True)]
    cat_labels = {c["id"]: c["label"] for c in config.get("categories", [])}
    now_utc = dt.datetime.now(dt.timezone.utc)
    max_age_hours = args.days * 24.0

    all_items: list[dict] = []
    cache_articles: dict[str, dict] = {}
    succeeded = 0
    failed = 0
    feed_status: list[dict] = []

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fetch_one_feed, f, now_utc, args.limit_per_feed) for f in enabled_feeds]
        for fut in as_completed(futures):
            feed, items, feed_cache, err = fut.result()
            if err:
                failed += 1
                print(f"[FAIL] {feed['name']}: {err}", file=sys.stderr)
                feed_status.append({"id": feed["id"], "name": feed["name"], "status": "error", "error": err})
            else:
                succeeded += 1
                kept = 0
                for item in items:
                    item["category_label"] = cat_labels.get(item["category"], item["category"])
                    age = item.get("age_hours")
                    if age is None or age <= max_age_hours:
                        all_items.append(item)
                        cu = canonical_url(item["url"])
                        if cu and cu in feed_cache:
                            existing_c = cache_articles.get(cu)
                            new_c = feed_cache[cu]
                            if not existing_c or len(new_c.get("text", "")) > len(existing_c.get("text", "")):
                                cache_articles[cu] = new_c
                            elif len(new_c.get("images", [])) > len(existing_c.get("images", [])):
                                existing_c["images"] = new_c["images"]
                        kept += 1
                print(f"[ OK ] {feed['name']}: {kept}/{len(items)} items kept", file=sys.stderr)
                feed_status.append({"id": feed["id"], "name": feed["name"], "status": "ok", "kept": kept})

    deduped: dict[str, dict] = {}
    for item in all_items:
        key = canonical_url(item["url"])
        if not key:
            continue
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = item
        else:
            existing_score = len(existing.get("excerpt", "")) + (500 if existing.get("discussion_url") else 0)
            new_score = len(item.get("excerpt", "")) + (500 if item.get("discussion_url") else 0)
            if new_score > existing_score:
                if existing.get("discussion_url") and not item.get("discussion_url"):
                    item["discussion_url"] = existing["discussion_url"]
                if not item.get("images") and existing.get("images"):
                    item["images"] = existing["images"]
                deduped[key] = item

    final_items = list(deduped.values())
    final_items.sort(key=lambda x: x.get("published") or "0000", reverse=True)

    out_path = Path(args.out) if args.out else ROOT / "data" / "raw" / f"{args.date}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "date": args.date,
        "fetched_at": iso_utc(now_utc),
        "days_window": args.days,
        "stats": {
            "feeds_total": len(enabled_feeds),
            "feeds_succeeded": succeeded,
            "feeds_failed": failed,
            "items_total": len(final_items),
        },
        "feed_status": sorted(feed_status, key=lambda x: x["name"]),
        "items": final_items,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    cache_path = ROOT / "data" / "cache" / f"{args.date}.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps({"date": args.date, "articles": cache_articles}, ensure_ascii=False),
        encoding="utf-8",
    )

    print(
        f"Done: {succeeded}/{len(enabled_feeds)} feeds succeeded, {failed} failed, "
        f"{len(final_items)} unique items ({len(cache_articles)} cached) -> {out_path}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
