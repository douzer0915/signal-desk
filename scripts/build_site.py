#!/usr/bin/env python3
"""Build a self-contained seamless macOS split-chrome reader at site/index.html.

- No full-width pasted-on navbar band: left rail and right reading pane each
  extend seamlessly to the very top edge (`100vw x 100vh`).
- Right reading toolbar melts invisibly into the white canvas at scrollTop=0
  and holds clean borderless ghost actions (`目录`, `上一篇/下一篇`, `标记已读`,
  `原文`, theme toggle, OPML export). No bookmark (`收藏`) clutter.
- Unified left list with quiet section dividers (`每日快报` / `沉心深读`),
  no extra L1/L2 pill tags, 4 vivid distinct domain colors, domain tag +
  duration anchored at bottom-right of each list card.
- Brief summary collapses only when taller than ~30vh (~1/3 viewport height).
- L2 TOC lives in a collapsible drawer on the LEFT side of the reading prose.
- `延伸思考`, `双语金句`, and `行话注释` sit cleanly at the end of prose,
  with safe inline clickable jargon highlights + floating Apple popover.
- 100% Apple standard system font (`SF Pro` + `PingFang SC`), >= 13px everywhere.

Uses Python 3 standard library only.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent.parent
DIGESTS_DIR = ROOT / "data" / "digests"
SITE_DIR = ROOT / "site"
OPML_SRC = ROOT / "feeds.opml"

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta name="theme-color" content="#F6F6F8" />
  <link rel="manifest" href="manifest.webmanifest" />
  <title>Signal Desk</title>
  <style>
    :root {
      --bg-rail: #F6F6F8;
      --bg-toolbar: rgba(255, 255, 255, 0.86);
      --bg-drawer: #FAFAFC;
      --bg-canvas: #FFFFFF;
      --bg-subtle: rgba(118, 118, 128, 0.08);
      --bg-hover: rgba(118, 118, 128, 0.12);
      --border: rgba(60, 60, 67, 0.10);
      --border-strong: rgba(60, 60, 67, 0.15);
      --ink: #1D1D1F;
      --ink-body: #262629;
      --ink-secondary: #515154;
      --ink-muted: #6E6E73;
      --accent: #0071E3;
      --accent-soft: rgba(0, 113, 227, 0.09);
      --good: #15803D;
      --good-soft: rgba(22, 163, 74, 0.13);
      --warn: #A15200;
      --warn-soft: rgba(255, 149, 0, 0.12);
      --star-fill: #E8960C;
      --star-empty: rgba(60, 60, 67, 0.16);
      --fig-bg: #FAFAFC;

      /* 4 Distinct Vivid Apple Domain Colors */
      --cat-ai: #0066CC;
      --cat-ai-bg: rgba(0, 122, 255, 0.13);
      --cat-indie: #C2410C;
      --cat-indie-bg: rgba(249, 115, 22, 0.14);
      --cat-macro: #15803D;
      --cat-macro-bg: rgba(22, 163, 74, 0.14);
      --cat-humanities: #7E22CE;
      --cat-humanities-bg: rgba(168, 85, 247, 0.14);

      --shadow-popover: 0 12px 32px rgba(0, 0, 0, 0.14), 0 0 0 0.5px rgba(0, 0, 0, 0.08);
      --font-apple: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "PingFang SC", "Hiragino Sans GB", sans-serif;
      --bar-h: 58px;
      --rail-w: 368px;
      --drawer-w: 252px;
    }

    html[data-theme="dark"] {
      --bg-rail: #121214;
      --bg-toolbar: rgba(27, 27, 30, 0.86);
      --bg-drawer: #161618;
      --bg-canvas: #1B1B1E;
      --bg-subtle: rgba(118, 118, 128, 0.22);
      --bg-hover: rgba(118, 118, 128, 0.30);
      --border: rgba(84, 84, 88, 0.42);
      --border-strong: rgba(84, 84, 88, 0.62);
      --ink: #F5F5F7;
      --ink-body: #E5E5EA;
      --ink-secondary: #AEAEB2;
      --ink-muted: #98989D;
      --accent: #0A84FF;
      --accent-soft: rgba(10, 132, 255, 0.18);
      --good: #4ADE80;
      --good-soft: rgba(34, 197, 94, 0.20);
      --warn: #FF9F0A;
      --warn-soft: rgba(255, 159, 10, 0.18);
      --star-fill: #F5B027;
      --star-empty: rgba(235, 235, 245, 0.20);
      --fig-bg: #F4F4F6;

      --cat-ai: #60B0FF;
      --cat-ai-bg: rgba(10, 132, 255, 0.22);
      --cat-indie: #FB923C;
      --cat-indie-bg: rgba(249, 115, 22, 0.22);
      --cat-macro: #4ADE80;
      --cat-macro-bg: rgba(34, 197, 94, 0.22);
      --cat-humanities: #D8B4FE;
      --cat-humanities-bg: rgba(192, 132, 252, 0.22);

      --shadow-popover: 0 16px 40px rgba(0, 0, 0, 0.56), 0 0 0 0.5px rgba(255, 255, 255, 0.14);
    }

    * {
      box-sizing: border-box;
      -webkit-tap-highlight-color: transparent;
    }

    html, body {
      margin: 0;
      padding: 0;
      height: 100%;
      background: var(--bg-canvas);
      color: var(--ink);
      font-family: var(--font-apple);
      font-size: 16px;
      line-height: 1.6;
      -webkit-font-smoothing: antialiased;
      -moz-osx-font-smoothing: grayscale;
    }

    html, body, .rail, .reader, .toc-drawer-inner {
      scrollbar-width: none;
      -ms-overflow-style: none;
    }
    html::-webkit-scrollbar,
    body::-webkit-scrollbar,
    .rail::-webkit-scrollbar,
    .reader::-webkit-scrollbar,
    .toc-drawer-inner::-webkit-scrollbar {
      display: none;
      width: 0;
      height: 0;
    }

    button, a {
      font-family: inherit;
    }

    :focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }

    /* Full-Height Seamless Split Shell (No pasted-on full-width navbar slab) */
    .workspace {
      display: grid;
      grid-template-columns: var(--rail-w) minmax(0, 1fr);
      height: 100vh;
      height: 100dvh;
      width: 100%;
      overflow: hidden;
    }

    /* LEFT RAIL: Seamless #F6F6F8 to top edge */
    .rail {
      background: var(--bg-rail);
      border-right: 0.5px solid var(--border-strong);
      display: flex;
      flex-direction: column;
      min-height: 0;
      height: 100%;
      overflow-y: auto;
    }
    .rail-header {
      height: var(--bar-h);
      flex-shrink: 0;
      padding: 0 18px 0 22px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      background: var(--bg-rail);
    }
    .brand {
      display: inline-flex;
      align-items: center;
      gap: 9px;
      font-size: 18px;
      font-weight: 700;
      letter-spacing: -0.025em;
      color: var(--ink);
      white-space: nowrap;
    }
    .brand-glyph {
      color: var(--ink);
      display: inline-flex;
      align-items: center;
    }

    /* Ghost Date Popover Trigger inside Left Rail Header */
    .popover-wrap {
      position: relative;
      flex-shrink: 0;
    }
    .ghost-btn {
      appearance: none;
      border: none;
      background: transparent;
      color: var(--ink-secondary);
      height: 36px;
      padding: 0 12px;
      border-radius: 9px;
      font-size: 15px;
      font-weight: 500;
      font-variant-numeric: tabular-nums;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      cursor: pointer;
      text-decoration: none;
      white-space: nowrap;
      transition: background-color 140ms ease, color 140ms ease, opacity 140ms ease;
    }
    .ghost-btn:hover:not(:disabled) {
      background: var(--bg-hover);
      color: var(--ink);
    }
    .ghost-btn:disabled {
      opacity: 0.30;
      cursor: not-allowed;
    }
    .ghost-btn.icon-only {
      width: 36px;
      padding: 0;
    }
    .ghost-btn.active {
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 600;
    }
    .ghost-btn.status-btn {
      border: 0.5px solid var(--border-strong);
      color: var(--ink);
      padding: 0 12px;
      font-weight: 500;
    }
    .ghost-btn.status-btn:hover {
      background: var(--bg-subtle);
    }
    .ghost-btn.status-btn.is-done {
      border-color: transparent;
      background: var(--good-soft);
      color: var(--good);
      font-weight: 600;
    }

    .popover-menu {
      position: absolute;
      top: calc(100% + 6px);
      right: 0;
      min-width: 156px;
      background: var(--bg-canvas);
      border-radius: 14px;
      box-shadow: var(--shadow-popover);
      padding: 6px;
      display: none;
      flex-direction: column;
      gap: 2px;
      z-index: 60;
    }
    .popover-menu.open {
      display: flex;
    }
    .popover-item {
      appearance: none;
      border: none;
      background: transparent;
      color: var(--ink);
      border-radius: 9px;
      padding: 8px 12px;
      font-size: 14px;
      font-weight: 500;
      font-variant-numeric: tabular-nums;
      display: flex;
      align-items: center;
      justify-content: space-between;
      cursor: pointer;
      text-align: left;
      transition: background-color 130ms ease;
    }
    .popover-item:hover {
      background: var(--bg-subtle);
    }
    .popover-item.selected {
      color: var(--accent);
      font-weight: 600;
    }

    /* Clean Progress Strip (no brief summary) */
    .rail-progress-wrap {
      padding: 4px 22px 8px;
      flex-shrink: 0;
    }
    .rail-progress {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 13px;
      font-weight: 500;
      color: var(--ink-muted);
      font-variant-numeric: tabular-nums;
    }
    .progress-bar {
      flex: 1;
      height: 3px;
      border-radius: 999px;
      background: var(--border-strong);
      overflow: hidden;
    }
    .progress-fill {
      height: 100%;
      width: 0%;
      border-radius: 999px;
      background: var(--accent);
      transition: width 260ms cubic-bezier(0.22, 1, 0.36, 1);
    }

    /* Whisper-quiet Hairline Split Between Briefings and Long Reads */
    .list-split {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 10px 22px 6px;
      font-size: 13px;
      font-weight: 500;
      letter-spacing: 0.02em;
      color: var(--ink-muted);
      flex-shrink: 0;
    }
    .list-split.is-second {
      padding-top: 22px;
    }
    .list-split::after {
      content: "";
      flex: 1;
      height: 0.5px;
      background: var(--border-strong);
    }

    .feed-list {
      display: flex;
      flex-direction: column;
      padding-bottom: 48px;
    }
    .feed-row {
      appearance: none;
      width: 100%;
      border: none;
      border-bottom: 0.5px solid var(--border);
      border-left: 3px solid transparent;
      background: transparent;
      padding: 18px 22px 17px 21px;
      text-align: left;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      gap: 11px;
      transition: background-color 140ms ease, border-color 140ms ease;
    }
    .feed-row:hover {
      background: var(--bg-hover);
    }
    .feed-row.active {
      background: var(--bg-canvas);
      border-left-color: var(--accent);
    }
    .feed-row.is-done .row-title {
      color: var(--ink-muted);
    }
    .feed-row.is-done .rating {
      opacity: 0.55;
    }
    .row-title {
      font-size: 15.5px;
      font-weight: 600;
      line-height: 1.54;
      letter-spacing: -0.01em;
      color: var(--ink);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .row-teaser {
      font-size: 13.5px;
      line-height: 1.52;
      color: var(--ink-muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .row-inline-tag {
      display: inline-flex;
      align-items: center;
      vertical-align: 1px;
      margin-right: 7px;
      padding: 1px 7px;
      font-size: 13px;
      font-weight: 600;
      line-height: 1.38;
      border-radius: 5px;
    }
    .row-bottom {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .row-source-wrap {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      overflow: hidden;
      font-size: 13.5px;
      color: var(--ink-muted);
    }
    .row-source {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .flag-done {
      color: var(--good);
      display: inline-flex;
      flex-shrink: 0;
    }
    .rating {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      flex-shrink: 0;
      font-variant-numeric: tabular-nums;
      line-height: 1;
    }
    .rating-stars {
      display: inline-flex;
      align-items: center;
      gap: 1.5px;
    }
    .rating-star {
      display: block;
      flex-shrink: 0;
    }
    .rating-num {
      font-size: 13px;
      font-weight: 600;
      color: var(--ink-secondary);
      letter-spacing: -0.01em;
    }
    .feed-row .rating-num {
      min-width: 21px;
      text-align: right;
    }
    .article-meta .rating-num {
      font-size: 14px;
    }

    /* 4 Distinct Domain Tags */
    .tag {
      display: inline-flex;
      align-items: center;
      padding: 2px 9px;
      border-radius: 6px;
      font-size: 13px;
      font-weight: 600;
      line-height: 1.42;
      white-space: nowrap;
    }
    .tag-ai_engineering { color: var(--cat-ai); background: var(--cat-ai-bg); }
    .tag-indie_business { color: var(--cat-indie); background: var(--cat-indie-bg); }
    .tag-macro_wealth { color: var(--cat-macro); background: var(--cat-macro-bg); }
    .tag-humanities { color: var(--cat-humanities); background: var(--cat-humanities-bg); }

    /* RIGHT READING AREA: Seamless pure-white to top edge */
    .reader-shell {
      display: flex;
      flex-direction: column;
      min-width: 0;
      min-height: 0;
      height: 100%;
      background: var(--bg-canvas);
      position: relative;
      overflow: hidden;
    }

    /* Seamless Borderless Translucent Reader Toolbar (only hairline on scroll) */
    .reader-toolbar {
      height: var(--bar-h);
      flex-shrink: 0;
      padding: 0 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      background: var(--bg-toolbar);
      backdrop-filter: saturate(180%) blur(18px);
      -webkit-backdrop-filter: saturate(180%) blur(18px);
      border-bottom: 0.5px solid transparent;
      transition: border-color 180ms ease;
      position: relative;
      z-index: 30;
    }
    .reader-toolbar.is-scrolled {
      border-bottom-color: var(--border-strong);
    }
    .toolbar-left,
    .toolbar-right {
      display: flex;
      align-items: center;
      gap: 4px;
      min-width: 0;
    }
    .toolbar-divider {
      width: 0.5px;
      height: 16px;
      background: var(--border-strong);
      margin: 0 6px;
      flex-shrink: 0;
    }
    .mobile-back {
      display: none;
      color: var(--accent);
      font-weight: 600;
      padding-left: 4px;
    }

    /* Reader Body: Left Collapsible TOC Drawer + Spacious Centered Prose */
    .reader-body {
      flex: 1;
      min-height: 0;
      display: flex;
      position: relative;
      overflow: hidden;
    }
    .toc-drawer {
      width: 0;
      opacity: 0;
      overflow: hidden;
      flex-shrink: 0;
      background: var(--bg-drawer);
      border-right: 0 solid var(--border);
      transition: width 220ms cubic-bezier(0.22, 1, 0.36, 1), opacity 180ms ease;
    }
    .toc-drawer.open {
      width: var(--drawer-w);
      opacity: 1;
      border-right-width: 0.5px;
    }
    .toc-drawer-inner {
      width: var(--drawer-w);
      height: 100%;
      overflow-y: auto;
      padding: 20px 16px 40px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .toc-drawer-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 6px 10px;
      border-bottom: 0.5px solid var(--border);
    }
    .toc-drawer-title {
      font-size: 14px;
      font-weight: 600;
      color: var(--ink);
    }
    .toc-list {
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .toc-link {
      display: block;
      padding: 8px 11px;
      border-radius: 8px;
      color: var(--ink-secondary);
      font-size: 14px;
      line-height: 1.52;
      text-decoration: none;
      transition: background-color 140ms ease, color 140ms ease;
    }
    .toc-link:hover {
      background: var(--bg-subtle);
      color: var(--accent);
    }

    .drawer-scrim {
      display: none;
      position: absolute;
      inset: 0;
      background: rgba(0, 0, 0, 0.24);
      z-index: 15;
    }

    .reader {
      flex: 1;
      min-width: 0;
      min-height: 0;
      overflow-y: auto;
      scroll-behavior: smooth;
      background: var(--bg-canvas);
    }

    .article-wrap {
      width: 100%;
      max-width: 1080px;
      margin: 0 auto;
      padding: 34px 42px 112px;
    }
    .article-meta {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 12px 16px;
      font-size: 14px;
      color: var(--ink-muted);
      font-variant-numeric: tabular-nums;
      margin-bottom: 18px;
    }
    .article-meta-mobile {
      display: none;
    }
    .article-title {
      margin: 0;
      font-size: clamp(26px, 2.5vw, 34px);
      font-weight: 700;
      line-height: 1.36;
      letter-spacing: -0.025em;
      color: var(--ink);
    }
    .article-date {
      margin-top: 12px;
      font-size: 14px;
      color: var(--ink-muted);
      font-variant-numeric: tabular-nums;
    }
    .article-rule {
      border: none;
      border-top: 0.5px solid var(--border);
      margin: 24px 0 34px;
    }

    .core-thesis {
      margin: 0 0 26px;
      padding: 3px 0 3px 18px;
      border-left: 3px solid var(--accent);
      font-size: 19px;
      font-weight: 600;
      line-height: 1.7;
      letter-spacing: -0.012em;
      color: var(--ink);
    }
    .reason-box {
      background: var(--bg-subtle);
      border-radius: 14px;
      padding: 18px 22px;
      margin-bottom: 38px;
      font-size: 15.5px;
      line-height: 1.78;
      color: var(--ink-body);
    }

    .prose-para {
      margin: 0 0 24px;
      font-size: 17px;
      line-height: 1.92;
      color: var(--ink-body);
    }
    .prose-section {
      margin-bottom: 42px;
      scroll-margin-top: 28px;
    }
    .prose-section h2 {
      margin: 0 0 13px;
      font-size: 18px;
      font-weight: 600;
      line-height: 1.48;
      letter-spacing: -0.015em;
      color: var(--ink);
    }
    .prose-section p {
      margin: 0 0 18px;
      font-size: 17px;
      line-height: 1.92;
      color: var(--ink-body);
    }
    .prose-section p:last-of-type {
      margin-bottom: 0;
    }

    /* Editorial Inline Figures & Charts */
    .article-figure {
      margin: 26px 0 30px;
    }
    .article-figure-frame {
      background: var(--fig-bg);
      border: 0.5px solid var(--border);
      border-radius: 12px;
      padding: 8px;
      overflow: hidden;
    }
    .article-figure-frame img {
      display: block;
      max-width: 100%;
      max-height: 520px;
      width: auto;
      height: auto;
      margin: 0 auto;
      border-radius: 8px;
      cursor: zoom-in;
    }
    .article-figcaption {
      margin-top: 10px;
      font-size: 13.5px;
      line-height: 1.55;
      color: var(--ink-muted);
      text-align: center;
    }

    /* Click-to-Zoom Lightbox */
    .img-lightbox {
      position: fixed;
      inset: 0;
      z-index: 120;
      background: rgba(0, 0, 0, 0.82);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
      display: none;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px;
      cursor: zoom-out;
    }
    .img-lightbox.open {
      display: flex;
    }
    .img-lightbox img {
      max-width: 92vw;
      max-height: 84vh;
      width: auto;
      height: auto;
      background: #FFFFFF;
      border-radius: 10px;
      padding: 6px;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.48);
    }
    .img-lightbox-cap {
      margin-top: 12px;
      max-width: 820px;
      font-size: 14px;
      line-height: 1.55;
      color: rgba(255, 255, 255, 0.88);
      text-align: center;
    }

    /* Inline Jargon Annotation Button */
    .term-inline {
      appearance: none;
      background: transparent;
      border: none;
      border-bottom: 1.5px dotted var(--accent);
      padding: 0 1px;
      margin: 0;
      font: inherit;
      color: var(--ink);
      cursor: help;
      border-radius: 2px;
      transition: background-color 130ms ease, color 130ms ease;
    }
    .term-inline:hover,
    .term-inline.is-open {
      background: var(--accent-soft);
      color: var(--accent);
    }

    /* Floating Term Popover */
    .term-popover {
      position: fixed;
      z-index: 90;
      width: min(320px, calc(100vw - 24px));
      background: var(--bg-canvas);
      border-radius: 14px;
      box-shadow: var(--shadow-popover);
      padding: 14px 16px;
      display: none;
    }
    .term-popover.open {
      display: block;
    }
    .term-pop-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 6px;
    }
    .term-pop-title {
      font-size: 15px;
      font-weight: 600;
      color: var(--ink);
      line-height: 1.4;
    }
    .term-pop-close {
      appearance: none;
      border: none;
      background: var(--bg-subtle);
      color: var(--ink-secondary);
      width: 24px;
      height: 24px;
      border-radius: 999px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      flex-shrink: 0;
    }
    .term-pop-close:hover {
      background: var(--bg-hover);
      color: var(--ink);
    }
    .term-pop-body {
      margin: 0;
      font-size: 14.5px;
      line-height: 1.65;
      color: var(--ink-secondary);
    }

    /* End-of-article Callouts & Bilingual Quotes */
    .end-rule {
      border: none;
      border-top: 0.5px solid var(--border);
      margin: 44px 0 34px;
    }
    .callout-card {
      border-radius: 14px;
      padding: 18px 22px;
      font-size: 15.5px;
      line-height: 1.78;
      margin-bottom: 26px;
    }
    .callout-card.blue {
      background: var(--accent-soft);
      color: var(--ink);
    }
    .callout-card.blue .callout-title { color: var(--accent); }
    .callout-card.warm {
      background: var(--warn-soft);
      color: var(--ink);
    }
    .callout-card.warm .callout-title { color: var(--warn); }
    .callout-title {
      margin: 0 0 8px;
      font-size: 14px;
      font-weight: 600;
    }
    .callout-card p {
      margin: 0;
    }

    .sub-panel {
      margin-top: 28px;
    }
    .sub-panel-title {
      margin: 0 0 14px;
      font-size: 14px;
      font-weight: 600;
      color: var(--ink-muted);
    }
    .quote-block {
      padding: 12px 0 12px 16px;
      border-left: 2px solid var(--border-strong);
      margin-bottom: 16px;
    }
    .quote-zh {
      margin: 0 0 6px;
      font-size: 15.5px;
      font-weight: 500;
      line-height: 1.7;
      color: var(--ink);
    }
    .quote-en {
      margin: 0;
      font-size: 14px;
      line-height: 1.55;
      color: var(--ink-muted);
    }

    .empty-state {
      padding: 64px 24px;
      text-align: center;
      font-size: 15.5px;
      line-height: 1.7;
      color: var(--ink-muted);
    }

    /* Responsive: overlay drawer on medium widths */
    @media (max-width: 1120px) {
      .toc-drawer {
        position: absolute;
        left: 0;
        top: 0;
        bottom: 0;
        z-index: 20;
      }
      .toc-drawer.open {
        box-shadow: var(--shadow-popover);
      }
      .reader-body.drawer-open .drawer-scrim {
        display: block;
      }
      .article-wrap {
        padding: 24px 30px 92px;
      }
    }

    @media (max-width: 1020px) {
      :root { --rail-w: 320px; }
    }

    /* Mobile Single-Pane Flow */
    @media (max-width: 859px) {
      .workspace { grid-template-columns: 1fr; }
      .rail { border-right: none; }
      .reader-shell { display: none; }
      .workspace.mobile-reading .rail { display: none; }
      .workspace.mobile-reading .reader-shell { display: flex; }
      .workspace.mobile-reading .mobile-back { display: inline-flex; }
      .reader-toolbar { padding: 0 12px; gap: 6px; }
      .tb-label, .toolbar-divider, .opml-btn { display: none; }
      .article-wrap { padding: 20px 18px 84px; }
      .article-meta-mobile { display: flex; }
      .article-date { display: none; }
      .article-title { font-size: 25px; }
      .prose-para, .prose-section p { font-size: 16.5px; }
    }

    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition-duration: 0.01ms !important;
        scroll-behavior: auto !important;
      }
    }
  </style>
</head>
<body>
  <div id="workspace" class="workspace">
    <!-- Left Unified Rail (Seamless #F6F6F8 to top edge) -->
    <aside class="rail" aria-label="资讯列表">
      <div class="rail-header">
        <div class="brand">
          <span class="brand-glyph" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 16 16" fill="none">
              <path d="M2.2 11.8a5.8 5.8 0 0 1 11.6 0" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/>
              <path d="M5.1 11.8a2.9 2.9 0 0 1 5.8 0" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/>
              <circle cx="8" cy="11.8" r="1.25" fill="currentColor"/>
            </svg>
          </span>
          <span>Signal Desk</span>
        </div>
        <div class="popover-wrap">
          <button id="dateBtn" class="ghost-btn" type="button" aria-haspopup="listbox" aria-expanded="false">
            <span id="dateBtnText"></span>
            <svg width="13" height="13" viewBox="0 0 12 12" fill="none" aria-hidden="true">
              <path d="M2.4 4.3 6 7.9l3.6-3.6" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </button>
          <div id="dateMenu" class="popover-menu" role="listbox" aria-label="选择期数"></div>
        </div>
      </div>

      <div class="rail-progress-wrap">
        <div class="rail-progress" aria-live="polite">
          <div class="progress-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" id="progressTrack">
            <div class="progress-fill" id="progressFill"></div>
          </div>
          <span id="progressCount">0 / 0</span>
        </div>
      </div>

      <div id="feedList" class="feed-list" role="listbox" aria-label="全部资讯"></div>
    </aside>

    <!-- Right Seamless Reading Area -->
    <div id="readerShell" class="reader-shell">
      <div id="readerToolbar" class="reader-toolbar">
        <div class="toolbar-left">
          <button id="mobileBack" class="ghost-btn mobile-back" type="button">
            <svg width="17" height="17" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M10 3.2 5.2 8l4.8 4.8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
            <span>列表</span>
          </button>
          <button id="tocToolbarBtn" class="ghost-btn" type="button" aria-expanded="false" style="display:none;">
            <svg width="17" height="17" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M2.5 4h11M2.5 8h11M2.5 12h7.5" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/>
            </svg>
            <span>目录</span>
          </button>
        </div>

        <div class="toolbar-right">
          <div id="articleActions" style="display:inline-flex;align-items:center;gap:4px;"></div>
          <span class="toolbar-divider" aria-hidden="true"></span>
          <button id="themeToggle" class="ghost-btn icon-only" type="button" aria-label="切换深色模式" title="切换外观"></button>
          <a class="ghost-btn icon-only opml-btn" href="feeds.opml" download="feeds.opml" aria-label="导出 OPML" title="导出 OPML">
            <svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M8 2.5v7.5m0 0L5 7m3 3 3-3M3 12.8h10" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </a>
        </div>
      </div>

      <div id="readerBody" class="reader-body">
        <aside id="tocDrawer" class="toc-drawer" aria-label="章节目录"></aside>
        <div id="drawerScrim" class="drawer-scrim"></div>
        <main id="reader" class="reader" aria-label="正文阅读区">
          <div id="readerContent"></div>
        </main>
      </div>
    </div>
  </div>

  <!-- Floating Jargon Annotation Popover -->
  <div id="termPopover" class="term-popover" role="dialog" aria-modal="false" aria-label="术语注释">
    <div class="term-pop-head">
      <div id="termPopTitle" class="term-pop-title"></div>
      <button id="termPopClose" class="term-pop-close" type="button" aria-label="关闭注释">
        <svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>
        </svg>
      </button>
    </div>
    <p id="termPopBody" class="term-pop-body"></p>
  </div>

  <!-- Image Click-to-Zoom Lightbox -->
  <div id="imgLightbox" class="img-lightbox" role="dialog" aria-modal="true" aria-label="图片放大预览">
    <img id="imgLightboxImg" alt="" referrerpolicy="no-referrer" />
    <div id="imgLightboxCap" class="img-lightbox-cap"></div>
  </div>

  <script id="digests-data" type="application/json">__DIGESTS_JSON__</script>
  <script>
    (function () {
      const DIGESTS = JSON.parse(document.getElementById("digests-data").textContent || "[]");
      const STORE_KEY = "signal_desk_state_v1";
      const THEME_KEY = "signal_desk_theme_v1";

      const CAT_SHORT = {
        ai_engineering: "AI 工程",
        indie_business: "独立商业",
        macro_wealth: "宏观财富",
        humanities: "人文社科",
      };

      const ICONS = {
        moon: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M13.2 9.9A5.5 5.5 0 0 1 6.1 2.8a5.5 5.5 0 1 0 7.1 7.1Z" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round"/></svg>',
        sun: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="3" stroke="currentColor" stroke-width="1.75"/><path d="M8 1.6v1.5M8 12.9v1.5M1.6 8h1.5M12.9 8h1.5M3.5 3.5l1.1 1.1M11.4 11.4l1.1 1.1M12.5 3.5l-1.1 1.1M4.6 11.4l-1.1 1.1" stroke="currentColor" stroke-width="1.65" stroke-linecap="round"/></svg>',
        check: '<svg width="17" height="17" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.2 8.4 6.5 11.7 12.8 4.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        checkCircle: '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" fill="currentColor" opacity="0.18"/><path d="M5.2 8.2 7.2 10.2 11 6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        circle: '<svg width="17" height="17" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.6" stroke="currentColor" stroke-width="1.75"/></svg>',
        external: '<svg width="17" height="17" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M6.5 3.5h6v6M12.5 3.5 6.5 9.5M10.5 10.5v2h-7v-7h2" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        prev: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        next: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        close: '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/></svg>',
      };

      function loadState() {
        try {
          const parsed = JSON.parse(localStorage.getItem(STORE_KEY) || "{}");
          return {
            readL1: parsed.readL1 || {},
            doneL2: parsed.doneL2 || {},
          };
        } catch (e) {
          return { readL1: {}, doneL2: {} };
        }
      }

      function saveState() {
        try {
          localStorage.setItem(STORE_KEY, JSON.stringify(state));
        } catch (e) {}
      }

      function escapeHtml(str) {
        return String(str == null ? "" : str)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;")
          .replace(/'/g, "&#39;");
      }

      function safeUrl(url) {
        const s = String(url || "").trim();
        if (/^https?:\\/\\//i.test(s)) return s;
        return "#";
      }

      // Pure vector SVG 5-star rating renderer (0.5 steps, zero emojis, zero clipPath IDs)
      function renderStarsHtml(rating, size) {
        const raw = Number(rating);
        if (!Number.isFinite(raw) || raw <= 0) return "";
        const score = Math.max(0.5, Math.min(5, Math.round(raw * 2) / 2));
        const px = size || 13;
        const fullPath = "M8 1.3L9.69 5.87L14.56 6.07L10.74 9.09L12.06 13.78L8 11.08L3.94 13.78L5.26 9.09L1.44 6.07L6.31 5.87Z";
        const halfPath = "M8 1.3L6.31 5.87L1.44 6.07L5.26 9.09L3.94 13.78L8 11.08Z";
        let stars = "";
        for (let i = 1; i <= 5; i++) {
          if (score >= i) {
            stars += '<svg class="rating-star" width="' + px + '" height="' + px + '" viewBox="0 0 16 16" aria-hidden="true"><path d="' + fullPath + '" fill="var(--star-fill)"/></svg>';
          } else if (score >= i - 0.5) {
            stars += '<svg class="rating-star" width="' + px + '" height="' + px + '" viewBox="0 0 16 16" aria-hidden="true"><path d="' + fullPath + '" fill="var(--star-empty)"/><path d="' + halfPath + '" fill="var(--star-fill)"/></svg>';
          } else {
            stars += '<svg class="rating-star" width="' + px + '" height="' + px + '" viewBox="0 0 16 16" aria-hidden="true"><path d="' + fullPath + '" fill="var(--star-empty)"/></svg>';
          }
        }
        const label = "评分 " + score.toFixed(1) + " / 5";
        return (
          '<span class="rating" title="' + label + '" aria-label="' + label + '">' +
            '<span class="rating-stars" aria-hidden="true">' + stars + "</span>" +
            '<span class="rating-num">' + score.toFixed(1) + "</span>" +
          "</span>"
        );
      }

      // XSS-safe inline jargon annotation renderer (longest match first, no nested tags)
      function renderAnnotatedHtml(text, glossary) {
        const src = String(text == null ? "" : text);
        if (!glossary || !glossary.length || !src) return escapeHtml(src);

        const needles = glossary
          .map(function (g, idx) {
            return { idx: idx, match: String((g.match || g.term || "")).trim() };
          })
          .filter(function (x) { return x.match.length >= 2; })
          .sort(function (a, b) { return b.match.length - a.match.length; });

        if (!needles.length) return escapeHtml(src);

        // Find non-overlapping matches
        const spans = [];
        for (let i = 0; i < needles.length; i++) {
          const n = needles[i];
          const pos = src.indexOf(n.match);
          if (pos === -1) continue;
          const end = pos + n.match.length;
          let overlaps = false;
          for (let j = 0; j < spans.length; j++) {
            if (pos < spans[j].end && end > spans[j].start) {
              overlaps = true;
              break;
            }
          }
          if (!overlaps) {
            spans.push({ start: pos, end: end, idx: n.idx, text: n.match });
          }
        }
        if (!spans.length) return escapeHtml(src);
        spans.sort(function (a, b) { return a.start - b.start; });

        let out = "";
        let cursor = 0;
        for (let k = 0; k < spans.length; k++) {
          const sp = spans[k];
          out += escapeHtml(src.slice(cursor, sp.start));
          out += '<button type="button" class="term-inline" data-term-idx="' + sp.idx + '">' + escapeHtml(sp.text) + "</button>";
          cursor = sp.end;
        }
        out += escapeHtml(src.slice(cursor));
        return out;
      }

      const state = loadState();
      let currentDate = DIGESTS.length ? DIGESTS[0].date : "";
      let selectedKey = "";
      let tocOpen = false;
      let activeGlossary = [];
      let activeTermBtn = null;
      let hoverCloseTimer = null;

      const workspace = document.getElementById("workspace");
      const dateBtn = document.getElementById("dateBtn");
      const dateBtnText = document.getElementById("dateBtnText");
      const dateMenu = document.getElementById("dateMenu");
      const progressTrack = document.getElementById("progressTrack");
      const progressFill = document.getElementById("progressFill");
      const progressCount = document.getElementById("progressCount");
      const feedListEl = document.getElementById("feedList");
      const readerToolbar = document.getElementById("readerToolbar");
      const tocToolbarBtn = document.getElementById("tocToolbarBtn");
      const articleActions = document.getElementById("articleActions");
      const themeToggle = document.getElementById("themeToggle");
      const readerBody = document.getElementById("readerBody");
      const tocDrawer = document.getElementById("tocDrawer");
      const drawerScrim = document.getElementById("drawerScrim");
      const readerEl = document.getElementById("reader");
      const readerContent = document.getElementById("readerContent");
      const mobileBack = document.getElementById("mobileBack");
      const termPopover = document.getElementById("termPopover");
      const termPopTitle = document.getElementById("termPopTitle");
      const termPopBody = document.getElementById("termPopBody");
      const termPopClose = document.getElementById("termPopClose");
      const imgLightbox = document.getElementById("imgLightbox");
      const imgLightboxImg = document.getElementById("imgLightboxImg");
      const imgLightboxCap = document.getElementById("imgLightboxCap");

      function closeLightbox() {
        imgLightbox.classList.remove("open");
        imgLightboxImg.removeAttribute("src");
        imgLightboxCap.textContent = "";
      }

      function openLightbox(src, caption) {
        const safe = safeUrl(src);
        if (!safe || safe === "#") return;
        imgLightboxImg.src = safe;
        imgLightboxImg.alt = caption || "";
        imgLightboxCap.textContent = caption || "";
        imgLightboxCap.style.display = caption ? "block" : "none";
        imgLightbox.classList.add("open");
      }

      imgLightbox.addEventListener("click", closeLightbox);

      function renderFigureHtml(img) {
        if (!img || !img.url) return "";
        const safe = safeUrl(img.url);
        if (!safe || safe === "#") return "";
        const cap = String(img.caption || "").trim();
        return (
          '<figure class="article-figure">' +
            '<div class="article-figure-frame">' +
              '<img src="' + escapeHtml(safe) + '" alt="' + escapeHtml(cap) + '" ' +
              'loading="lazy" decoding="async" referrerpolicy="no-referrer" ' +
              'data-zoom-src="' + escapeHtml(safe) + '" data-zoom-cap="' + escapeHtml(cap) + '" ' +
              'onerror="var f=this.closest(\\'figure\\');if(f)f.remove();" />' +
            "</div>" +
            (cap ? '<figcaption class="article-figcaption">' + escapeHtml(cap) + "</figcaption>" : "") +
          "</figure>"
        );
      }

      function itemKey(date, id) {
        return date + "::" + id;
      }

      function isEntryDone(entry) {
        return entry.kind === "l1" ? !!state.readL1[entry.key] : !!state.doneL2[entry.key];
      }

      function toggleDone(entry) {
        if (entry.kind === "l1") {
          state.readL1[entry.key] = !state.readL1[entry.key];
          if (!state.readL1[entry.key]) delete state.readL1[entry.key];
        } else {
          state.doneL2[entry.key] = !state.doneL2[entry.key];
          if (!state.doneL2[entry.key]) delete state.doneL2[entry.key];
        }
        saveState();
      }

      function cancelHoverClose() {
        if (hoverCloseTimer) {
          clearTimeout(hoverCloseTimer);
          hoverCloseTimer = null;
        }
      }

      function scheduleHoverClose() {
        cancelHoverClose();
        hoverCloseTimer = setTimeout(closeTermPopover, 140);
      }

      function closeTermPopover() {
        cancelHoverClose();
        termPopover.classList.remove("open");
        if (activeTermBtn) {
          activeTermBtn.classList.remove("is-open");
          activeTermBtn = null;
        }
      }

      function openTermPopover(btn, idx, toggleIfSame) {
        const entry = activeGlossary[idx];
        if (!entry) return;
        cancelHoverClose();
        if (toggleIfSame && activeTermBtn === btn && termPopover.classList.contains("open")) {
          closeTermPopover();
          return;
        }
        if (activeTermBtn && activeTermBtn !== btn) {
          activeTermBtn.classList.remove("is-open");
        }
        activeTermBtn = btn;
        btn.classList.add("is-open");
        termPopTitle.textContent = entry.term || entry.match || "";
        termPopBody.textContent = entry.explain || "";
        termPopover.classList.add("open");

        // Position near hovered/clicked button, clamped to viewport
        const rect = btn.getBoundingClientRect();
        const popW = termPopover.offsetWidth || 320;
        const popH = termPopover.offsetHeight || 120;
        let left = rect.left + rect.width / 2 - popW / 2;
        left = Math.max(12, Math.min(window.innerWidth - popW - 12, left));
        let top = rect.bottom + 8;
        if (top + popH > window.innerHeight - 12) {
          top = Math.max(12, rect.top - popH - 8);
        }
        termPopover.style.left = left + "px";
        termPopover.style.top = top + "px";
      }

      termPopover.addEventListener("mouseenter", cancelHoverClose);
      termPopover.addEventListener("mouseleave", scheduleHoverClose);

      function setTocOpen(open) {
        tocOpen = !!open;
        tocDrawer.classList.toggle("open", tocOpen);
        readerBody.classList.toggle("drawer-open", tocOpen);
        tocToolbarBtn.classList.toggle("active", tocOpen);
        tocToolbarBtn.setAttribute("aria-expanded", tocOpen ? "true" : "false");
      }

      function applyTheme(theme) {
        document.documentElement.setAttribute("data-theme", theme);
        themeToggle.innerHTML = theme === "dark" ? ICONS.sun : ICONS.moon;
        themeToggle.setAttribute("aria-label", theme === "dark" ? "切换浅色模式" : "切换深色模式");
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.setAttribute("content", theme === "dark" ? "#121214" : "#F6F6F8");
        try { localStorage.setItem(THEME_KEY, theme); } catch (e) {}
      }

      const savedTheme = (function () {
        try { return localStorage.getItem(THEME_KEY) || "light"; } catch (e) { return "light"; }
      })();
      applyTheme(savedTheme);

      themeToggle.addEventListener("click", function () {
        const cur = document.documentElement.getAttribute("data-theme") || "light";
        applyTheme(cur === "dark" ? "light" : "dark");
      });

      function closeDateMenu() {
        dateMenu.classList.remove("open");
        dateBtn.setAttribute("aria-expanded", "false");
      }

      function renderDateMenu() {
        dateBtnText.textContent = currentDate || "无期数";
        dateMenu.innerHTML = DIGESTS.map(function (d) {
          const sel = d.date === currentDate;
          return (
            '<button class="popover-item' + (sel ? " selected" : "") + '" data-pick-date="' + escapeHtml(d.date) + '" type="button" role="option" aria-selected="' + (sel ? "true" : "false") + '">' +
              "<span>" + escapeHtml(d.date) + "</span>" +
              (sel ? ICONS.check : "") +
            "</button>"
          );
        }).join("");
        dateMenu.querySelectorAll("[data-pick-date]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            currentDate = btn.dataset.pickDate;
            selectedKey = "";
            setTocOpen(false);
            closeDateMenu();
            closeTermPopover();
            workspace.classList.remove("mobile-reading");
            render();
            readerEl.scrollTop = 0;
          });
        });
      }

      dateBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        closeTermPopover();
        const open = dateMenu.classList.toggle("open");
        dateBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });

      tocToolbarBtn.addEventListener("click", function () {
        closeTermPopover();
        setTocOpen(!tocOpen);
      });
      drawerScrim.addEventListener("click", function () { setTocOpen(false); });
      termPopClose.addEventListener("click", closeTermPopover);

      document.addEventListener("click", function (ev) {
        closeDateMenu();
        if (termPopover.classList.contains("open") && !termPopover.contains(ev.target) && !ev.target.closest(".term-inline")) {
          closeTermPopover();
        }
      });

      readerEl.addEventListener("scroll", function () {
        readerToolbar.classList.toggle("is-scrolled", readerEl.scrollTop > 12);
        closeTermPopover();
      });

      mobileBack.addEventListener("click", function () {
        setTocOpen(false);
        closeTermPopover();
        workspace.classList.remove("mobile-reading");
      });

      function getCurrentDigest() {
        return DIGESTS.find(function (d) { return d.date === currentDate; }) || DIGESTS[0] || null;
      }

      function buildDigestEntries(digest) {
        if (!digest) return [];
        const l1 = (digest.l1_briefing || []).map(function (it) {
          return { digestDate: digest.date, kind: "l1", key: itemKey(digest.date, it.id), item: it };
        });
        const l2 = (digest.l2_deep_reads || []).map(function (it) {
          return { digestDate: digest.date, kind: "l2", key: itemKey(digest.date, it.id), item: it };
        });
        return l1.concat(l2);
      }

      function updateProgress(entries) {
        const done = entries.filter(isEntryDone).length;
        const pct = entries.length ? Math.round((done / entries.length) * 100) : 0;
        progressFill.style.width = pct + "%";
        progressTrack.setAttribute("aria-valuenow", String(pct));
        progressCount.textContent = done + " / " + entries.length;
      }

      function renderRowHtml(entry) {
        const it = entry.item;
        const isActive = entry.key === selectedKey;
        const isDone = isEntryDone(entry);
        const isDeep = entry.kind === "l2";
        const catLabel = CAT_SHORT[it.category] || it.category_label;
        const teaserHtml = isDeep && it.core_thesis
          ? '<div class="row-teaser">' + escapeHtml(it.core_thesis) + "</div>"
          : "";
        return (
          '<button class="feed-row' + (isActive ? " active" : "") + (isDone ? " is-done" : "") + '" ' +
            'data-select-key="' + escapeHtml(entry.key) + '" type="button" role="option" aria-selected="' + (isActive ? "true" : "false") + '">' +
            '<div class="row-title">' +
              '<span class="tag row-inline-tag tag-' + escapeHtml(it.category) + '">' + escapeHtml(catLabel) + "</span>" +
              escapeHtml(it.title_zh) +
            "</div>" +
            teaserHtml +
            '<div class="row-bottom">' +
              '<span class="row-source-wrap">' +
                '<span class="row-source">' + escapeHtml(it.source) + "</span>" +
                (isDone ? '<span class="flag-done" aria-label="已读">' + ICONS.checkCircle + "</span>" : "") +
              "</span>" +
              renderStarsHtml(it.rating, 13) +
            "</div>" +
          "</button>"
        );
      }

      function renderFeedList(entries) {
        const l1 = entries.filter(function (e) { return e.kind === "l1"; });
        const l2 = entries.filter(function (e) { return e.kind === "l2"; });
        let html = "";
        if (l1.length) {
          html += '<div class="list-split" role="presentation">简报</div>';
          html += l1.map(renderRowHtml).join("");
        }
        if (l2.length) {
          html += '<div class="list-split' + (l1.length ? " is-second" : "") + '" role="presentation">长文</div>';
          html += l2.map(renderRowHtml).join("");
        }
        feedListEl.innerHTML = html || '<div class="empty-state">暂无资讯</div>';

        feedListEl.querySelectorAll("[data-select-key]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            selectedKey = btn.dataset.selectKey;
            closeTermPopover();
            workspace.classList.add("mobile-reading");
            render();
            readerEl.scrollTop = 0;
            readerToolbar.classList.remove("is-scrolled");
          });
        });
      }

      function renderToolbarActions(entries, idx) {
        if (!entries.length) {
          articleActions.innerHTML = "";
          return;
        }
        const entry = entries[idx];
        const it = entry.item;
        const isDone = isEntryDone(entry);
        const doneText = entry.kind === "l1" ? (isDone ? "已读" : "标记已读") : (isDone ? "已消化" : "标记已消化");
        const discBtn = it.discussion_url
          ? '<a class="ghost-btn" href="' + safeUrl(it.discussion_url) + '" target="_blank" rel="noopener noreferrer">' + ICONS.external + '<span class="tb-label">HN</span></a>'
          : "";
        articleActions.innerHTML =
          '<button class="ghost-btn icon-only" data-nav="prev" type="button" aria-label="上一篇" title="上一篇"' + (idx <= 0 ? " disabled" : "") + ">" + ICONS.prev + "</button>" +
          '<button class="ghost-btn icon-only" data-nav="next" type="button" aria-label="下一篇" title="下一篇"' + (idx >= entries.length - 1 ? " disabled" : "") + ">" + ICONS.next + "</button>" +
          '<button class="ghost-btn status-btn' + (isDone ? " is-done" : "") + '" data-toggle-done="1" type="button">' +
            (isDone ? ICONS.check : ICONS.circle) + "<span>" + doneText + "</span>" +
          "</button>" +
          '<a class="ghost-btn" href="' + safeUrl(it.url) + '" target="_blank" rel="noopener noreferrer">' +
            ICONS.external + '<span class="tb-label">原文</span>' +
          "</a>" +
          discBtn;

        const doneBtn = articleActions.querySelector("[data-toggle-done]");
        if (doneBtn) {
          doneBtn.addEventListener("click", function () {
            toggleDone(entry);
            render();
          });
        }
        articleActions.querySelectorAll("[data-nav]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            const target = btn.dataset.nav === "prev" ? idx - 1 : idx + 1;
            if (target >= 0 && target < entries.length) {
              selectedKey = entries[target].key;
              closeTermPopover();
              render();
              readerEl.scrollTop = 0;
              readerToolbar.classList.remove("is-scrolled");
            }
          });
        });
      }

      function renderTocDrawer(sections) {
        if (!sections.length) {
          tocDrawer.innerHTML = "";
          tocToolbarBtn.style.display = "none";
          setTocOpen(false);
          return;
        }
        tocToolbarBtn.style.display = "inline-flex";
        tocDrawer.innerHTML =
          '<div class="toc-drawer-inner">' +
            '<div class="toc-drawer-head">' +
              '<span class="toc-drawer-title">目录</span>' +
              '<button id="tocCloseBtn" class="toc-close" type="button" aria-label="收起目录">' + ICONS.close + "</button>" +
            "</div>" +
            '<ul class="toc-list">' +
              sections.map(function (sec, i) {
                return '<li><a class="toc-link" href="#sec-' + i + '">' + escapeHtml(sec.heading) + "</a></li>";
              }).join("") +
            "</ul>" +
          "</div>";
        const closeBtn = document.getElementById("tocCloseBtn");
        if (closeBtn) {
          closeBtn.addEventListener("click", function () { setTocOpen(false); });
        }
        tocDrawer.querySelectorAll(".toc-link").forEach(function (link) {
          link.addEventListener("click", function () {
            if (window.innerWidth <= 1120) setTocOpen(false);
          });
        });
      }

      function renderReader(entries) {
        if (!entries.length) {
          articleActions.innerHTML = "";
          renderTocDrawer([]);
          activeGlossary = [];
          readerContent.innerHTML = '<div class="empty-state">暂无可显示内容</div>';
          return;
        }
        let idx = entries.findIndex(function (e) { return e.key === selectedKey; });
        if (idx === -1) {
          idx = 0;
          selectedKey = entries[0].key;
        }
        const entry = entries[idx];
        const it = entry.item;
        const catLabel = CAT_SHORT[it.category] || it.category_label;
        const sections = entry.kind === "l2" ? (it.deep_breakdown || []) : [];
        activeGlossary = it.glossary || [];

        renderToolbarActions(entries, idx);
        renderTocDrawer(sections);

        const mobileMetaHtml =
          '<div class="article-meta article-meta-mobile">' +
            '<span class="tag tag-' + escapeHtml(it.category) + '">' + escapeHtml(catLabel) + "</span>" +
            "<span>" + escapeHtml(it.source) + "</span>" +
            "<span>" + escapeHtml(it.published) + "</span>" +
            renderStarsHtml(it.rating, 14) +
          "</div>";
        const dateHtml = it.published
          ? '<div class="article-date">' + escapeHtml(it.published) + "</div>"
          : "";

        if (entry.kind === "l1") {
          const l1Imgs = Array.isArray(it.images) ? it.images.filter(function (x) { return x && x.url; }) : [];
          let bodyHtml = "";
          if (Array.isArray(it.paragraphs) && it.paragraphs.length) {
            it.paragraphs.forEach(function (p, pi) {
              bodyHtml += '<p class="prose-para">' + renderAnnotatedHtml(p, activeGlossary) + "</p>";
              if (pi === 0 && l1Imgs[0]) bodyHtml += renderFigureHtml(l1Imgs[0]);
              if (pi === 1 && l1Imgs[1]) bodyHtml += renderFigureHtml(l1Imgs[1]);
            });
            if (it.paragraphs.length === 1 && l1Imgs[1]) {
              bodyHtml += renderFigureHtml(l1Imgs[1]);
            }
            for (let li = 2; li < l1Imgs.length; li++) {
              bodyHtml += renderFigureHtml(l1Imgs[li]);
            }
          } else {
            bodyHtml =
              '<p class="prose-para">' + renderAnnotatedHtml(it.what_is_new || "", activeGlossary) + "</p>" +
              (l1Imgs[0] ? renderFigureHtml(l1Imgs[0]) : "") +
              '<p class="prose-para">' + renderAnnotatedHtml(it.why_better || "", activeGlossary) + "</p>" +
              (l1Imgs[1] ? renderFigureHtml(l1Imgs[1]) : "");
          }
          const takeawayHtml = it.takeaway_for_me
            ? '<div class="callout-card blue"><h3 class="callout-title">延伸观察</h3><p>' + escapeHtml(it.takeaway_for_me) + "</p></div>"
            : "";

          readerContent.innerHTML =
            '<article class="article-wrap">' +
              mobileMetaHtml +
              '<h1 class="article-title">' + escapeHtml(it.title_zh) + "</h1>" +
              dateHtml +
              '<hr class="article-rule" />' +
              bodyHtml +
              '<hr class="end-rule" />' +
              takeawayHtml +
            "</article>";
        } else {
          const secImgUrls = {};
          sections.forEach(function (sec) {
            if (sec && sec.image && sec.image.url) secImgUrls[sec.image.url] = true;
          });
          const coverHtml = it.cover_image && it.cover_image.url && !secImgUrls[it.cover_image.url]
            ? renderFigureHtml(it.cover_image)
            : "";
          const sectionsHtml = sections.map(function (sec, i) {
            const paras = String(sec.content || "")
              .split(/\\n+/)
              .map(function (s) { return s.trim(); })
              .filter(Boolean)
              .map(function (p) {
                return '<p class="prose-para">' + renderAnnotatedHtml(p, activeGlossary) + "</p>";
              })
              .join("");
            const secFig = sec.image ? renderFigureHtml(sec.image) : "";
            return (
              '<section id="sec-' + i + '" class="prose-section">' +
                "<h2>" + escapeHtml(sec.heading) + "</h2>" +
                paras +
                secFig +
              "</section>"
            );
          }).join("");
          const quotes = it.key_quotes || [];
          const quotesHtml = quotes.length
            ? '<section class="sub-panel"><h3 class="sub-panel-title">双语金句</h3>' +
                quotes.map(function (q) {
                  return (
                    '<div class="quote-block">' +
                      '<p class="quote-zh">' + escapeHtml(q.zh) + "</p>" +
                      '<p class="quote-en">“' + escapeHtml(q.en) + "”</p>" +
                    "</div>"
                  );
                }).join("") +
              "</section>"
            : "";

          readerContent.innerHTML =
            '<article class="article-wrap">' +
              mobileMetaHtml +
              '<h1 class="article-title">' + escapeHtml(it.title_zh) + "</h1>" +
              dateHtml +
              '<hr class="article-rule" />' +
              '<p class="core-thesis">' + renderAnnotatedHtml(it.core_thesis, activeGlossary) + "</p>" +
              '<div class="reason-box">' + escapeHtml(it.why_worth_slow_reading) + "</div>" +
              coverHtml +
              sectionsHtml +
              '<hr class="end-rule" />' +
              '<div class="callout-card warm">' +
                '<h3 class="callout-title">延伸思考</h3>' +
                "<p>" + escapeHtml(it.reflection_question) + "</p>" +
              "</div>" +
              quotesHtml +
            "</article>";

          tocDrawer.classList.toggle("open", tocOpen);
          readerBody.classList.toggle("drawer-open", tocOpen);
          tocToolbarBtn.classList.toggle("active", tocOpen);
          tocToolbarBtn.setAttribute("aria-expanded", tocOpen ? "true" : "false");
        }

        // Bind click-to-zoom on inline figures
        readerContent.querySelectorAll("[data-zoom-src]").forEach(function (imgEl) {
          imgEl.addEventListener("click", function () {
            openLightbox(imgEl.dataset.zoomSrc, imgEl.dataset.zoomCap || "");
          });
        });

        // Bind inline hover + click jargon annotations
        readerContent.querySelectorAll(".term-inline").forEach(function (btn) {
          const termIdx = Number(btn.dataset.termIdx);
          btn.addEventListener("mouseenter", function () {
            openTermPopover(btn, termIdx, false);
          });
          btn.addEventListener("mouseleave", scheduleHoverClose);
          btn.addEventListener("click", function (ev) {
            ev.stopPropagation();
            openTermPopover(btn, termIdx, true);
          });
        });
      }

      function render() {
        const digest = getCurrentDigest();
        if (!digest) {
          readerContent.innerHTML = '<div class="empty-state">暂无简报数据</div>';
          return;
        }
        renderDateMenu();
        const entries = buildDigestEntries(digest);
        if (entries.length && !entries.some(function (e) { return e.key === selectedKey; })) {
          selectedKey = entries[0].key;
        }
        updateProgress(entries);
        renderFeedList(entries);
        renderReader(entries);
      }

      window.addEventListener("resize", closeTermPopover);

      document.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape") {
          closeLightbox();
          closeDateMenu();
          closeTermPopover();
          if (tocOpen) setTocOpen(false);
          return;
        }
        const tag = (ev.target && ev.target.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea" || tag === "select" || ev.metaKey || ev.ctrlKey || ev.altKey) {
          return;
        }
        const digest = getCurrentDigest();
        if (!digest) return;
        const entries = buildDigestEntries(digest);
        if (!entries.length) return;
        let idx = entries.findIndex(function (e) { return e.key === selectedKey; });
        if (idx === -1) idx = 0;
        const key = ev.key.toLowerCase();

        if (key === "j" || ev.key === "ArrowDown") {
          if (idx < entries.length - 1) {
            ev.preventDefault();
            selectedKey = entries[idx + 1].key;
            closeTermPopover();
            render();
            readerEl.scrollTop = 0;
            readerToolbar.classList.remove("is-scrolled");
          }
        } else if (key === "k" || ev.key === "ArrowUp") {
          if (idx > 0) {
            ev.preventDefault();
            selectedKey = entries[idx - 1].key;
            closeTermPopover();
            render();
            readerEl.scrollTop = 0;
            readerToolbar.classList.remove("is-scrolled");
          }
        } else if (key === "m") {
          ev.preventDefault();
          toggleDone(entries[idx]);
          render();
        }
      });

      render();
    })();
  </script>
</body>
</html>
"""


