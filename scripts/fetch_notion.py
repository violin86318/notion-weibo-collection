#!/usr/bin/env python3
"""
fetch_notion.py -- Notion API client with TTLCache.

Fetches a Notion database or page and outputs data.json compatible
with render.py / freeze.py.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    from cachetools import TTLCache
except ImportError:
    print("ERROR: cachetools not installed. Run: pip install cachetools", file=sys.stderr)
    sys.exit(1)

try:
    import requests
    from requests.adapters import HTTPAdapter
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests", file=sys.stderr)
    sys.exit(1)

try:
    from urllib3.util.retry import Retry
except ImportError:
    print("ERROR: urllib3 not installed. Run: pip install urllib3", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# TTLCache instances  (45-minute TTL)
# ---------------------------------------------------------------------------
_token_cache: TTLCache = TTLCache(maxsize=1, ttl=45 * 60)
_records_cache: TTLCache = TTLCache(maxsize=1, ttl=45 * 60)
_pages_cache: TTLCache = TTLCache(maxsize=1000, ttl=45 * 60)
_blocks_cache: TTLCache = TTLCache(maxsize=1000, ttl=45 * 60)

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
REQUEST_TIMEOUT = 60
MAX_RETRIES = 5
BACKOFF_FACTOR = 2


@dataclass
class NotionClient:
    """Lightweight Notion API client with TTLCache-backed caching."""

    token: str
    session: requests.Session = field(default_factory=requests.Session)

    def __post_init__(self) -> None:
        retry = Retry(
            total=MAX_RETRIES,
            connect=MAX_RETRIES,
            read=MAX_RETRIES,
            status=MAX_RETRIES,
            backoff_factor=BACKOFF_FACTOR,
            status_forcelist=(408, 429, 500, 502, 503, 504),
            allowed_methods=("GET", "POST"),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }

    def _get(self, url: str, params: dict | None = None) -> dict:
        return self._request_json("GET", url, params=params)

    def _post(self, url: str, body: dict) -> dict:
        return self._request_json("POST", url, json=body)

    def _request_json(self, method: str, url: str, **kwargs: Any) -> dict:
        try:
            resp = self.session.request(
                method,
                url,
                headers=self._headers(),
                timeout=REQUEST_TIMEOUT,
                **kwargs,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            print(f"Notion API request failed: {method} {url} -> {e}", file=sys.stderr)
            raise

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fetch_database_records(self, database_id: str) -> list[dict[str, Any]]:
        """Paginate through all results of a Notion database."""
        cache_key = database_id
        if cache_key in _records_cache:
            return _records_cache[cache_key]  # type: ignore

        records: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            body: dict[str, Any] = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor

            data = self._post(f"{NOTION_API}/databases/{database_id}/query", body)
            results = data.get("results", [])
            for page in results:
                formatted = self._format_page(page)
                if formatted.get("title"):
                    records.append(formatted)
            cursor = data.get("next_cursor")
            if not cursor:
                break

        _records_cache[cache_key] = records
        return records

    def get_page(self, page_id: str) -> dict[str, Any]:
        """Fetch page metadata (title, cover, etc.)."""
        if page_id in _pages_cache:
            return _pages_cache[page_id]

        data = self._get(f"{NOTION_API}/pages/{page_id}")
        _pages_cache[page_id] = data
        return data

    def get_blocks(self, block_id: str) -> list[dict[str, Any]]:
        """Recursively fetch a block tree with has_children handling."""
        if block_id in _blocks_cache:
            return _blocks_cache[block_id]

        blocks: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            params: dict[str, Any] = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor

            data = self._get(f"{NOTION_API}/blocks/{block_id}/children", params)
            results = data.get("results", [])

            for block in results:
                if block.get("has_children"):
                    block["_children"] = self.get_blocks(block["id"])
                blocks.append(block)

            cursor = data.get("next_cursor")
            if not cursor:
                break

        _blocks_cache[block_id] = blocks
        return blocks

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    TITLE_PROPERTIES = {"Name", "title", "名称", "name", "Title", "微博"}

    def _extract_title(self, props: dict) -> str:
        """Auto-detect and return the title property value."""
        for key in self.TITLE_PROPERTIES:
            if key in props:
                p = props[key]
                for item in p.get("title", []):
                    if item.get("plain_text"):
                        return item["plain_text"]
        return ""

    def _extract_rich_text(self, props: dict, prop_name: str) -> str:
        """Extract plain text from a rich_text property."""
        if prop_name not in props:
            return ""
        parts = []
        for item in props[prop_name].get("rich_text", []):
            if item.get("plain_text"):
                parts.append(item["plain_text"])
        return "\n".join(parts)

    def _extract_select(self, props: dict, prop_name: str) -> str | None:
        if prop_name not in props:
            return None
        return props[prop_name].get("select", {}).get("name")

    def _extract_multi_select(self, props: dict, prop_name: str) -> list[str]:
        if prop_name not in props:
            return []
        return [s["name"] for s in props[prop_name].get("multi_select", [])]

    def _extract_url(self, props: dict, prop_name: str) -> str | None:
        if prop_name not in props:
            return None
        return props[prop_name].get("url")

    def _extract_cover(self, page: dict) -> str | None:
        """Extract cover image URL from page."""
        cover = page.get("cover")
        if cover:
            if cover.get("type") == "external":
                return cover.get("external", {}).get("url")
            if cover.get("type") == "file":
                return cover.get("file", {}).get("url")
        return None

    def _extract_blocks_recursive(self, blocks: list[dict]) -> tuple[list[dict], list[dict]]:
        """
        Recursively extract images and paragraphs from blocks.
        For databases with callout blocks containing children (e.g. openclaw weibo collection),
        images may be nested inside callout children, not at the top level.
        Returns (images, paragraphs).
        """
        images: list[dict] = []
        paragraphs: list[str] = []

        for block in blocks:
            btype = block.get("type", "")
            bdata = block.get(btype, {})

            if btype == "image":
                img_url = ""
                if bdata.get("type") == "external":
                    img_url = bdata.get("external", {}).get("url", "")
                elif bdata.get("type") == "file":
                    img_url = bdata.get("file", {}).get("url", "")
                caption = "".join(t.get("plain_text", "") for t in bdata.get("caption", []))
                if img_url:
                    images.append({"url": img_url, "caption": caption})

            elif btype in ("paragraph", "bulleted_list_item", "numbered_list_item"):
                texts = "".join(t.get("plain_text", "") for t in bdata.get("rich_text", []))
                if texts:
                    paragraphs.append(texts)

            if block.get("has_children") and block.get("_children"):
                sub_images, sub_paragraphs = self._extract_blocks_recursive(block["_children"])
                images.extend(sub_images)
                paragraphs.extend(sub_paragraphs)

        return images, paragraphs

    def _format_page(self, page: dict) -> dict[str, Any]:
        """Transform a Notion page into our internal data format."""
        props = page.get("properties", {})
        page_id = page["id"]
        blocks = self.get_blocks(page_id)
        images, paragraphs = self._extract_blocks_recursive(blocks)
        content = self._render_blocks_to_html(blocks)
        title = self._extract_title(props)

        # Try to auto-detect content field
        content_field_names = {"内容", "content", "Content", "描述", "description", "Description", "概要", "summary"}
        detail = ""
        for name in content_field_names:
            if name in props:
                detail = self._extract_rich_text(props, name)
                break

        # Auto-detect categories
        category_names = {"分类", "categories", "Tags", "标签", "tag", "Type", "type"}
        categories: list[str] = []
        for name in category_names:
            if name in props:
                categories = self._extract_multi_select(props, name)
                break

        # Auto-detect quote/review fields
        quote_names = {"金句", "quote", "Quote", "名言", "highlight"}
        quote = ""
        for name in quote_names:
            if name in props:
                quote = self._extract_rich_text(props, name)
                break

        review_names = {"点评", "review", "Review", "评论", "comment", "我的评论"}
        review = ""
        for name in review_names:
            if name in props:
                review = self._extract_rich_text(props, name)
                break

        # Auto-detect author field
        author_names = {"作者", "author", "Author"}
        author = ""
        for name in author_names:
            if name in props:
                author = self._extract_rich_text(props, name)
                break

        # Auto-detect link field
        link_names = {"链接", "link", "Link", "url", "URL", "微博链接"}
        link: str | None = None
        for name in link_names:
            if name in props:
                link = self._extract_url(props, name)
                break

        # Auto-detect cover field (page icon as fallback)
        cover_names = {"封面", "cover", "Cover", "图像", "image"}
        cover: str | None = None
        for name in cover_names:
            if name in props:
                cover = self._extract_url(props, name)
                break
        if not cover:
            cover = self._extract_cover(page)

        return {
            "id": page_id,
            "title": title,
            "author": author,
            "link": link,
            "content": content,
            "detail": detail,
            "quote": quote,
            "review": review,
            "categories": categories,
            "tags": categories,
            "cover": cover,
            "images": images,
            "paragraphs": paragraphs,
            "url": f"page/{page_id}/index.html",
            "created_time": page.get("created_time", ""),
            "last_edited_time": page.get("last_edited_time", ""),
        }

    def _render_blocks_to_html(self, blocks: list[dict]) -> str:
        """Convert a list of Notion blocks to minimal HTML."""
        html_parts: list[str] = []
        for block in blocks:
            html_parts.append(self._block_to_html(block))
            if block.get("_children"):
                html_parts.append(self._render_blocks_to_html(block["_children"]))
        return "\n".join(html_parts)

    def _block_to_html(self, block: dict) -> str:
        """Convert a single Notion block to HTML."""
        block_type = block.get("type", "")
        data = block.get(block_type, {})
        rich_text = data.get("rich_text", [])

        def plain_text(rt: list) -> str:
            return "".join(item.get("plain_text", "") for item in rt)

        pt = plain_text(rich_text)

        mapping: dict[str, str] = {
            "paragraph": f"<p>{pt}</p>",
            "heading_1": f"<h1>{pt}</h1>",
            "heading_2": f"<h2>{pt}</h2>",
            "heading_3": f"<h3>{pt}</h3>",
            "bulleted_list_item": f"<li>{pt}</li>",
            "numbered_list_item": f"<li>{pt}</li>",
            "quote": f"<blockquote>{pt}</blockquote>",
            "code": f'<pre><code>{plain_text(data.get("text", []))}</code></pre>',
            "image": "",
            "divider": "<hr/>",
            "callout": f'<div class="callout">{pt}</div>',
            "toggle": f"<details><summary>{pt}</summary></details>",
            "to_do": f"<div>{'&#9745;' if data.get('checked') else '&#9744;'} {pt}</div>",
        }

        if block_type == "image":
            img_url = ""
            if data.get("type") == "external":
                img_url = data.get("external", {}).get("url", "")
            elif data.get("type") == "file":
                img_url = data.get("file", {}).get("url", "")
            caption = plain_text(data.get("caption", []))
            if img_url:
                alt = caption if caption else "image"
                return f'<figure><img src="{img_url}" alt="{alt}"/>' + (f'<figcaption>{caption}</figcaption>' if caption else '') + '</figure>'
            return ""

        return mapping.get(block_type, f"<p>{pt}</p>" if pt else "")


# ---------------------------------------------------------------------------
# Image download
# ---------------------------------------------------------------------------

def download_image(url: str, block_id: str, output_dir: Path) -> str:
    """Download an image to static/images/notion/ and return its local path."""
    img_dir = output_dir / "static" / "images" / "notion"
    img_dir.mkdir(parents=True, exist_ok=True)

    ext = _guess_ext(url)
    local_name = f"{block_id[:8]}{ext}"
    local_path = img_dir / local_name

    if local_path.exists():
        return str(local_path.relative_to(output_dir))

    try:
        resp = requests.get(url, timeout=30, stream=True)
        resp.raise_for_status()
        with open(local_path, "wb") as f:
            for chunk in resp.iter_content(65536):
                f.write(chunk)
        return str(local_path.relative_to(output_dir))
    except Exception as e:
        print(f"  [WARN] Failed to download image {url}: {e}", file=sys.stderr)
        return url


def _guess_ext(url: str) -> str:
    if "png" in url.lower():
        return ".png"
    if "gif" in url.lower():
        return ".gif"
    if "webp" in url.lower():
        return ".webp"
    return ".jpg"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _read_env() -> dict[str, str]:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return dict(os.environ)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch content from Notion and output data.json.")
    parser.add_argument("--token", help="Notion integration token (or set NOTION_TOKEN)")
    parser.add_argument("--page-id", help="Notion page ID (or set NOTION_PAGE_ID)")
    parser.add_argument("--database-id", help="Notion database ID (or set NOTION_DATABASE_ID)")
    parser.add_argument("--download-images", action="store_true", help="Download images locally")
    parser.add_argument("--output", default="data.json", help="Output JSON path (default: data.json)")

    args = parser.parse_args()
    env = _read_env()

    token = args.token or env.get("NOTION_TOKEN")
    page_id = args.page_id or env.get("NOTION_PAGE_ID")
    database_id = args.database_id or env.get("NOTION_DATABASE_ID")
    download_images = args.download_images

    if not token:
        print("ERROR: Notion token required. Pass --token or set NOTION_TOKEN", file=sys.stderr)
        return 1

    client = NotionClient(token=token)
    output_path = Path(args.output)
    output_dir = output_path.parent or Path(".")
    records: list[dict] = []

    try:
        if database_id:
            print(f"Fetching database: {database_id}")
            records = client.fetch_database_records(database_id)
        elif page_id:
            print(f"Fetching page: {page_id}")
            page = client.get_page(page_id)
            records = [client._format_page(page)]
        else:
            print("ERROR: Either --database-id or --page-id is required.", file=sys.stderr)
            return 1

        print(f"Fetched {len(records)} records.")

        if download_images:
            print("Downloading images...")
            for record in records:
                if record.get("cover") and record["cover"].startswith("http"):
                    local = download_image(record["cover"], record["id"], output_dir)
                    record["cover"] = local
                    print(f"  Downloaded cover for: {record['title'][:40]}")

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"source": "notion", "records": records, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ")}, f, ensure_ascii=False, indent=2)

        print(f"Written: {output_path}")
        return 0

    except requests.HTTPError as e:
        print(f"HTTP error: {e}", file=sys.stderr)
        if e.response is not None:
            print(f"Response: {e.response.text}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
