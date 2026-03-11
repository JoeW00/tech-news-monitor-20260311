#!/usr/bin/env python3
"""
Tech News Monitor — Scrape 13 tech news sources and produce a markdown report.

Sources (English):
  1. Hacker News          https://news.ycombinator.com/
  2. Stratechery           https://stratechery.com/           (paywall)
  3. Benedict Evans        https://www.ben-evans.com/newsletter
  4. The Information       https://www.theinformation.com/    (paywall)
  5. The Pragmatic Engineer https://blog.pragmaticengineer.com/
  6. High Scalability      http://highscalability.com/        (may be inactive)
  7. Papers We Love        https://paperswelove.org/
  8. Latent Space          https://www.latent.space/
  9. The Neuron            https://www.theneuron.ai/
 10. MIT Technology Review  https://www.technologyreview.com/
 11. Ars Technica          https://arstechnica.com/

Sources (Chinese):
 12. 數位時代 (Business Next) https://www.bnext.com.tw/
 13. 科技島 (TechNice)       https://www.technice.com.tw/

Usage:
    python tech_news_monitor.py
    python tech_news_monitor.py --output-dir ./reports
    python tech_news_monitor.py --sources "Hacker News" "Ars Technica"
    python tech_news_monitor.py --max-articles 10 --verbose
"""

import argparse
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,zh-TW;q=0.8,zh;q=0.7",
}

TIMEOUT_DEFAULT = 15  # seconds
MAX_RETRIES = 1
RETRY_DELAY = 3

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def fetch(url: str, timeout: int = TIMEOUT_DEFAULT) -> requests.Response:
    """GET with one retry on 5xx / timeout."""
    last_exc = None
    for attempt in range(1 + MAX_RETRIES):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=timeout)
            if resp.status_code >= 500 and attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
                continue
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
    raise last_exc  # type: ignore[misc]


def soup(url: str, timeout: int = TIMEOUT_DEFAULT) -> BeautifulSoup:
    resp = fetch(url, timeout)
    resp.encoding = resp.apparent_encoding or "utf-8"
    return BeautifulSoup(resp.text, "lxml")


def truncate(text: str | None, length: int = 200) -> str | None:
    if not text:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    return text[:length] + "…" if len(text) > length else text


# ---------------------------------------------------------------------------
# Per-source scrapers — each returns list[dict] with title, url, summary
# ---------------------------------------------------------------------------


def scrape_hackernews(max_articles: int = 30, **_) -> list[dict]:
    """Hacker News front page."""
    page = soup("https://news.ycombinator.com/")
    items = []
    for row in page.select("tr.athing"):
        title_el = row.select_one("td.title span.titleline > a")
        if not title_el:
            continue
        title = title_el.get_text(strip=True)
        url = title_el.get("href", "")
        if url.startswith("item?"):
            url = f"https://news.ycombinator.com/{url}"
        subtext = row.find_next_sibling("tr")
        score_el = subtext.select_one("span.score") if subtext else None
        score = score_el.get_text(strip=True) if score_el else ""
        comment_links = subtext.select("a") if subtext else []
        comments = ""
        for a in comment_links:
            t = a.get_text(strip=True)
            if "comment" in t or t == "discuss":
                comments = t
        summary = f"{score}" + (f" | {comments}" if comments else "")
        items.append({"title": title, "url": url, "summary": summary})
        if len(items) >= max_articles:
            break
    return items


def scrape_stratechery(max_articles: int = 15, **_) -> list[dict]:
    """Stratechery — paywall; scrape public titles."""
    page = soup("https://stratechery.com/")
    items = []
    seen = set()
    for a in page.select("a[href*='stratechery.com/2']"):
        title = a.get_text(strip=True)
        url = a.get("href", "")
        if not title or len(title) < 10 or url in seen:
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": "(paywall)"})
        if len(items) >= max_articles:
            break
    return items


