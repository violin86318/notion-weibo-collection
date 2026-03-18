#!/usr/bin/env python3
"""freeze.py -- Static site generator using Flask test client.

Uses Flask test_client() to render all routes, then writes the
responses to a static build/ directory. Designed to run inside the
generated project (called by GitHub Actions cron job).
"""

import argparse
import importlib
import os
import sys
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:
    print('ERROR: requests not installed. Run: pip install requests', file=sys.stderr)
    sys.exit(1)


ROUTES_TO_FREEZE = [
    '/',
    '/page/<record_id>/index.html',
]


def freeze_app(
    app_module_path: str,
    output_dir: Path,
    base_url: str = '/',
    download_images: bool = False,
) -> None:
    """Import the Flask app module and freeze all routes to static HTML."""
    sys.path.insert(0, str(Path.cwd()))

    # Import app factory
    try:
        parts = app_module_path.rsplit('.', 1)
        if len(parts) == 1:
            module = importlib.import_module(parts[0])
        else:
            module = importlib.import_module(app_module_path)
    except ImportError as e:
        print(f'ERROR: Could not import app module: {e}', file=sys.stderr)
        print(f'  Hint: The module must be importable. Make sure app.py is in the project root.', file=sys.stderr)
        sys.exit(1)

    app = getattr(module, 'app', None)
    if app is None:
        print(f'ERROR: Module {app_module_path!r} has no attribute "app".', file=sys.stderr)
        sys.exit(1)

    # Set APPLICATION_ROOT for GitHub Pages subdirectory support
    app.config['APPLICATION_ROOT'] = base_url.rstrip('/') or '/'

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / 'page').mkdir(exist_ok=True)

    with app.test_client() as client:
        # Collect routes from app.url_map
        urls_to_fetch = ['/']
        for rule in app.url_map.iter_rules():
            if rule.endpoint == 'static':
                continue
            path = rule.rule
            # For detail pages we need to know the record IDs
            # We will fetch them from data.json
            if '<record_id>' in path or '<id>' in path:
                data_json = Path('data.json')
                if data_json.exists():
                    import json as _json
                    with open(data_json, encoding='utf-8') as f:
                        data = _json.load(f)
                    for record in data.get('records', []):
                        rid = record.get('id', '')
                        url = f'/page/{rid}/'
                        if url not in urls_to_fetch:
                            urls_to_fetch.append(url)
            else:
                if path not in urls_to_fetch:
                    urls_to_fetch.append(path)

        # Copy static files
        static_folder = app.static_folder
        if static_folder and Path(static_folder).exists():
            import shutil
            dest = output_dir / 'static'
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(static_folder, dest)
            print(f'Copied static files -> {dest}')

        # Render each URL
        for url in urls_to_fetch:
            full_url = base_url.rstrip('/') + url if base_url != '/' else url
            try:
                resp = client.get(url)
                if resp.status_code == 200:
                    # Determine output path
                    if url == '/':
                        out_path = output_dir / 'index.html'
                    elif url.endswith('/'):
                        out_path = output_dir / url.lstrip('/') / 'index.html'
                    else:
                        out_path = output_dir / url.lstrip('/')
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(resp.data)
                    print(f'  [freeze] {url} -> {out_path}')
                else:
                    print(f'  [skip]  {url} (status {resp.status_code})')
            except Exception as e:
                print(f'  [error] {url}: {e}', file=sys.stderr)

        # Download images during freeze if requested
        if download_images:
            _download_images(client, output_dir)

    print(f'\nFreeze complete: {output_dir}')


def _download_images(client, output_dir: Path) -> None:
    """Download all locally referenced images that are still remote URLs."""
    import json
    data_path = Path('data.json')
    if not data_path.exists():
        return

    with open(data_path, encoding='utf-8') as f:
        data = json.load(f)

    img_dir = output_dir / 'static' / 'images'
    img_dir.mkdir(parents=True, exist_ok=True)

    for record in data.get('records', []):
        cover = record.get('cover', '')
        if cover and cover.startswith('http'):
            _download_single_image(cover, record.get('id', ''), img_dir)


def _download_single_image(url: str, record_id: str, img_dir: Path) -> str:
    ext = '.jpg'
    if 'png' in url.lower():
        ext = '.png'
    local = img_dir / f'{record_id[:8]}{ext}'
    try:
        resp = requests.get(url, timeout=30, stream=True)
        resp.raise_for_status()
        with open(local, 'wb') as f:
            for chunk in resp.iter_content(65536):
                f.write(chunk)
        return str(local)
    except Exception as e:
        print(f'  [WARN] Failed to download {url}: {e}', file=sys.stderr)
        return url


def main() -> int:
    parser = argparse.ArgumentParser(description='Freeze a Flask app to static HTML using test_client().')
    parser.add_argument('--app', default='app', help='App module path (e.g. app or mypackage.app)')
    parser.add_argument('--output', default='build', help='Output directory (default: build/)')
    parser.add_argument('--base-url', default='/', help='Base URL prefix (e.g. /my-repo/ for GitHub Pages)')
    parser.add_argument('--download-images', action='store_true', help='Download remote images locally')
    args = parser.parse_args()

    output_dir = Path(args.output)
    try:
        freeze_app(
            app_module_path=args.app,
            output_dir=output_dir,
            base_url=args.base_url,
            download_images=args.download_images,
        )
        return 0
    except Exception as e:
        print(f'Error: {e}', file=sys.stderr)
        import traceback; traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
