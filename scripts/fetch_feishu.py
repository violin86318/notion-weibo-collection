#!/usr/bin/env python3
"""fetch_feishu.py -- Feishu Bitable client with TTLCache."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

try:
    from cachetools import TTLCache
except ImportError:
    print('ERROR: cachetools not installed. Run: pip install cachetools', file=sys.stderr)
    sys.exit(1)

try:
    import requests
except ImportError:
    print('ERROR: requests not installed. Run: pip install requests', file=sys.stderr)
    sys.exit(1)


# TTLCache instances
_token_cache: TTLCache = TTLCache(maxsize=1, ttl=3600)   # 1h token TTL
_data_cache: TTLCache = TTLCache(maxsize=1, ttl=300)      # 5m data TTL

FEISHU_API = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"


@dataclass
class FeishuClient:
    app_id: str
    app_secret: str
    base_id: str
    table_id: str
    _token: str | None = field(default=None, init=False)

    def get_tenant_access_token(self) -> str:
        if "tenant_access_token" in _token_cache:
            return _token_cache["tenant_access_token"]
        resp = requests.post(
            FEISHU_API,
            json={"app_id": self.app_id, "app_secret": self.app_secret},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        token = data.get("tenant_access_token", "")
        _token_cache["tenant_access_token"] = token
        self._token = token
        return token

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.get_tenant_access_token()}",
            "Content-Type": "application/json",
        }

    def _get(self, url: str, params: dict | None = None) -> dict:
        resp = requests.get(url, headers=self._headers(), params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def fetch_bitable_records(self) -> list[dict[str, Any]]:
        cache_key = f"{self.base_id}/{self.table_id}"
        if cache_key in _data_cache:
            return _data_cache[cache_key]

        records: list[dict[str, Any]] = []
        page_token: str | None = None

        while True:
            params: dict[str, Any] = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token

            url = (
                f"https://open.feishu.cn/open-apis/bitable/v1/bases/{self.base_id}"
                f"/tables/{self.table_id}/records"
            )
            data = self._get(url, params)
            items = data.get("data", {}).get("items", [])
            for item in items:
                formatted = self._format_record(item)
                if formatted.get("title"):
                    records.append(formatted)

            page_token = data.get("data", {}).get("page_token")
            has_more = data.get("data", {}).get("has_more", False)
            if not has_more:
                break

        _data_cache[cache_key] = records
        return records

    TITLE_KEYS = {"标题", "title", "Title", "名称", "name", "Name"}
    CONTENT_KEYS = {"概要内容输出", "内容", "content", "body", "Content", "Body"}
    QUOTE_KEYS = {"金句输出", "quote", "Quote", "金句"}
    REVIEW_KEYS = {"点评", "review", "Review", "黄叔点评"}
    CATEGORY_KEYS = {"分类", "categories", "tags", "Tags", "category"}
    COVER_KEYS = {"封面", "cover", "Cover"}

    def _auto_get(self, fields: dict, keys: set[str]) -> Any:
        for k in keys:
            if k in fields:
                return fields[k]
        return None

    def _format_record(self, item: dict) -> dict[str, Any]:
        fields = item.get("fields", {})
        record_id = item.get("record_id", "")

        def str_val(v: Any) -> str:
            if isinstance(v, str):
                return v
            if isinstance(v, list):
                return ", ".join(str(x) for x in v)
            return str(v) if v is not None else ""

        title = str_val(self._auto_get(fields, self.TITLE_KEYS) or "")
        content = str_val(self._auto_get(fields, self.CONTENT_KEYS) or "")
        quote = str_val(self._auto_get(fields, self.QUOTE_KEYS) or "")
        review = str_val(self._auto_get(fields, self.REVIEW_KEYS) or "")
        categories: list[str] = []
        cat_val = self._auto_get(fields, self.CATEGORY_KEYS)
        if isinstance(cat_val, list):
            categories = [str(x) for x in cat_val]
        elif cat_val:
            categories = [str(cat_val)]
        cover = self._auto_get(fields, self.COVER_KEYS)
        cover_url: str | None = None
        if cover:
            if isinstance(cover, dict):
                cover_url = cover.get("url") or cover.get("file_url", "")
            elif isinstance(cover, str) and cover.startswith("http"):
                cover_url = cover

        return {
            "id": record_id,
            "title": title,
            "content": content,
            "quote": quote,
            "review": review,
            "categories": categories,
            "cover": cover_url,
            "url": f"page/{record_id}/index.html",
            "created_time": item.get("created_time", ""),
            "last_modified_time": item.get("last_modified_time", ""),
        }


def download_image(url: str, record_id: str, output_dir: Path) -> str:
    import requests as _req
    img_dir = output_dir / "static" / "images" / "feishu"
    img_dir.mkdir(parents=True, exist_ok=True)
    ext = ".jpg"
    if "png" in url.lower():
        ext = ".png"
    local_path = img_dir / f"{record_id[:8]}{ext}"
    if local_path.exists():
        return str(local_path.relative_to(output_dir))
    try:
        resp = _req.get(url, timeout=30, stream=True)
        resp.raise_for_status()
        with open(local_path, "wb") as f:
            for chunk in resp.iter_content(65536):
                f.write(chunk)
        return str(local_path.relative_to(output_dir))
    except Exception as e:
        print(f"  [WARN] Failed to download image {url}: {e}", file=sys.stderr)
        return url


def _read_env() -> dict:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return dict(os.environ)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Feishu Bitable records and output data.json.")
    parser.add_argument("--app-id", help="Feishu app ID (or set FEISHU_APP_ID)")
    parser.add_argument("--app-secret", help="Feishu app secret (or set FEISHU_APP_SECRET)")
    parser.add_argument("--base-id", help="Feishu base/bitable ID (or set FEISHU_BASE_ID)")
    parser.add_argument("--table-id", help="Feishu table ID (or set FEISHU_TABLE_ID)")
    parser.add_argument("--download-images", action="store_true", help="Download images locally")
    parser.add_argument("--output", default="data.json", help="Output JSON path")
    args = parser.parse_args()
    env = _read_env()

    app_id = args.app_id or env.get("FEISHU_APP_ID")
    app_secret = args.app_secret or env.get("FEISHU_APP_SECRET")
    base_id = args.base_id or env.get("FEISHU_BASE_ID")
    table_id = args.table_id or env.get("FEISHU_TABLE_ID")

    if not all([app_id, app_secret, base_id, table_id]):
        print("ERROR: app-id, app-secret, base-id, table-id are all required.", file=sys.stderr)
        return 1

    client = FeishuClient(app_id=app_id, app_secret=app_secret, base_id=base_id, table_id=table_id)
    output_path = Path(args.output)
    output_dir = output_path.parent or Path(".")

    try:
        print(f"Fetching Feishu table: {base_id}/{table_id}")
        records = client.fetch_bitable_records()
        print(f"Fetched {len(records)} records.")

        if args.download_images:
            print("Downloading images...")
            for record in records:
                if record.get("cover") and record["cover"].startswith("http"):
                    record["cover"] = download_image(record["cover"], record["id"], output_dir)

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"source": "feishu", "records": records, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ")}, f, ensure_ascii=False, indent=2)
        print(f"Written: {output_path}")
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback; traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