def scrape_benedict_evans(max_articles: int = 10, **_) -> list[dict]:
    """Benedict Evans newsletter — often Cloudflare-protected."""
    page = soup("https://www.ben-evans.com/newsletter")
    items = []
    for a in page.select("a[href*='ben-evans.com']"):
        title = a.get_text(strip=True)
        if title and len(title) > 15:
            items.append({
                "title": title,
                "url": a.get("href", ""),
                "summary": None,
            })
            if len(items) >= max_articles:
                break
    if not items:
        items.append({
            "title": "Benedict Evans Newsletter",
            "url": "https://www.ben-evans.com/newsletter",
            "summary": "Site protected by Cloudflare challenge; visit directly.",
        })
    return items


def scrape_theinformation(max_articles: int = 15, **_) -> list[dict]:
    """The Information — paywall; extract headlines."""
    page = soup("https://www.theinformation.com/")
    items = []
    seen = set()
    for a in page.select("a[href*='/articles/'], a[href*='/briefings/'], a[href*='/newsletters/']"):
        title = a.get_text(strip=True)
        url = a.get("href", "")
        if not title or len(title) < 15 or title in seen:
            continue
        if url.startswith("/"):
            url = f"https://www.theinformation.com{url}"
        seen.add(title)
        items.append({"title": title, "url": url, "summary": "(paywall)"})
        if len(items) >= max_articles:
            break
    return items


def scrape_pragmatic_engineer(max_articles: int = 15, **_) -> list[dict]:
    """The Pragmatic Engineer blog."""
    page = soup("https://blog.pragmaticengineer.com/")
    items = []
    seen = set()
    for a in page.select("a[href*='pragmaticengineer.com/']"):
        url = a.get("href", "")
        title = a.get_text(strip=True)
        if (
            not title
            or len(title) < 15
            or url in seen
            or "/tag/" in url
            or url.endswith("/feed/")
            or url.endswith("/about/")
            or url.endswith("/contact/")
            or url.endswith("/now/")
            or "/books/" in url
        ):
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_highscalability(max_articles: int = 10, **_) -> list[dict]:
    """High Scalability — may be inactive."""
    page = soup("http://highscalability.com/")
    items = []
    seen = set()
    for a in page.select("a[href*='highscalability.com/']"):
        url = a.get("href", "")
        title = a.get_text(strip=True)
        if (
            not title
            or len(title) < 15
            or url in seen
            or "/page/" in url
            or url.rstrip("/") == "http://highscalability.com"
            or url.rstrip("/") == "https://highscalability.com"
        ):
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_paperswelove(max_articles: int = 10, **_) -> list[dict]:
    """Papers We Love — community talks."""
    page = soup("https://paperswelove.org/")
    items = []
    for el in page.select("h2 a, h3 a"):
        title = el.get_text(strip=True)
        url = el.get("href", "")
        if not title or len(title) < 10:
            continue
        if url.startswith("/"):
            url = f"https://paperswelove.org{url}"
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_latentspace(max_articles: int = 10, **_) -> list[dict]:
    """Latent Space (Substack)."""
    page = soup("https://www.latent.space/")
    items = []
    seen = set()
    for a in page.select("a[href*='latent.space/p/']"):
        url = a.get("href", "")
        title = a.get_text(strip=True)
        if not title or len(title) < 10 or url in seen:
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_theneuron(max_articles: int = 10, **_) -> list[dict]:
    """The Neuron AI newsletter."""
    page = soup("https://www.theneuron.ai/")
    items = []
    seen = set()
    for a in page.select("a[href*='theneuron.ai/']"):
        url = a.get("href", "")
        title = a.get_text(strip=True)
        if (
            not title
            or len(title) < 10
            or url in seen
            or "/podcasts" in url
            or "/top-tools" in url
            or "/courses" in url
            or "/terms" in url
            or "/privacy" in url
            or url.rstrip("/") == "https://www.theneuron.ai"
        ):
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_mit_tech_review(max_articles: int = 15, **_) -> list[dict]:
    """MIT Technology Review."""
    page = soup("https://www.technologyreview.com/")
    items = []
    seen = set()
    for a in page.select("a[href*='technologyreview.com/2']"):
        url = a.get("href", "")
        title = a.get_text(strip=True)
        if not title or len(title) < 15 or url in seen:
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_arstechnica(max_articles: int = 20, **_) -> list[dict]:
    """Ars Technica."""
    page = soup("https://arstechnica.com/")
    items = []
    seen = set()
    for heading in page.select("h2"):
        a = heading.find("a")
        if not a:
            continue
        url = a.get("href", "")
        title = a.get_text(strip=True)
        if not title or url in seen:
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


