#!/usr/bin/env python3
"""SEO Audit MCP server.

Gives any MCP-aware AI agent (Claude Code, Claude Desktop, Cursor, ...) a set of
fast, dependency-light SEO checks for any live URL: on-page tags, robots.txt,
sitemap validity, canonical health, and an AI-crawler access check for GEO
(Generative Engine Optimization).

No API keys. No crawling budgets. Just point it at a URL and ask.

Built by Cloudcoder — https://cloudcoder.dev
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from mcp.server.fastmcp import FastMCP

UA = "seo-audit-mcp/1.0 (+https://github.com/cyber-kani/seo-audit-mcp)"
AI_CRAWLERS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-Web",
               "anthropic-ai", "PerplexityBot", "Google-Extended", "Applebot-Extended",
               "cohere-ai", "meta-externalagent"]

mcp = FastMCP(
    "seo-audit",
    instructions=(
        "Fast SEO and GEO checks for any URL. Tools: audit_page (title, meta, "
        "headings, canonical, Open Graph, word count), check_robots (fetch and "
        "summarize robots.txt), check_sitemap (validate a sitemap.xml), "
        "check_ai_crawler_access (are AI search bots allowed?). All read-only."
    ),
)


def _fetch(url: str, timeout: int = 20) -> tuple[int, dict, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read().decode("utf-8", "replace") if e.fp else ""
    except Exception as e:
        return 0, {}, f"__error__: {e}"


def _norm(url: str) -> str:
    if "://" not in url:
        url = "https://" + url
    return url


class _Extract(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self._in_title = False
        self.metas = []
        self.h1 = []
        self.h2 = []
        self._cur = None
        self._buf = []
        self.canonical = ""
        self.text_len = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            self.metas.append(a)
        elif tag == "link" and a.get("rel", "").lower() == "canonical":
            self.canonical = a.get("href", "")
        elif tag in ("h1", "h2"):
            self._cur = tag
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2") and self._cur == tag:
            text = " ".join(self._buf).strip()
            if text:
                (self.h1 if tag == "h1" else self.h2).append(text)
            self._cur = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._cur:
            self._buf.append(data)
        self.text_len += len(data.strip())


@mcp.tool()
def audit_page(url: str) -> str:
    """Audit on-page SEO for a URL: title, meta description, canonical, Open Graph, H1/H2, word count.

    Args:
        url: the page URL to audit, e.g. example.com/page
    """
    url = _norm(url)
    status, headers, body = _fetch(url)
    if status == 0 or body.startswith("__error__"):
        return json.dumps({"ok": False, "url": url, "error": body})
    p = _Extract()
    try:
        p.feed(body)
    except Exception:
        pass
    title = re.sub(r"\s+", " ", p.title).strip()
    desc = next((m.get("content", "") for m in p.metas
                 if m.get("name", "").lower() == "description"), "")
    og = {m.get("property", "")[3:]: m.get("content", "") for m in p.metas
          if m.get("property", "").lower().startswith("og:")}
    robots_meta = next((m.get("content", "") for m in p.metas
                        if m.get("name", "").lower() == "robots"), "")
    issues = []
    if not title:
        issues.append("missing <title>")
    elif len(title) > 60:
        issues.append(f"title too long ({len(title)} chars, aim <=60)")
    elif len(title) < 30:
        issues.append(f"title short ({len(title)} chars)")
    if not desc:
        issues.append("missing meta description")
    elif len(desc) > 160:
        issues.append(f"meta description too long ({len(desc)} chars, aim <=160)")
    if len(p.h1) == 0:
        issues.append("no H1")
    elif len(p.h1) > 1:
        issues.append(f"multiple H1s ({len(p.h1)})")
    if not p.canonical:
        issues.append("no canonical link")
    if not og.get("title"):
        issues.append("no Open Graph title (weak social/AI preview)")
    return json.dumps({
        "ok": True, "url": url, "http_status": status,
        "title": title, "title_length": len(title),
        "meta_description": desc, "description_length": len(desc),
        "canonical": p.canonical,
        "robots_meta": robots_meta or "(none)",
        "h1": p.h1, "h2_count": len(p.h2),
        "open_graph": og,
        "approx_text_chars": p.text_len,
        "issues": issues or ["none — solid on-page basics"],
    }, indent=2)


@mcp.tool()
def check_robots(url: str) -> str:
    """Fetch and summarize a site's robots.txt: user-agents, disallow rules, sitemaps.

    Args:
        url: site URL or hostname, e.g. example.com
    """
    url = _norm(url)
    parsed = urllib.parse.urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    status, _, body = _fetch(robots_url)
    if status != 200:
        return json.dumps({"ok": False, "robots_url": robots_url, "http_status": status,
                           "note": "no robots.txt found (all crawling allowed by default)"})
    sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", body)
    agents = re.findall(r"(?im)^\s*user-agent:\s*(\S+)", body)
    disallows = re.findall(r"(?im)^\s*disallow:\s*(\S*)", body)
    return json.dumps({
        "ok": True, "robots_url": robots_url,
        "user_agents": sorted(set(agents)),
        "sitemaps": sitemaps,
        "disallow_count": len(disallows),
        "disallow_sample": disallows[:15],
    }, indent=2)


@mcp.tool()
def check_sitemap(sitemap_url: str) -> str:
    """Validate a sitemap.xml: URL count, lastmod freshness, common problems.

    Args:
        sitemap_url: full URL of the sitemap, e.g. example.com/sitemap.xml
    """
    sitemap_url = _norm(sitemap_url)
    status, headers, body = _fetch(sitemap_url)
    if status != 200:
        return json.dumps({"ok": False, "sitemap_url": sitemap_url, "http_status": status})
    is_index = "<sitemapindex" in body
    locs = re.findall(r"<loc>\s*(.*?)\s*</loc>", body)
    lastmods = re.findall(r"<lastmod>\s*(.*?)\s*</lastmod>", body)
    issues = []
    if not locs:
        issues.append("no <loc> entries found")
    if len(locs) > 50000:
        issues.append("over 50,000 URLs — split into multiple sitemaps")
    http_locs = [l for l in locs if l.startswith("http://")]
    if http_locs:
        issues.append(f"{len(http_locs)} URLs use http:// (should be https)")
    if not lastmods and not is_index:
        issues.append("no <lastmod> dates — add them so engines detect changes")
    return json.dumps({
        "ok": True, "sitemap_url": sitemap_url,
        "type": "sitemap index" if is_index else "urlset",
        "url_count": len(locs),
        "with_lastmod": len(lastmods),
        "newest_lastmod": max(lastmods) if lastmods else None,
        "content_type": headers.get("Content-Type", ""),
        "issues": issues or ["none — valid sitemap"],
    }, indent=2)


@mcp.tool()
def check_ai_crawler_access(url: str) -> str:
    """Check whether AI search crawlers (GPTBot, ClaudeBot, PerplexityBot, ...) are allowed.

    Critical for GEO / AI search visibility — if these are blocked, your content
    cannot be cited by ChatGPT, Claude, Perplexity or Google AI Overviews.

    Args:
        url: site URL or hostname, e.g. example.com
    """
    url = _norm(url)
    parsed = urllib.parse.urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    status, _, body = _fetch(robots_url)
    if status != 200:
        return json.dumps({"ok": True, "robots_url": robots_url,
                           "verdict": "all AI crawlers allowed (no robots.txt)",
                           "blocked": [], "allowed": AI_CRAWLERS})
    lines = body.splitlines()
    blocked, allowed = [], []
    for bot in AI_CRAWLERS:
        # find the block for this UA
        state, in_block, disallowed = None, False, False
        for ln in lines:
            m = re.match(r"(?i)\s*user-agent:\s*(\S+)", ln)
            if m:
                in_block = m.group(1).lower() in (bot.lower(), "*")
                if m.group(1) == bot:
                    in_block = True
            elif in_block:
                d = re.match(r"(?i)\s*disallow:\s*(\S*)", ln)
                if d and d.group(1).strip() == "/":
                    disallowed = True
        (blocked if disallowed else allowed).append(bot)
    return json.dumps({
        "ok": True, "robots_url": robots_url,
        "verdict": ("all major AI crawlers allowed" if not blocked
                    else f"{len(blocked)} AI crawlers BLOCKED — hurts AI search visibility"),
        "allowed": allowed, "blocked": blocked,
    }, indent=2)


if __name__ == "__main__":
    mcp.run()
