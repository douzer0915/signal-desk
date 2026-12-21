#!/usr/bin/env python3
"""Model-agnostic 2-stage OpenAI-compatible summarizer for Signal Desk.

Stage 1: Curate L1 briefings (with live stub enrichment) + select L2 deep-read picks.
Stage 2: In parallel, load FULL article text (cache or live fetch up to 26,000 chars) +
         verified candidate images and compile each L2 essay into a rich 2,200-4,200
         Chinese-character deep read with inline editorial charts/images.

Configure LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL via environment variables or .env.
Optional: LLM_MAX_TOKENS, LLM_REASONING_EFFORT.
Uses Python 3 standard library only.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import os
from pathlib import Path
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from fetch import fetch_article_bundle  # noqa: E402

PROMPT_PATH = ROOT / "prompt.md"
DIGESTS_DIR = ROOT / "data" / "digests"
CACHE_DIR = ROOT / "data" / "cache"
ENV_PATH = ROOT / ".env"

_USAGE_LOCK = threading.Lock()
_USAGE_TOTAL = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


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


def load_recent_digest_urls(digests_dir: Path, exclude_date: str) -> set[str]:
    seen: set[str] = set()
    if not digests_dir.exists():
        return seen
    for path in sorted(digests_dir.glob("*.json")):
        if path.stem == exclude_date:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("date") == exclude_date:
            continue
        for bucket in ("l1_briefing", "l2_deep_reads"):
            for item in data.get(bucket, []) or []:
                if isinstance(item, dict):
                    cu = canonical_url(item.get("url", ""))
                    if cu:
                        seen.add(cu)
    return seen


def load_cache(cache_path: Path) -> dict[str, dict]:
    if not cache_path.exists():
        return {}
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        articles = payload.get("articles", {})
        return articles if isinstance(articles, dict) else {}
    except Exception as exc:
        print(f"[WARN] Failed to read cache {cache_path}: {exc}", file=sys.stderr)
        return {}


def _merge_images(primary: list[dict], secondary: list[dict], limit: int = 8) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for src_list in (primary, secondary):
        for img in src_list or []:
            if isinstance(img, str):
                u = img.strip()
                entry = {"url": u, "alt": "", "caption": ""}
            elif isinstance(img, dict):
                u = str(img.get("url") or "").strip()
                entry = {
                    "url": u,
                    "alt": str(img.get("alt") or "").strip(),
                    "caption": str(img.get("caption") or "").strip(),
                }
            else:
                continue
            if not u or not re.match(r"^https?://", u, flags=re.I) or u in seen:
                continue
            seen.add(u)
            merged.append(entry)
            if len(merged) >= limit:
                return merged
    return merged


def _build_candidates_raw(raw: dict, seen_digest_urls: set[str]) -> tuple[list[dict], list[dict]]:
    items = raw.get("items", [])
    by_cat: dict[str, list[dict]] = {}
    for item in items:
        by_cat.setdefault(item.get("category", "other"), []).append(item)

    def fresh_pool(cat_id: str) -> list[dict]:
        cat_items = by_cat.get(cat_id, [])
        if not seen_digest_urls:
            return cat_items
        filtered = [it for it in cat_items if canonical_url(it.get("url", "")) not in seen_digest_urls]
        return filtered if filtered else cat_items

    l1_quotas = [
        ("ai_engineering", 10),
        ("indie_business", 9),
        ("macro_wealth", 9),
        ("humanities", 4),
    ]
    l1_pool: list[dict] = []
    l1_seen: set[str] = set()
    for cat_id, quota in l1_quotas:
        cat_items = sorted(
            fresh_pool(cat_id),
            key=lambda x: (
                0 if (x.get("age_hours") is not None and x["age_hours"] <= 72) else 1,
                -(x.get("points") or 0),
                x.get("age_hours") if x.get("age_hours") is not None else 9999,
            ),
        )
        for item in cat_items[:quota]:
            if item["url"] not in l1_seen:
                l1_pool.append(item)
                l1_seen.add(item["url"])

    l2_quotas = [
        ("indie_business", 5),
        ("macro_wealth", 5),
        ("ai_engineering", 4),
        ("humanities", 4),
    ]
    l2_pool: list[dict] = []
    seen_urls: set[str] = set()
    for cat_id, quota in l2_quotas:
        ranked = sorted(
            fresh_pool(cat_id),
            key=lambda x: (-(x.get("word_count_estimate") or 0), x.get("age_hours") or 9999),
        )
        for item in ranked[:quota]:
            if item["url"] not in seen_urls:
                l2_pool.append(item)
                seen_urls.add(item["url"])

    return l1_pool, l2_pool


def enrich_l1_stubs(
    l1_pool: list[dict],
    cache_articles: dict[str, dict],
    image_whitelist: dict[str, set[str]],
    max_fetch: int = 12,
) -> int:
    """Live-fetch concise text + candidate images for stub-only L1 entries."""
    stubs: list[dict] = []
    for it in l1_pool:
        cu = canonical_url(it.get("url", ""))
        cached_text = (cache_articles.get(cu) or {}).get("text", "")
        best_len = max(len(cached_text), len(it.get("excerpt", "")))
        if best_len < 700 and cu and re.match(r"^https?://", it.get("url", ""), flags=re.I):
            stubs.append(it)
        if len(stubs) >= max_fetch:
            break

    if not stubs:
        return 0

    def _fetch(it: dict) -> tuple[str, dict | None]:
        try:
            bundle = fetch_article_bundle(it["url"], max_chars=2400, max_images=4)
            return canonical_url(it["url"]), bundle
        except Exception as exc:
            print(f"[WARN] L1 stub fetch skipped ({it.get('source')}): {str(exc)[:100]}", file=sys.stderr)
            return canonical_url(it["url"]), None

    enriched = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_fetch, it) for it in stubs]
        for fut in as_completed(futs):
            cu, bundle = fut.result()
            if not bundle:
                continue
            existing = cache_articles.get(cu) or {"text": "", "images": []}
            new_text = bundle.get("text") or ""
            new_imgs = bundle.get("images") or []
            if len(new_text) > len(existing.get("text", "")):
                existing["text"] = new_text
                enriched += 1
            existing["images"] = _merge_images(existing.get("images", []), new_imgs, limit=6)
            cache_articles[cu] = existing
            for img in existing["images"]:
                image_whitelist.setdefault(cu, set()).add(img["url"])
    return enriched


def build_stage1_payload(
    date_str: str,
    l1_pool: list[dict],
    l2_pool: list[dict],
    cache_articles: dict[str, dict],
) -> dict:
    def compact_l1(it: dict) -> dict:
        cu = canonical_url(it.get("url", ""))
        cached = cache_articles.get(cu) or {}
        text = cached.get("text") or it.get("excerpt") or ""
        imgs = _merge_images(cached.get("images", []), it.get("images", []), limit=3)
        return {
            "category": it.get("category", ""),
            "category_label": it.get("category_label", ""),
            "source": it.get("source", ""),
            "title": it.get("title", ""),
            "url": it.get("url", ""),
            "discussion_url": it.get("discussion_url", ""),
            "published": (it.get("published") or "")[:10],
            "word_count_estimate": it.get("word_count_estimate", 0),
            "excerpt": text[:2000],
            "images": imgs,
        }

    def compact_l2(it: dict) -> dict:
        cu = canonical_url(it.get("url", ""))
        cached = cache_articles.get(cu) or {}
        text = cached.get("text") or it.get("excerpt") or ""
        imgs = _merge_images(cached.get("images", []), it.get("images", []), limit=4)
        return {
            "category": it.get("category", ""),
            "category_label": it.get("category_label", ""),
            "source": it.get("source", ""),
            "title": it.get("title", ""),
            "url": it.get("url", ""),
            "published": (it.get("published") or "")[:10],
            "word_count_estimate": it.get("word_count_estimate", 0),
            "cached_text_chars": len(text),
            "candidate_image_count": len(imgs),
            "excerpt": text[:1600],
        }

    return {
        "date": date_str,
        "l1_candidates": [compact_l1(x) for x in l1_pool],
        "l2_candidates": [compact_l2(x) for x in l2_pool],
    }


def extract_json(text: str) -> dict:
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.S)
    if fenced:
        cleaned = fenced.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _post_chat_completions(
    endpoint: str,
    api_key: str,
    body: dict,
    ctx: ssl.SSLContext,
) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "SignalDesk/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=300, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_max_tokens(base_url: str, model: str) -> int:
    raw_val = os.environ.get("LLM_MAX_TOKENS", "").strip()
    if raw_val:
        try:
            parsed = int(raw_val)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    m = model.lower()
    if (
        "gemini" in m
        or "generativelanguage.googleapis.com" in base_url.lower()
        or "deepseek-v4" in m
        or "deepseek-flash" in m
        or "deepseek-reasoner" in m
    ):
        return 32768
    return 8192


def resolve_reasoning_effort(model: str) -> str:
    raw_val = os.environ.get("LLM_REASONING_EFFORT", "").strip().lower()
    if raw_val in {"none", "off", "default"}:
        return ""
    if raw_val:
        return raw_val
    if "gemini-4-carbon" in model.lower():
        return "high"
    return ""


def call_chat_completions(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    label: str = "LLM",
) -> str:
    endpoint = base_url.rstrip("/") + "/chat/completions"
    max_tokens = resolve_max_tokens(base_url, model)
    reasoning_effort = resolve_reasoning_effort(model)

    ctx = ssl.create_default_context()
    use_response_format = True
    use_reasoning_effort = bool(reasoning_effort)
    transient_retries_left = 1

    while True:
        body: dict = {
            "model": model,
            "temperature": 0.3,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if use_response_format:
            body["response_format"] = {"type": "json_object"}
        if use_reasoning_effort:
            body["reasoning_effort"] = reasoning_effort

        try:
            payload = _post_chat_completions(endpoint, api_key, body, ctx)
            usage = payload.get("usage")
            if isinstance(usage, dict):
                pt = int(usage.get("prompt_tokens") or 0)
                ct = int(usage.get("completion_tokens") or 0)
                tt = int(usage.get("total_tokens") or (pt + ct))
                with _USAGE_LOCK:
                    _USAGE_TOTAL["calls"] += 1
                    _USAGE_TOTAL["prompt_tokens"] += pt
                    _USAGE_TOTAL["completion_tokens"] += ct
                    _USAGE_TOTAL["total_tokens"] += tt
                print(
                    f"[INFO] [{label}] Token usage: prompt={pt}, completion={ct}, total={tt}",
                    file=sys.stderr,
                )
            return payload["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            if exc.code in (400, 422):
                if use_response_format:
                    print(
                        f"[WARN] [{label}] HTTP {exc.code} with response_format=json_object; retrying without it.",
                        file=sys.stderr,
                    )
                    use_response_format = False
                    continue
                if use_reasoning_effort:
                    print(
                        f"[WARN] [{label}] HTTP {exc.code} with reasoning_effort={reasoning_effort}; retrying without it.",
                        file=sys.stderr,
                    )
                    use_reasoning_effort = False
                    continue
            if transient_retries_left > 0 and (exc.code == 429 or exc.code >= 500):
                print(
                    f"[WARN] [{label}] Transient HTTP {exc.code} from {endpoint}; retrying in 5s.",
                    file=sys.stderr,
                )
                transient_retries_left -= 1
                time.sleep(5)
                continue
            raise RuntimeError(f"[{label}] HTTP {exc.code} from {endpoint}: {err_body[:600]}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if transient_retries_left > 0:
                print(
                    f"[WARN] [{label}] Transient network error ({exc}); retrying in 5s.",
                    file=sys.stderr,
                )
                transient_retries_left -= 1
                time.sleep(5)
                continue
            raise


def call_and_parse_json(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    label: str,
) -> dict:
    for attempt in range(2):
        content = call_chat_completions(base_url, api_key, model, system_prompt, user_prompt, label=label)
        try:
            return extract_json(content)
        except json.JSONDecodeError as exc:
            if attempt == 0:
                print(f"[WARN] [{label}] Failed to parse model JSON ({exc}); retrying in 5s.", file=sys.stderr)
                time.sleep(5)
                continue
            raise
    raise RuntimeError(f"[{label}] Unexpected retry termination")


def _normalize_rating(value: object) -> float:
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 4.0
    if not (num == num):
        return 4.0
    rounded = round(num * 2.0) / 2.0
    return max(0.5, min(5.0, rounded))


def _normalize_image_obj(obj: object, allowed_urls: set[str], used_urls: set[str]) -> dict | None:
    if not isinstance(obj, dict):
        return None
    u = str(obj.get("url") or "").strip()
    if not u or u not in allowed_urls or u in used_urls:
        return None
    used_urls.add(u)
    return {"url": u, "caption": str(obj.get("caption") or "").strip()[:160]}


def _clean_glossary(entries: object, prose_blob: str, label: str) -> list[dict]:
    if not isinstance(entries, list):
        return []
    cleaned: list[dict] = []
    dropped = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        term = str(entry.get("term") or "").strip()
        match = str(entry.get("match") or "").strip()
        explain = str(entry.get("explain") or "").strip()
        if not (term and match and explain):
            continue
        if match not in prose_blob:
            dropped += 1
            continue
        cleaned.append({"term": term, "match": match, "explain": explain})
    if dropped:
        print(f"[WARN] [{label}] Dropped {dropped} glossary term(s) not matching Chinese prose verbatim.", file=sys.stderr)
    return cleaned


def compile_single_l2(
    pick: dict,
    idx: int,
    raw_by_url: dict[str, dict],
    cache_articles: dict[str, dict],
    image_whitelist: dict[str, set[str]],
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
) -> dict | None:
    url = str(pick.get("url") or "").strip()
    cu = canonical_url(url)
    label = f"Stage2-L2-{idx}"
    if not cu:
        return None

    raw_item = raw_by_url.get(cu) or {}
    cached = cache_articles.get(cu) or {}
    full_text = str(cached.get("text") or raw_item.get("excerpt") or "")
    candidate_imgs = _merge_images(cached.get("images", []), raw_item.get("images", []), limit=8)

    if (len(full_text) < 5000 or not candidate_imgs) and re.match(r"^https?://", url, flags=re.I):
        try:
            bundle = fetch_article_bundle(url, max_chars=26000, max_images=8)
            live_text = bundle.get("text") or ""
            live_imgs = bundle.get("images") or []
            if len(live_text) > len(full_text):
                full_text = live_text
            candidate_imgs = _merge_images(live_imgs, candidate_imgs, limit=8)
        except Exception as exc:
            print(f"[WARN] [{label}] Live full-text fetch failed ({url}): {str(exc)[:120]}", file=sys.stderr)

    if len(full_text) < 400:
        print(f"[WARN] [{label}] Full text too short ({len(full_text)} chars), proceeding with available excerpt.", file=sys.stderr)

    with _USAGE_LOCK:
        for img in candidate_imgs:
            image_whitelist.setdefault(cu, set()).add(img["url"])

    stage2_sys = (
        system_prompt
        + "\n\n---\n【阶段二任务：单篇 L2 沉心长文深度编译】\n"
        "请只围绕我提供的**这一篇完整英文原文**，严格输出单个 JSON 对象（不要包裹数组，不要包含 l1_briefing）。\n"
        "硬性质量要求：\n"
        "1. `deep_breakdown` 必须包含 **4–6 个实质性小节**，**每节 450–800 中文字**（用 `\\n\\n` 分成 2–3 个自然段），**整篇总字数 2,200–4,200 中文字**，完整还原作者的论证链条、真实数据、案例、原话与转折。\n"
        "2. **严禁**把赞助商广告（Sponsor）、订阅引导、播客片头闲聊写进任何小节。\n"
        "3. `glossary` 给出 4–8 条行业黑话解释，每条 `match` 必须是你写出的**中文正文里逐字精确出现**的简短词组。\n"
        "4. 配图（宁缺毋滥）：仅从下方 `candidate_images` 里挑选 **0–3 张不重复的高价值原图**（数据图表、流程图、关键配图），URL 必须逐字一致；可选填在 `cover_image` 或对应小节的 `image` 字段；不合适就省略。\n"
        "5. `key_quotes` 挑选 2–3 条原文里**逐字真实存在**的英文原句及高质量中文译文（无合适原句则 `[]`）。\n"
        "6. 返回字段：`id`, `category`, `category_label`, `title_zh`, `title_en`, `source`, `url`, `published`, `estimated_minutes`, `rating`, `cover_image`(可选), `why_worth_slow_reading`, `core_thesis`, `deep_breakdown` (每节含 `heading`, `content`, 可选 `image`), `key_quotes`, `reflection_question`, `glossary`。"
    )
    payload = {
        "id": pick.get("id") or f"l2-{idx}",
        "category": pick.get("category") or raw_item.get("category", "indie_business"),
        "category_label": pick.get("category_label") or raw_item.get("category_label", ""),
        "title_en": pick.get("title_en") or raw_item.get("title", ""),
        "source": pick.get("source") or raw_item.get("source", ""),
        "url": raw_item.get("url") or url,
        "published": pick.get("published") or (raw_item.get("published") or "")[:10],
        "full_text": full_text[:26000],
        "candidate_images": candidate_imgs,
    }
    user_prompt = (
        f"请深度编译以下单篇长文（候选全文共 {len(full_text[:26000])} 字符，候选图片 {len(candidate_imgs)} 张），"
        f"严格只返回该篇 L2 JSON 对象：\n\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )

    try:
        item = call_and_parse_json(base_url, api_key, model, stage2_sys, user_prompt, label=label)
    except Exception as exc:
        print(f"[WARN] [{label}] Compilation failed for {url}: {exc}", file=sys.stderr)
        return None

    # Enforce authoritative metadata from pick/raw
    item["id"] = f"l2-{idx}"
    item["category"] = payload["category"]
    item["category_label"] = payload["category_label"]
    item["source"] = payload["source"]
    item["url"] = payload["url"]
    item["published"] = payload["published"]
    if not item.get("title_en"):
        item["title_en"] = payload["title_en"]
    return item


def validate_and_normalize_digest(
    digest: dict,
    raw: dict,
    image_whitelist: dict[str, set[str]],
    date_str: str,
    model: str,
) -> dict:
    l1 = digest.get("l1_briefing")
    l2 = digest.get("l2_deep_reads")
    if not isinstance(l1, list) or not l1:
        raise ValueError("Digest missing non-empty list: l1_briefing")
    if not isinstance(l2, list) or not l2:
        raise ValueError("Digest missing non-empty list: l2_deep_reads")

    raw_urls = {canonical_url(it.get("url", "")) for it in raw.get("items", []) if it.get("url")}

    for idx, item in enumerate(l1, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Item #{idx} in l1_briefing is not an object")
        item["rating"] = _normalize_rating(item.get("rating"))
        cu = canonical_url(str(item.get("url") or ""))
        if not cu or cu not in raw_urls:
            print(f"[WARN] l1_briefing[{idx}] URL not found in raw snapshot: {item.get('url', '')}", file=sys.stderr)

        allowed_imgs = image_whitelist.get(cu, set())
        used_imgs: set[str] = set()
        clean_imgs: list[dict] = []
        for raw_img in item.get("images") or []:
            norm = _normalize_image_obj(raw_img, allowed_imgs, used_imgs)
            if norm:
                clean_imgs.append(norm)
            if len(clean_imgs) >= 2:
                break
        item["images"] = clean_imgs

        prose_blob = "\n".join(str(p) for p in (item.get("paragraphs") or []))
        item["glossary"] = _clean_glossary(item.get("glossary"), prose_blob, label=f"l1-{idx}")

    l2_stats: list[str] = []
    for idx, item in enumerate(l2, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Item #{idx} in l2_deep_reads is not an object")
        item["rating"] = _normalize_rating(item.get("rating"))
        cu = canonical_url(str(item.get("url") or ""))
        if not cu or cu not in raw_urls:
            print(f"[WARN] l2_deep_reads[{idx}] URL not found in raw snapshot: {item.get('url', '')}", file=sys.stderr)

        allowed_imgs = image_whitelist.get(cu, set())
        used_imgs = set()
        cover = _normalize_image_obj(item.get("cover_image"), allowed_imgs, used_imgs)
        if cover:
            item["cover_image"] = cover
        else:
            item.pop("cover_image", None)

        secs = item.get("deep_breakdown") or []
        total_img_count = 1 if cover else 0
        prose_parts = [str(item.get("core_thesis") or "")]
        char_count = 0
        for sec in secs:
            if not isinstance(sec, dict):
                continue
            content_str = str(sec.get("content") or "")
            prose_parts.append(content_str)
            char_count += len(re.sub(r"\s+", "", content_str))
            if total_img_count < 3:
                sec_img = _normalize_image_obj(sec.get("image"), allowed_imgs, used_imgs)
                if sec_img:
                    sec["image"] = sec_img
                    total_img_count += 1
                else:
                    sec.pop("image", None)
            else:
                sec.pop("image", None)

        item["glossary"] = _clean_glossary(item.get("glossary"), "\n".join(prose_parts), label=f"l2-{idx}")
        l2_stats.append(f"l2-{idx}={char_count} chars ({total_img_count} imgs)")

    print("[INFO] L2 lengths: " + ", ".join(l2_stats), file=sys.stderr)
    digest.setdefault("date", date_str)
    digest["generated_by"] = model
    return digest


def main() -> None:
    load_dotenv(ENV_PATH)

    parser = argparse.ArgumentParser(description="Generate 2-stage Chinese digest via any OpenAI-compatible LLM.")
    parser.add_argument("--date", default=dt.date.today().isoformat(), help="Digest date (YYYY-MM-DD)")
    parser.add_argument("--raw", default="", help="Raw snapshot path (default data/raw/{date}.json)")
    parser.add_argument("--out", default="", help="Output digest path (default data/digests/{date}.json)")
    parser.add_argument("--dry-run", action="store_true", help="Validate inputs and print payload stats without API or network calls")
    args = parser.parse_args()

    raw_path = Path(args.raw) if args.raw else ROOT / "data" / "raw" / f"{args.date}.json"
    out_path = Path(args.out) if args.out else ROOT / "data" / "digests" / f"{args.date}.json"
    cache_path = CACHE_DIR / f"{args.date}.json"

    if not raw_path.exists():
        print(f"ERROR: Raw file not found: {raw_path}", file=sys.stderr)
        sys.exit(1)
    if not PROMPT_PATH.exists():
        print(f"ERROR: Prompt file not found: {PROMPT_PATH}", file=sys.stderr)
        sys.exit(1)

    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    raw_by_url = {canonical_url(it["url"]): it for it in raw.get("items", []) if it.get("url")}
    cache_articles = load_cache(cache_path)

    # Build initial per-article verified image whitelist from raw + cache
    image_whitelist: dict[str, set[str]] = {}
    for cu, it in raw_by_url.items():
        for img in _merge_images(it.get("images", []), (cache_articles.get(cu) or {}).get("images", []), limit=12):
            image_whitelist.setdefault(cu, set()).add(img["url"])

    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
    seen_recent = load_recent_digest_urls(DIGESTS_DIR, exclude_date=args.date)
    l1_pool, l2_pool = _build_candidates_raw(raw, seen_recent)

    stub_count = sum(
        1
        for it in l1_pool
        if max(len((cache_articles.get(canonical_url(it["url"])) or {}).get("text", "")), len(it.get("excerpt", ""))) < 700
    )

    if args.dry_run:
        s1_payload = build_stage1_payload(args.date, l1_pool, l2_pool, cache_articles)
        s1_chars = len(system_prompt) + len(json.dumps(s1_payload, ensure_ascii=False, indent=2))
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "pipeline": "2-stage",
                    "date": args.date,
                    "raw_path": str(raw_path),
                    "cache_path": str(cache_path),
                    "cache_articles_loaded": len(cache_articles),
                    "l1_stubs_to_enrich": min(stub_count, 12),
                    "excluded_recent_urls": len(seen_recent),
                    "l1_candidates": len(l1_pool),
                    "l2_candidates": len(l2_pool),
                    "stage1_prompt_chars": s1_chars,
                    "stage1_approx_input_tokens": int(s1_chars / 3.2),
                    "llm_base_url": os.environ.get("LLM_BASE_URL", "(not set)"),
                    "llm_model": os.environ.get("LLM_MODEL", "(not set)"),
                    "llm_max_tokens": resolve_max_tokens(
                        os.environ.get("LLM_BASE_URL", ""),
                        os.environ.get("LLM_MODEL", ""),
                    ),
                    "llm_reasoning_effort": resolve_reasoning_effort(
                        os.environ.get("LLM_MODEL", "")
                    ) or "(default)",
                    "llm_api_key_present": bool(os.environ.get("LLM_API_KEY")),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    if not (base_url and api_key and model):
        print(
            "ERROR: Missing LLM_BASE_URL, LLM_API_KEY, or LLM_MODEL. Copy .env.example to .env and fill them in.",
            file=sys.stderr,
        )
        sys.exit(1)

    enriched = enrich_l1_stubs(l1_pool, cache_articles, image_whitelist, max_fetch=12)
    print(f"[INFO] Enriched {enriched} L1 stub article(s) with live text/images.", file=sys.stderr)

    stage1_payload = build_stage1_payload(args.date, l1_pool, l2_pool, cache_articles)
    stage1_sys = (
        system_prompt
        + "\n\n---\n【阶段一任务：编选 L1 简报 + 挑选 L2 长文候选清单】\n"
        "请只输出如下 JSON 结构（不要在此阶段撰写 L2 正文，L2 正文会在阶段二基于完整原文逐篇精编）：\n"
        "- `date`, `issue_title`, `editor_note`\n"
        "- `l1_briefing`: 7–8 条完整 L1 简报（遵守多支柱配额；若有合适原图，从该条 `images` 列表逐字挑选 0–2 张放入 `images`；`glossary.match` 必须是中文正文逐字出现的词组；严禁收录赞助商广告）\n"
        "- `l2_picks`: 从 `l2_candidates` 中精选 **3–4 篇**真正有深度、非简讯非纯链接清单的长文（尽量覆盖四大支柱，优先包含独立变现拆解与宏观利率/周期），每项格式：\n"
        '  `{"id": "l2-1", "category": "...", "category_label": "...", "title_en": "...", "source": "...", "url": "逐字来自素材", "published": "YYYY-MM-DD", "why_picked": "..."}`'
    )
    stage1_user = (
        f"请为日期 {args.date} 执行阶段一编选与 L1 精编，严格只返回 JSON。\n\n"
        f"抓取素材如下：\n{json.dumps(stage1_payload, ensure_ascii=False, indent=2)}"
    )
    stage1 = call_and_parse_json(base_url, api_key, model, stage1_sys, stage1_user, label="Stage1")

    l2_picks = stage1.get("l2_picks") or []
    if not isinstance(l2_picks, list) or not l2_picks:
        # Fallback to legacy key if model still emitted l2_deep_reads
        l2_picks = stage1.get("l2_deep_reads") or []
    if not l2_picks:
        # Fallback to top cached L2 candidates (one per category)
        seen_cats: set[str] = set()
        for it in l2_pool:
            c = it.get("category", "")
            if c not in seen_cats:
                l2_picks.append(
                    {
                        "id": f"l2-{len(l2_picks) + 1}",
                        "category": c,
                        "category_label": it.get("category_label", ""),
                        "title_en": it.get("title", ""),
                        "source": it.get("source", ""),
                        "url": it.get("url", ""),
                        "published": (it.get("published") or "")[:10],
                    }
                )
                seen_cats.add(c)
            if len(l2_picks) >= 4:
                break

    l2_picks = [p for p in l2_picks if isinstance(p, dict) and p.get("url")][:4]
    print(f"[INFO] Stage 1 complete: {len(stage1.get('l1_briefing') or [])} L1 items, {len(l2_picks)} L2 picks.", file=sys.stderr)

    # Stage 2: Parallel full-text compilation for each picked L2 essay
    l2_results: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {
            pool.submit(
                compile_single_l2,
                pick,
                idx,
                raw_by_url,
                cache_articles,
                image_whitelist,
                base_url,
                api_key,
                model,
                system_prompt,
            ): idx
            for idx, pick in enumerate(l2_picks, start=1)
        }
        for fut in as_completed(futs):
            idx = futs[fut]
            res = fut.result()
            if res is not None:
                l2_results[idx] = res

    compiled_l2 = [l2_results[i] for i in sorted(l2_results.keys())]
    if not compiled_l2:
        raise RuntimeError("All Stage 2 L2 compilations failed.")

    digest = {
        "date": stage1.get("date") or args.date,
        "issue_title": stage1.get("issue_title") or "",
        "editor_note": stage1.get("editor_note") or "",
        "generated_by": model,
        "l1_briefing": stage1.get("l1_briefing") or [],
        "l2_deep_reads": compiled_l2,
    }
    digest = validate_and_normalize_digest(digest, raw, image_whitelist, args.date, model)

    print(
        f"[INFO] Total token usage (1 + {len(l2_picks)} calls, succeeded={_USAGE_TOTAL['calls']}): "
        f"prompt={_USAGE_TOTAL['prompt_tokens']}, "
        f"completion={_USAGE_TOTAL['completion_tokens']}, "
        f"total={_USAGE_TOTAL['total_tokens']}",
        file=sys.stderr,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote digest ({len(digest['l1_briefing'])} L1, {len(digest['l2_deep_reads'])} L2) -> {out_path}")


if __name__ == "__main__":
    main()
