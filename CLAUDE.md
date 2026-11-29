# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Hugo static blog "Ethen 的实验室" — an Android / 智能座舱 development knowledge base. All content is written in Chinese. Published to GitHub Pages from the `master` branch via the `docs/` directory.

- Themes: `themes/clean-doc` provides the knowledge-base layouts on top of PaperMod, vendored as a git submodule at `themes/PaperMod`. If missing, run `git submodule update --init`.
- `docs/` is the build output committed to git (GitHub Pages serves `master` + `/docs`). Never edit it by hand; regenerate with Hugo.
- Local work happens on `master`; `main` also exists but publishing flows to `origin master`.

## Commands

- `hugo server -D` — local preview including drafts, at http://localhost:1313/ethenslab/ (note the baseURL subpath)
- `./update-blog.sh` — build + commit + push in one step (`hugo --minify -d docs`, `git add .`, commit, push to origin master). The normal workflow after editing posts.
- `hugo new content/<section>/<post-name>.md` — scaffold a post. The archetype sets `draft: true`; flip to `draft: false` or the post will not be published.

## Content architecture

Top-level sections are the subdirectories of `content/` (`android-dev`, `android-automotive-os-dev`, `qnx`, `gunyah`, `ivi-solution`, `explore-ai`, `mcu`, `others`). Each section has an `_index.md` carrying `title`, `description`, `weight`. The homepage indexes top-level sections and links to their subtopics. The top navigation is separately curated in `hugo.toml`.

Post front matter is minimal: `date`, `draft`, `title`. `hugo.toml` sets `markup.goldmark.renderer.unsafe = true`, so raw HTML inside Markdown posts renders as-is.

Images live in `static/images/`, standalone diagrams in `static/diagrams/`. Reference them in Markdown relative to the site root (e.g. `images/foo.png`) so they resolve under the `/ethenslab/` baseURL.

## Knowledge-base theme

- `themes/clean-doc/layouts/` contains home, section, term and regular-page templates. Explicit single-page section guides use PaperMod. The default article layout needs no extra front matter.
- `themes/clean-doc/layouts/_markup/` contains Markdown render hooks for images, links, alerts and Mermaid fences. `layouts/_partials/extend_footer.html` inside the theme initializes Mermaid and renders PlantUML (including historical `planuml` fences).
- `themes/clean-doc/assets/` contains theme CSS and the navigation and figure scripts. See [the theme README](themes/clean-doc/README.md) for setup and authoring.
- Use `bash tests/wiki-rendering.sh` for a local Markdown and diagram smoke test. The normal publish script stays independent of the test.

## Other directories

- `work/` (tracked) — scratch area for in-progress docs and analysis notes; drafts here sometimes get polished and moved into `content/`.
- `assets/` — working materials not part of the published site (plantuml jars, drawio files, prompt templates, css sources).
- `aispace/` — per-project notes (H47A, polaris, qualcomm-tools).