def scrape_bnext(max_articles: int = 15, **_) -> list[dict]:
    """數位時代 (Business Next) — Chinese."""
    page = soup("https://www.bnext.com.tw/")
    items = []
    seen = set()
    for heading in page.select("h2"):
        a = heading.find("a")
        title = heading.get_text(strip=True)
        url = a.get("href", "") if a else ""
        if not title or title in seen:
            continue
        if url and not url.startswith("http"):
            url = f"https://www.bnext.com.tw{url}"
        seen.add(title)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    # fallback: look for links with article patterns
    if not items:
        for a in page.select("a[href*='bnext.com.tw/article']"):
            title = a.get_text(strip=True)
            url = a.get("href", "")
            if title and len(title) > 10 and title not in seen:
                seen.add(title)
                items.append({"title": title, "url": url, "summary": None})
                if len(items) >= max_articles:
                    break
    return items


def scrape_technice(max_articles: int = 15, **_) -> list[dict]:
    """科技島 (TechNice) — Chinese."""
    page = soup("https://www.technice.com.tw/")
    items = []
    seen = set()
    for heading in page.select("h2"):
        a = heading.find("a")
        if not a:
            title = heading.get_text(strip=True)
            url = ""
        else:
            title = a.get_text(strip=True) or heading.get_text(strip=True)
            url = a.get("href", "")
        if not title or title in seen:
            continue
        seen.add(title)
        items.append({"title": title, "url": url, "summary": None})
        if len(items) >= max_articles:
            break
    return items


# ---------------------------------------------------------------------------
# Source registry
# ---------------------------------------------------------------------------

SOURCES = {
    "Hacker News": {
        "url": "https://news.ycombinator.com/",
        "scraper": scrape_hackernews,
    },
    "Stratechery": {
        "url": "https://stratechery.com/",
        "scraper": scrape_stratechery,
        "note": "Paywall",
    },
    "Benedict Evans": {
        "url": "https://www.ben-evans.com/newsletter",
        "scraper": scrape_benedict_evans,
    },
    "The Information": {
        "url": "https://www.theinformation.com/",
        "scraper": scrape_theinformation,
        "note": "Paywall",
    },
    "The Pragmatic Engineer": {
        "url": "https://blog.pragmaticengineer.com/",
        "scraper": scrape_pragmatic_engineer,
    },
    "High Scalability": {
        "url": "http://highscalability.com/",
        "scraper": scrape_highscalability,
        "note": "May be inactive",
    },
    "Papers We Love": {
        "url": "https://paperswelove.org/",
        "scraper": scrape_paperswelove,
        "note": "Community/repo",
    },
    "Latent Space": {
        "url": "https://www.latent.space/",
        "scraper": scrape_latentspace,
    },
    "The Neuron": {
        "url": "https://www.theneuron.ai/",
        "scraper": scrape_theneuron,
    },
    "MIT Technology Review": {
        "url": "https://www.technologyreview.com/",
        "scraper": scrape_mit_tech_review,
    },
    "Ars Technica": {
        "url": "https://arstechnica.com/",
        "scraper": scrape_arstechnica,
    },
    "數位時代 (Business Next)": {
        "url": "https://www.bnext.com.tw/",
        "scraper": scrape_bnext,
        "note": "Chinese",
    },
    "科技島 (TechNice)": {
        "url": "https://www.technice.com.tw/",
        "scraper": scrape_technice,
        "note": "Chinese",
    },
}

# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def run_scraper(name: str, info: dict, max_articles: int, verbose: bool) -> tuple[str, list[dict], str | None]:
    """Run a single scraper, returning (name, articles, error_or_None)."""
    if verbose:
        print(f"  → Scraping {name}…", file=sys.stderr)
    try:
        articles = info["scraper"](max_articles=max_articles)
        if verbose:
            print(f"  ✓ {name}: {len(articles)} articles", file=sys.stderr)
        return name, articles, None
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        if verbose:
            print(f"  ✗ {name}: {err}", file=sys.stderr)
        return name, [], err


def build_report(
    results: dict[str, list[dict]],
    errors: dict[str, str],
    source_order: list[str],
) -> str:
    """Build the markdown report."""
    tz = timezone(timedelta(hours=8))
    now = datetime.now(tz).strftime("%Y-%m-%d %H:%M UTC+8")
    total = len(source_order)
    ok = total - len(errors)

    lines = [
        "# Tech News Monitor Report",
        f"**Generated:** {now}",
        f"**Sources:** {total} | **OK:** {ok} | **Failed:** {len(errors)}",
        "",
        "---",
        "",
    ]

    for name in source_order:
        info = SOURCES[name]
        url = info["url"]
        note = info.get("note", "")
        articles = results.get(name, [])
        count = len(articles)

        note_str = f" | {note}" if note else ""
        lines.append(f"## {name}")
        lines.append(f"*{url} | {count} articles{note_str}*")
        lines.append("")

        if name in errors:
            lines.append(f"> **Error:** {errors[name]}")
            lines.append("")
            continue

        if not articles:
            lines.append("*No articles found.*")
            lines.append("")
            continue

        for i, art in enumerate(articles, 1):
            title = art["title"]
            link = art.get("url", "")
            summary = art.get("summary")
            if link:
                entry = f"{i}. **[{title}]({link})**"
            else:
                entry = f"{i}. **{title}**"
            if summary:
                entry += f" — {summary}"
            lines.append(entry)
        lines.append("")
        lines.append("---")
        lines.append("")

    # Error summary table
    if errors:
        lines.append("## Errors")
        lines.append("| Source | Error |")
        lines.append("|--------|-------|")
        for name, err in errors.items():
            lines.append(f"| {name} | {err} |")
        lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Scrape tech news sources and generate a markdown report."
    )
    parser.add_argument(
        "--output-dir",
        default="output",
        help="Directory for the report file (default: output)",
    )
    parser.add_argument(
        "--sources",
        nargs="*",
        help="Only scrape these sources (by name). Default: all.",
    )
    parser.add_argument(
        "--max-articles",
        type=int,
        default=30,
        help="Max articles per source (default: 30)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=TIMEOUT_DEFAULT,
        help=f"HTTP timeout in seconds (default: {TIMEOUT_DEFAULT})",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Print progress to stderr",
    )
    args = parser.parse_args()

    # Filter sources
    if args.sources:
        selected = {}
        for s in args.sources:
            if s in SOURCES:
                selected[s] = SOURCES[s]
            else:
                print(f"Warning: unknown source '{s}', skipping.", file=sys.stderr)
        if not selected:
            print("Error: no valid sources selected.", file=sys.stderr)
            sys.exit(1)
    else:
        selected = SOURCES

    source_order = list(selected.keys())

    if args.verbose:
        print(f"Scraping {len(selected)} sources…", file=sys.stderr)

    # Parallel fetch
    results: dict[str, list[dict]] = {}
    errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {
            pool.submit(run_scraper, name, info, args.max_articles, args.verbose): name
            for name, info in selected.items()
        }
        for future in as_completed(futures):
            name, articles, error = future.result()
            results[name] = articles
            if error:
                errors[name] = error

    # Build report
    report = build_report(results, errors, source_order)

    # Write output
    os.makedirs(args.output_dir, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    outpath = os.path.join(args.output_dir, f"tech_news_{today}.md")
    with open(outpath, "w", encoding="utf-8") as f:
        f.write(report)

    ok_count = len(selected) - len(errors)
    total_articles = sum(len(a) for a in results.values())
    print(f"Report saved to {outpath}")
    print(f"  Sources: {ok_count}/{len(selected)} OK | Articles: {total_articles}")
    if errors:
        print(f"  Failed: {', '.join(errors.keys())}")


if __name__ == "__main__":
    main()
