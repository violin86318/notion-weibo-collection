#!/usr/bin/env python3
"""render.py -- Jinja2-based site renderer."""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
except ImportError:
    print('ERROR: jinja2 not installed. Run: pip install jinja2', file=sys.stderr)
    sys.exit(1)


SUPPORTED_THEMES = {
    "dark-gallery", "minimal-blog", "documentation",
    "portfolio", "magazine", "wiki",
}

THEME_CSS_VARS = {
    "dark-gallery": {
        "--bg": "#0f0f0f", "--surface": "#1a1a1a", "--text": "#e0e0e0",
        "--accent": "#7c3aed", "--border": "#2d2d2d", "--muted": "#888888",
    },
    "minimal-blog": {
        "--bg": "#fafafa", "--surface": "#ffffff", "--text": "#222222",
        "--accent": "#2563eb", "--border": "#e5e5e5", "--muted": "#888888",
    },
    "documentation": {
        "--bg": "#ffffff", "--surface": "#f8f9fa", "--text": "#212529",
        "--accent": "#0d6efd", "--border": "#dee2e6", "--muted": "#6c757d",
    },
    "portfolio": {
        "--bg": "#111111", "--surface": "#1e1e1e", "--text": "#f5f5f5",
        "--accent": "#f59e0b", "--border": "#333333", "--muted": "#888888",
    },
    "magazine": {
        "--bg": "#f5f0e8", "--surface": "#ffffff", "--text": "#1a1a1a",
        "--accent": "#dc2626", "--border": "#d4c5b0", "--muted": "#777777",
    },
    "wiki": {
        "--bg": "#f0f4f8", "--surface": "#ffffff", "--text": "#1a202c",
        "--accent": "#2b6cb0", "--border": "#cbd5e0", "--muted": "#718096",
    },
}

BLOCK_SUPPORT = {
    "paragraph": "Supported",
    "heading_1": "Supported",
    "heading_2": "Supported",
    "heading_3": "Supported",
    "bulleted_list_item": "Supported",
    "numbered_list_item": "Supported",
    "quote": "Supported",
    "code": "Supported",
    "image": "Supported (external + file)",
    "divider": "Supported",
    "callout": "Supported",
    "toggle": "Supported",
    "to_do": "Supported (checkbox)",
    "bookmark": "Supported",
    "embed": "Supported",
    "video": "Supported (external)",
}


def load_data(data_path: Path) -> dict[str, Any]:
    with open(data_path, encoding="utf-8") as f:
        return json.load(f)


def build_css_vars(theme: str, accent_color: str | None) -> dict[str, str]:
    vars = THEME_CSS_VARS.get(theme, THEME_CSS_VARS["minimal-blog"]).copy()
    if accent_color:
        vars["--accent"] = accent_color
    return vars


def render_site(
    data: dict,
    theme: str,
    output_dir: Path,
    site_name: str,
    base_url: str = "/",
    lang: str = "zh-CN",
    accent_color: str | None = None,
    templates_dir: Path | None = None,
    static_dir: Path | None = None,
) -> None:
    records = data.get("records", [])
    css_vars = build_css_vars(theme, accent_color)

    if templates_dir and templates_dir.exists():
        env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )
    else:
        # Use built-in minimal templates from skill dir
        skill_dir = Path(__file__).parent.parent
        tpl_dir = skill_dir / "templates"
        env = Environment(
            loader=FileSystemLoader(str(tpl_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    env.globals["site_name"] = site_name
    env.globals["base_url"] = base_url.rstrip("/")
    env.globals["lang"] = lang
    env.globals["theme"] = theme
    env.globals["css_vars"] = css_vars
    env.globals["rendered_at"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    # Register custom filters
    def category_list(cats):
        return cats if isinstance(cats, list) else []

    env.filters["category_list"] = category_list

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "page").mkdir(exist_ok=True)

    # Copy static
    if static_dir and static_dir.exists():
        import shutil
        dest_static = output_dir / "static"
        if dest_static.exists():
            shutil.rmtree(dest_static)
        shutil.copytree(static_dir, dest_static)

    # Render index
    index_tpl = env.get_template("index.html")
    index_html = index_tpl.render(records=records, data=data)
    (output_dir / "index.html").write_text(index_html, encoding="utf-8")

    # Render detail pages
    for record in records:
        slug = record.get("id", "unknown")
        page_dir = output_dir / "page" / slug
        page_dir.mkdir(parents=True, exist_ok=True)

        detail_tpl = env.get_template("detail.html")
        page_html = detail_tpl.render(record=record, records=records, data=data)
        (page_dir / "index.html").write_text(page_html, encoding="utf-8")

    print(f"Rendered {len(records)} pages -> {output_dir}")


def _read_env() -> dict:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return dict(os.environ)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render a static site from data.json using Jinja2 templates.")
    parser.add_argument("--input", default="data.json", help="Input data.json path")
    parser.add_argument("--theme", default="minimal-blog", help=f"Theme: {', '.join(sorted(SUPPORTED_THEMES))}")
    parser.add_argument("--site-name", default="My Site", help="Site name")
    parser.add_argument("--base-url", default="/", help="Base URL (e.g. /my-repo/ for GitHub Pages subdirectory)")
    parser.add_argument("--accent-color", help="Override accent color (e.g. #ff6b6b)")
    parser.add_argument("--lang", default="zh-CN", help="Language tag")
    parser.add_argument("--output", default="./dist", help="Output directory")
    parser.add_argument("--templates", help="Custom templates directory")
    parser.add_argument("--static", help="Custom static directory")
    args = parser.parse_args()

    if args.theme not in SUPPORTED_THEMES:
        print(f"ERROR: Unknown theme '{args.theme}'. Supported: {', '.join(sorted(SUPPORTED_THEMES))}", file=sys.stderr)
        return 1

    data_path = Path(args.input)
    if not data_path.exists():
        print(f"ERROR: {data_path} not found. Run fetch_notion.py or fetch_feishu.py first.", file=sys.stderr)
        return 1

    data = load_data(data_path)
    templates_dir = Path(args.templates) if args.templates else None
    static_dir = Path(args.static) if args.static else None
    output_dir = Path(args.output)

    try:
        render_site(
            data=data,
            theme=args.theme,
            output_dir=output_dir,
            site_name=args.site_name,
            base_url=args.base_url,
            lang=args.lang,
            accent_color=args.accent_color,
            templates_dir=templates_dir,
            static_dir=static_dir,
        )
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback; traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
