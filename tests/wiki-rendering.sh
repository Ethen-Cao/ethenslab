#!/usr/bin/env bash
# Build real pages against the site's templates without touching the published docs.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
topic="$scratch/content/compatibility"
mount='https://example.test/knowledge/'
mkdir -p "$topic/series"
printf '%s\n' '---' 'title: Rendering examples' '---' > "$topic/_index.md"

# The CarAudio series uses layout: single on a section. Exercise this entry point
# as well as a normal Wiki page, using identical Markdown in both.
printf '%s\n' '---' 'title: Ordinary article' '---' > "$topic/article.md"
printf '%s\n' '---' 'title: Authored series' 'layout: single' '---' > "$topic/series/_index.md"
for source in "$topic/article.md" "$topic/series/_index.md"; do
    cat "$root/tests/fixtures/wiki-rendering.md" >> "$source"
done

"${HUGO:-hugo}" --source "$root" --contentDir "$scratch/content" \
    --baseURL "$mount" --destination "$scratch/output" --noBuildLock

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
printf 'Markdown and diagram markup passed for both page types.\n'
python3 "$root/tests/image-resources.py" "$scratch/output" "$root/static/images/netflix-verification.png" "$mount"
if command -v node >/dev/null 2>&1; then
    node "$root/tests/diagram-fallback.cjs" "$page"
else
    printf 'Skipped JavaScript behavior checks (Node.js unavailable).\n'
fi
