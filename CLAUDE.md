# CLAUDE.md

Repository conventions for Ethen's Lab, a Chinese-language cockpit software knowledge base built with Hugo. See [README.md](README.md) for the directory map, article creation, preview, and publishing commands.

## Content

- Put each article directly in one of `content/architecture/`, `content/platform/`, `content/domains/`, `content/performance-stability/`, or `content/standards-methods/`. Each section has an `_index.md` with its title, description, and weight.
- Articles use front matter for title, date, draft status, one `categories` entry, and optional `tags`. Series guides provide the reading order. Preserve existing published article URLs and resource links when moving source files.
- Put published images, diagrams, and downloads under `static/`. Put reusable executable tools under `tools/`, editable diagram sources under `design/`, and project materials and repository skills under `work/`.

## Build and release

- `themes/clean-doc` provides the knowledge-base layouts on top of the `themes/PaperMod` submodule.
- `themes/clean-doc/layouts/_markup/` handles links, images, alert blocks, and Mermaid. PlantUML is initialized in `themes/clean-doc/layouts/_partials/extend_footer.html`, including the historical `planuml` spelling.
- Run `bash tests/wiki-rendering.sh` after changing article paths, assets, or render hooks.
- Release uses `./update-blog.sh` and publishes the generated `docs/` directory from `master`. Regenerate build output with Hugo.
