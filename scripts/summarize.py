#!/usr/bin/env python3
"""Model-agnostic OpenAI-compatible summarizer for Signal Desk.

Configure LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL via environment variables or .env.
Optional: LLM_MAX_TOKENS (default 8192).
Uses Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = ROOT / "prompt.md"
DIGESTS_DIR = ROOT / "data" / "digests"
ENV_PATH = ROOT / ".env"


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


def select_candidates(raw: dict, seen_digest_urls: set[str] | None = None) -> dict:
    items = raw.get("items", [])
    seen_recent = seen_digest_urls or set()
    by_cat: dict[str, list[dict]] = {}
    for item in items:
        by_cat.setdefault(item.get("category", "other"), []).append(item)

    def fresh_pool(cat_id: str) -> list[dict]:
        cat_items = by_cat.get(cat_id, [])
        if not seen_recent:
            return cat_items
        filtered = [it for it in cat_items if canonical_url(it.get("url", "")) not in seen_recent]
        return filtered if filtered else cat_items

    # L1 candidates: balanced with tilt toward indie monetization & macro rate cycles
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

    # L2 candidates: richest long-form items tilted toward indie teardowns & macro cycles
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

    def compact(it: dict, max_excerpt: int) -> dict:
        return {
            "category": it.get("category", ""),
            "category_label": it.get("category_label", ""),
            "source": it.get("source", ""),
            "title": it.get("title", ""),
            "url": it.get("url", ""),
            "discussion_url": it.get("discussion_url", ""),
            "published": (it.get("published") or "")[:10],
            "word_count_estimate": it.get("word_count_estimate", 0),
            "excerpt": (it.get("excerpt") or "")[:max_excerpt],
        }

    return {
        "date": raw.get("date"),
        "l1_candidates": [compact(x, 1200) for x in l1_pool],
        "l2_candidates": [compact(x, 2600) for x in l2_pool],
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


def call_chat_completions(base_url: str, api_key: str, model: str, system_prompt: str, user_prompt: str) -> str:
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
                print(
                    f"[INFO] Token usage: prompt={usage.get('prompt_tokens')}, "
                    f"completion={usage.get('completion_tokens')}, "
                    f"total={usage.get('total_tokens')}",
                    file=sys.stderr,
                )
            return payload["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            if exc.code in (400, 422):
                if use_response_format:
                    print(
                        f"[WARN] HTTP {exc.code} with response_format=json_object; retrying without it.",
                        file=sys.stderr,
                    )
                    use_response_format = False
                    continue
                if use_reasoning_effort:
                    print(
                        f"[WARN] HTTP {exc.code} with reasoning_effort={reasoning_effort}; retrying without it.",
                        file=sys.stderr,
                    )
                    use_reasoning_effort = False
                    continue
            if transient_retries_left > 0 and (exc.code == 429 or exc.code >= 500):
                print(
                    f"[WARN] Transient HTTP {exc.code} from {endpoint}; retrying in 5s.",
                    file=sys.stderr,
                )
                transient_retries_left -= 1
                time.sleep(5)
                continue
            raise RuntimeError(f"HTTP {exc.code} from {endpoint}: {err_body[:600]}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if transient_retries_left > 0:
                print(
                    f"[WARN] Transient network error ({exc}); retrying in 5s.",
                    file=sys.stderr,
                )
                transient_retries_left -= 1
                time.sleep(5)
                continue
            raise


def _normalize_rating(value: object) -> float:
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 4.0
    if not (num == num):  # NaN check
        return 4.0
    rounded = round(num * 2.0) / 2.0
    return max(0.5, min(5.0, rounded))


def _clean_glossary(entries: object) -> list[dict]:
    if not isinstance(entries, list):
        return []
    cleaned: list[dict] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        term = str(entry.get("term") or "").strip()
        match = str(entry.get("match") or "").strip()
        explain = str(entry.get("explain") or "").strip()
        if term and match and explain:
            cleaned.append({"term": term, "match": match, "explain": explain})
    return cleaned


def validate_and_normalize_digest(digest: dict, raw: dict, date_str: str, model: str) -> dict:
    l1 = digest.get("l1_briefing")
    l2 = digest.get("l2_deep_reads")
    if not isinstance(l1, list) or not l1 or not isinstance(l2, list) or not l2:
        raise ValueError("Model JSON must contain non-empty lists: l1_briefing and l2_deep_reads")

    raw_urls = {canonical_url(it.get("url", "")) for it in raw.get("items", []) if it.get("url")}

    for bucket_name, items in (("l1_briefing", l1), ("l2_deep_reads", l2)):
        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"Item #{idx} in {bucket_name} is not an object")
            item["rating"] = _normalize_rating(item.get("rating"))
            item["glossary"] = _clean_glossary(item.get("glossary"))
            cu = canonical_url(str(item.get("url") or ""))
            if not cu or cu not in raw_urls:
                print(
                    f"[WARN] {bucket_name}[{idx}] URL not found in raw snapshot: {item.get('url', '')}",
                    file=sys.stderr,
                )

    digest.setdefault("date", date_str)
    digest["generated_by"] = model
    return digest


def main() -> None:
    load_dotenv(ENV_PATH)

    parser = argparse.ArgumentParser(description="Generate Chinese two-tier digest via any OpenAI-compatible LLM.")
    parser.add_argument("--date", default=dt.date.today().isoformat(), help="Digest date (YYYY-MM-DD)")
    parser.add_argument("--raw", default="", help="Raw snapshot path (default data/raw/{date}.json)")
    parser.add_argument("--out", default="", help="Output digest path (default data/digests/{date}.json)")
    parser.add_argument("--dry-run", action="store_true", help="Validate inputs and print payload stats without calling API")
    args = parser.parse_args()

    raw_path = Path(args.raw) if args.raw else ROOT / "data" / "raw" / f"{args.date}.json"
    out_path = Path(args.out) if args.out else ROOT / "data" / "digests" / f"{args.date}.json"

    if not raw_path.exists():
        print(f"ERROR: Raw file not found: {raw_path}", file=sys.stderr)
        sys.exit(1)
    if not PROMPT_PATH.exists():
        print(f"ERROR: Prompt file not found: {PROMPT_PATH}", file=sys.stderr)
        sys.exit(1)

    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
    seen_recent = load_recent_digest_urls(DIGESTS_DIR, exclude_date=args.date)
    candidates = select_candidates(raw, seen_digest_urls=seen_recent)
    user_prompt = (
        f"请为日期 {args.date} 精编 Signal Desk 双层中文简报，严格只返回符合 schema 的 JSON。\n\n"
        f"抓取素材如下：\n{json.dumps(candidates, ensure_ascii=False, indent=2)}"
    )

    total_chars = len(system_prompt) + len(user_prompt)
    approx_tokens = int(total_chars / 3.2)

    if args.dry_run:
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "date": args.date,
                    "raw_path": str(raw_path),
                    "out_path": str(out_path),
                    "excluded_recent_urls": len(seen_recent),
                    "l1_candidates": len(candidates["l1_candidates"]),
                    "l2_candidates": len(candidates["l2_candidates"]),
                    "prompt_chars": total_chars,
                    "approx_input_tokens": approx_tokens,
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

    digest: dict | None = None
    for attempt in range(2):
        content = call_chat_completions(base_url, api_key, model, system_prompt, user_prompt)
        try:
            digest = extract_json(content)
            break
        except json.JSONDecodeError as exc:
            if attempt == 0:
                print(f"[WARN] Failed to parse model JSON ({exc}); retrying in 5s.", file=sys.stderr)
                time.sleep(5)
                continue
            raise

    assert digest is not None
    digest = validate_and_normalize_digest(digest, raw, args.date, model)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote digest ({len(digest['l1_briefing'])} L1, {len(digest['l2_deep_reads'])} L2) -> {out_path}")


if __name__ == "__main__":
    main()
