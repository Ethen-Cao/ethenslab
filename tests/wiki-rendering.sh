#!/usr/bin/env bash
# Build real pages against the site's templates without touching the published docs.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
topic="$scratch/content/compatibility"
domains="$scratch/content/domains"
mount='https://example.test/knowledge/'
mkdir -p "$topic/series" "$domains"
printf '%s\n' '---' 'title: Rendering examples' '---' > "$topic/_index.md"
printf '%s\n' '---' 'title: 座舱功能域' '---' > "$domains/_index.md"
printf '%s\n' '---' 'title: Audio overview' 'categories: [音频与语音]' 'series: Audio' 'weight: -1' '---' > "$domains/audio-guide.md"
printf '%s\n' '---' 'title: Audio focus' 'categories: [音频与语音]' 'series: Audio' 'weight: 1' 'url: /old/audio-focus/' '---' > "$domains/audio-focus.md"
printf '%s\n' '---' 'title: Audio ducking' 'categories: [音频与语音]' 'series: Audio' 'weight: 2' '---' > "$domains/audio-ducking.md"
printf '%s\n' '---' 'title: Instrument panel' 'categories: [仪表]' '---' > "$domains/cluster.md"

# The CarAudio series uses layout: single on a section. Exercise this entry point
# as well as a normal Wiki page, using identical Markdown in both.
printf '%s\n' '---' 'title: Ordinary article' '---' > "$topic/article.md"
printf '%s\n' '---' 'title: Authored series' 'layout: single' '---' > "$topic/series/_index.md"
for source in "$topic/article.md" "$topic/series/_index.md"; do
    cat "$root/tests/fixtures/wiki-rendering.md" >> "$source"
done
printf '%s\n' '# Service & Loader' '## Internals' > "$topic/legacy.md"
printf '%s\n' '## Introduction' > "$topic/new-service_notes.md"
printf '%s\n' '---' 'title: Supplied title' '---' '## Supplied title' '### Details' > "$topic/supplied.md"
printf '%s\n' '# **Inline** title' > "$topic/emphasis.md"
printf '%s\n' 'patch fixture' > "$topic/example.patch"
cat >> "$topic/article.md" <<'LINKS'

[Other guide](supplied.md?view=full#details)
[Sibling download](example.patch)
[Unknown guide](unresolved-guide.md)
LINKS

{
    printf '%s\n' '---' 'title: Long document' 'TocOpen: true' '---'
    for chapter in {1..7}; do
        printf '\n## Chapter %s\n\n### Subsection %s\n' "$chapter" "$chapter"
    done
} > "$topic/long-outline.md"

"${HUGO:-hugo}" --source "$root" --contentDir "$scratch/content" \
    --baseURL "$mount" --destination "$scratch/output" --noBuildLock

long_page="$scratch/output/compatibility/long-outline/index.html"
grep -Fq '<details class="clean-doc-toc-menu">' "$long_page" # collapsed even on older articles with TocOpen
grep -Fq '<details class="clean-doc-toc-branch">' "$long_page"
grep -Fq '<summary aria-label="Chapter 7的子章节">' "$long_page"
grep -Fq 'href="#subsection-7"' "$long_page"

domain_index="$scratch/output/domains/index.html"
audio_focus="$scratch/output/old/audio-focus/index.html"
grep -Fq 'data-category-controls hidden' "$domain_index"
grep -Fq 'data-category="音频与语音"' "$domain_index"
grep -Fq 'data-category="仪表"' "$domain_index"
grep -Fq '/knowledge/domains/?category=%E9%9F%B3%E9%A2%91%E4%B8%8E%E8%AF%AD%E9%9F%B3' "$audio_focus"
grep -Fq 'class="prev" href="https://example.test/knowledge/domains/audio-guide/"' "$audio_focus"
grep -Fq 'class="next" href="https://example.test/knowledge/domains/audio-ducking/"' "$audio_focus"

for kind in article series; do
    page="$scratch/output/compatibility/$kind/index.html"
    while IFS= read -r marker; do
        if ! grep -Fq "$marker" "$page"; then
            printf 'Missing in %s: %s\n' "$kind" "$marker" >&2
            exit 1
        fi
    done <<'MARKERS'
id="compatibility-heading"
<strong>strong marker</strong>
<em>emphasis marker</em>
<code>inline marker</code>
<td>Table cell</td>
github-alert-note
class="language-python"
class="mermaid"
A["first<br/>second"] --> B["SVG"]
class="language-plantuml"
Alice -&gt; Bob: primary spelling
class="language-planuml"
Alice -&gt; Bob: legacy spelling
mermaid.min.js
plantuml-encoder.min.js
MARKERS
done
python3 - "$scratch/output/compatibility" <<'PY'
from pathlib import Path
import sys

topic = Path(sys.argv[1])
article = (topic / "article/index.html").read_text()
for href in ["/knowledge/compatibility/supplied/?view=full#details",
             "/knowledge/compatibility/example.patch", "unresolved-guide.md"]:
    assert f'href="{href}"' in article, href
index = (topic / "index.html").read_text()
emphasis = (topic / "emphasis/index.html").read_text()
assert '<h1 class="post-title" id="inline-title"><strong>Inline</strong> title</h1>' in emphasis
for slug, label, moved_id in [
    ("legacy", "Service &amp; Loader", "service--loader"),
    ("new-service_notes", "new service notes", None),
    ("supplied", "Supplied title", "supplied-title"),
]:
    page = (topic / slug / "index.html").read_text()
    assert f">{label}</a>" in index, (slug, "missing list title")
    if moved_id:
        assert f'<h1 class="post-title" id="{moved_id}">{label}</h1>' in page, slug
        assert page.count(f'id="{moved_id}"') == 1, (slug, "duplicate anchor")
        assert f'href="#{moved_id}"' not in page, (slug, "title listed in outline")
    else:
        assert f'<h1 class="post-title">{label}</h1>' in page, slug
        assert 'id="introduction"' in page, (slug, "ordinary first section removed")
PY
printf 'Markdown and diagram markup passed for both page types.\n'
python3 "$root/tests/image-resources.py" "$scratch/output" "$root/static/images/netflix-verification.png" "$mount"
if command -v node >/dev/null 2>&1; then
    node "$root/tests/diagram-fallback.cjs" "$page"
else
    printf 'Skipped JavaScript behavior checks (Node.js unavailable).\n'
fi
