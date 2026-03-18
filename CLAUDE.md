# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Overview

This is a Claude Code skills storage directory synced via iCloud. The primary content is a single skill:

- **`content-to-web`** — Converts Notion pages or Feishu Bitable records into static websites with 6 themes, deployable to GitHub Pages / Vercel / Cloudflare Pages.

## Skill: content-to-web

**Location**: `.claude/skills/content-to-web/`

### Scripts

| Script | Purpose |
|--------|---------|
| `scripts/setup_check.ts` | Validate environment (Node, Git, CLI tools, tokens) |
| `scripts/fetch_notion.ts` | Fetch Notion page/database via API |
| `scripts/fetch_feishu.ts` | Fetch Feishu Bitable records via Open API |
| `scripts/render_site.ts` | Render fetched content into HTML with selected theme |
| `scripts/deploy.ts` | Deploy to GitHub Pages / Vercel / Cloudflare Pages |

### Execution Pattern

```bash
npx -y bun ${SKILL_DIR}/scripts/<script>.ts [args]
```

SKILL_DIR resolves to `.claude/skills/content-to-web`.

### Workflow

1. **Environment Check**: `setup_check.ts`
2. **Fetch**: `fetch_notion.ts` or `fetch_feishu.ts` → outputs `data.json`
3. **Render**: `render_site.ts --input ./content-data --theme <theme> --output ./dist`
4. **Deploy**: `deploy.ts --platform <github|vercel|cloudflare> --source ./dist`

### Themes

`dark-gallery` · `minimal-blog` · `documentation` · `portfolio` · `magazine` · `wiki`

### Reference Docs

See `.claude/skills/content-to-web/references/` for detailed setup guides:
- `notion-setup.md` — Notion integration token + page ID
- `feishu-setup.md` — Feishu app credentials + Bitable IDs
- `deployment-github.md` / `deployment-vercel.md` / `deployment-cloudflare.md`
- `themes.md` — Theme specifications
- `troubleshooting.md`

### Data Schema

Both fetch scripts output the same `data.json` format — the renderer is source-agnostic.

Feishu field auto-detection: Title (标题/name), Content (内容/body), Quote (金句), Categories (分类/tags), Cover (封面), Date (日期).

## Working with This Directory

- This directory syncs via iCloud; expect `.DS_Store` and `.git` artifacts in skill subdirectories.
- Skills are installed as git submodules. When updating, run `git submodule update --remote`.
- All skill execution uses **Bun** (`npx -y bun`), not Node directly.
