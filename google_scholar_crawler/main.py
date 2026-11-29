"""Export Google Scholar citation counts through SerpApi."""

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests


PROFILE_ID = os.getenv("GOOGLE_SCHOLAR_PROFILE_ID", "IaBa8RAAAAAJ")
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "assets" / "data" / "google-scholar-citations.json"
API_URL = "https://serpapi.com/search.json"
PAGE_SIZE = 100
REQUEST_TIMEOUT = 30
MAX_PAGES = 100


def parse_response(data, *, require_total=False):
    """Validate one SerpApi response and return its total and articles."""
    if not isinstance(data, dict):
        raise RuntimeError("SerpApi returned a non-object JSON response")
    if data.get("error"):
        raise RuntimeError(f"SerpApi error: {data['error']}")

    status = data.get("search_metadata", {}).get("status")
    if status != "Success":
        raise RuntimeError(f"SerpApi search status is {status or 'missing'}, not Success")

    articles = data.get("articles")
    if not isinstance(articles, list):
        raise RuntimeError("SerpApi response does not contain an articles list")

    papers = {}
    for article in articles:
        if not isinstance(article, dict) or not isinstance(article.get("title"), str):
            raise RuntimeError("SerpApi returned an article without a valid title")
        title = article["title"].strip()
        if not title:
            raise RuntimeError("SerpApi returned an article with an empty title")
        cited_by = article.get("cited_by") or {}
        value = cited_by.get("value", 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise RuntimeError(f"SerpApi returned an invalid citation count for {title!r}")
        papers[title] = value

    total = None
    if require_total:
        table = data.get("cited_by", {}).get("table")
        if not isinstance(table, list):
            raise RuntimeError("SerpApi response does not contain the citation summary")
        for row in table:
            citations = row.get("citations") if isinstance(row, dict) else None
            if isinstance(citations, dict) and "all" in citations:
                total = citations["all"]
                break
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise RuntimeError("SerpApi response does not contain a valid total citation count")

    return total, papers


def request_page(session, api_key, profile_id, start):
    """Request one page while ensuring errors never expose the API key."""
    try:
        response = session.get(
            API_URL,
            params={
                "engine": "google_scholar_author",
                "author_id": profile_id,
                "hl": "en",
                "num": PAGE_SIZE,
                "start": start,
                "api_key": api_key,
            },
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as error:
        raise RuntimeError(f"SerpApi request failed: {type(error).__name__}") from None
    if not response.ok:
        raise RuntimeError(f"SerpApi request failed with HTTP {response.status_code}")
    try:
        return response.json()
    except requests.JSONDecodeError:
        raise RuntimeError("SerpApi returned invalid JSON") from None


def fetch_profile(profile_id, api_key, session=None):
    """Fetch every publication, normally in a single 100-result request."""
    session = session or requests.Session()
    papers = {}
    total_citations = None

    for page in range(MAX_PAGES):
        start = page * PAGE_SIZE
        logging.info("Fetching SerpApi Scholar publications starting at %d", start)
        data = request_page(session, api_key, profile_id, start)
        page_total, page_papers = parse_response(data, require_total=page == 0)
        if page == 0:
            total_citations = page_total
        papers.update(page_papers)
        if len(data["articles"]) < PAGE_SIZE:
            break
    else:
        raise RuntimeError("SerpApi pagination exceeded the safety limit")

    if not papers:
        raise RuntimeError("SerpApi returned no publications; refusing to overwrite citation data")
    return total_citations, papers


def save_payload(output, payload):
    """Atomically replace the export only after all validation succeeds."""
    output.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, delete=False
        ) as temporary:
            temporary.write(serialized)
            temporary_path = Path(temporary.name)
        temporary_path.replace(output)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        logging.error("SERPAPI_API_KEY is not configured; keeping existing citation data")
        return False

    try:
        total_citations, papers = fetch_profile(PROFILE_ID, api_key)
        payload = {
            "source": "Google Scholar",
            "profile_id": PROFILE_ID,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_citations": total_citations,
            "papers": papers,
        }
        save_payload(OUTPUT, payload)
    except (requests.RequestException, RuntimeError, OSError) as error:
        safe_error = str(error).replace(api_key, "[REDACTED]")
        logging.error("Citation refresh failed; keeping existing data: %s", safe_error)
        return False

    logging.info("Saved %d paper citation counts to %s", len(papers), OUTPUT)
    return True


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