def main() -> None:
    DIGESTS_DIR.mkdir(parents=True, exist_ok=True)
    SITE_DIR.mkdir(parents=True, exist_ok=True)

    digests: list[dict] = []
    for path in sorted(DIGESTS_DIR.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if "date" not in data:
                data["date"] = path.stem
            digests.append(data)
        except Exception as exc:
            print(f"Skipping invalid digest {path}: {exc}")

    digests.sort(key=lambda d: d.get("date", ""), reverse=True)
    embedded_json = json.dumps(digests, ensure_ascii=False).replace("</", "<\\/")
    html_out = HTML_TEMPLATE.replace("__DIGESTS_JSON__", embedded_json)
    (SITE_DIR / "index.html").write_text(html_out, encoding="utf-8")

    manifest = {
        "name": "Signal Desk",
        "short_name": "Signal Desk",
        "start_url": "./index.html",
        "display": "standalone",
        "background_color": "#F6F6F8",
        "theme_color": "#F6F6F8",
        "lang": "zh-CN",
    }
    (SITE_DIR / "manifest.webmanifest").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if OPML_SRC.exists():
        shutil.copy2(OPML_SRC, SITE_DIR / "feeds.opml")

    (SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")

    print(f"Built {SITE_DIR / 'index.html'} with {len(digests)} issue(s).")


if __name__ == "__main__":
    main()
