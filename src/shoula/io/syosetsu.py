"""Polite sequential Japanese web novel fetcher for Syosetsu (ncode.syosetu.com)."""

from __future__ import annotations

import time
from typing import Any

import httpx
from bs4 import BeautifulSoup

from shoula.io.ingest import _DEFAULT_HEADERS, _clean_html_to_text


def _extract_syosetsu_title(html: str, fallback: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for sel in (".p-novel__title", ".novel_subtitle", "h1"):
        elem = soup.select_one(sel)
        if elem and elem.get_text(strip=True):
            return elem.get_text(" ", strip=True)
    return fallback


def fetch_syosetsu_episodes(
    ncode: str,
    start_ep: int,
    count: int,
    *,
    delay_sec: float = 1.0,
    timeout: float = 30.0,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Fetch sequential episodes from ``https://ncode.syosetu.com/<ncode>/<ep>/``."""
    clean_ncode = ncode.strip().lower().strip("/")
    results: list[dict[str, Any]] = []
    with httpx.Client(
        timeout=timeout,
        headers=_DEFAULT_HEADERS,
        follow_redirects=True,
        transport=transport,
    ) as client:
        for offset in range(count):
            ep = start_ep + offset
            url = f"https://ncode.syosetu.com/{clean_ncode}/{ep}/"
            resp = client.get(url)
            resp.raise_for_status()
            title = _extract_syosetsu_title(resp.text, fallback=f"{clean_ncode}-{ep}")
            text = _clean_html_to_text(resp.text)
            results.append({"episode": ep, "url": url, "title": title, "text": text})
            if offset + 1 < count and delay_sec > 0:
                time.sleep(delay_sec)
    return results
