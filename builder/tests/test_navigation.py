"""Verify navigation in the HTML delivered to readers, including without JavaScript."""

import json
import unittest

if __package__:
    from . import test_builder
else:
    import test_builder


class NavigationTests(unittest.TestCase):
    setUp = test_builder.BuilderTests.setUp
    article = test_builder.BuilderTests.article
    write = test_builder.BuilderTests.write
    cli = test_builder.BuilderTests.cli

    def page(self, route):
        return (self.out / route / "index.html").read_text(encoding="utf-8")

    def test_topics_sidebar_and_long_folders(self):
        for i in range(11):
            self.article(f"topic-{i:02}/one.md", "One")
        self.article("topic-10/README.md", "## Existing {#kb-hub-children}")
        for i in range(40):
            self.article(f"topic-10/doc-{i:02}.md", "Body")
        self.article("private/README.md", "Draft", "draft: true\n")
        self.cli()

        home = self.page("")
        article = self.page("topic-10/doc-39")
        for page in (home, article):
            self.assertIn('<nav class="top-nav"', page)
            top = page.split('<nav class="top-nav"', 1)[1].split("</nav>", 1)[0]
            self.assertEqual(top.count("<a "), 11)
            self.assertNotIn("/private/", page)
            for i in range(11):
                self.assertIn(f'href="/ethenslab/topic-{i:02}/"', top)
            self.assertEqual(top.count('aria-current="true"'), int(page == article))
        self.assertIn('href="/ethenslab/topic-10/" aria-current="true"', article)
        self.assertIn('href="#kb-main"', article)
        self.assertIn('id="kb-main" tabindex="-1"', article)
        self.assertEqual(home.count('class="home-group-title"'), 11)
        self.assertIn("共 41 篇", home)
        self.assertIn("查看全部 41 个入口", home)

        active = article.split('<nav aria-label="知识库目录">')[1].split("</nav>", 1)[0]
        self.assertEqual(active.count('class="nav-details"'), 11)
        self.assertNotIn('class="nav-group-label"></div>', active)
        self.assertIn('href="/ethenslab/topic-10/doc-39/" aria-current="page"', active)
        self.assertNotIn("/topic-10/doc-00/", active)
        self.assertIn('href="/ethenslab/topic-10/#kb-hub-children-1"', active)
        other = self.page("topic-00/one")
        self.assertIn("/topic-10/doc-00/", other)
        self.assertNotIn("/topic-10/doc-39/", other)
        self.assertIn("查看全部 41 项", other)
        hub = self.page("topic-10")
        self.assertEqual(hub.count('id="kb-hub-children"'), 1)
        self.assertEqual(hub.count('id="kb-hub-children-1"'), 1)
        self.assertIn('href="#kb-hub-children-1"', hub)
        self.assertEqual(hub.count('class="hub-card"'), 42)
        self.assertIn('href="#kb-guide"', hub)
        self.assertIn('class="md-body topic-guide" id="kb-guide"', hub)

    def test_article_totals_entry_counts_and_generated_directory_order(self):
        self.article("platform/README.md", "Guide")
        self.article("platform/intro.md", "Introduction", "weight: 998\n")
        self.article("platform/other.md", "Other", "weight: 1000\n")
        self.article("platform/more.md", "More", "weight: 1001\n")
        self.article("platform/audio/aaos/README.md", "Guide")
        for i in range(5):
            self.article(f"platform/audio/aaos/part-{i}.md", "Chapter")
        self.article("platform/audio/draft.md", "Draft", "draft: true\n")
        self.cli()
        home = self.page("")
        self.assertIn("共 8 篇", home)
        self.assertIn("查看全部 4 个入口", home)
        self.assertIn('class="home-row-meta">5 篇', home)
        self.assertLess(home.index("/platform/intro/"), home.index("/platform/audio/"))
        self.assertLess(home.index("/platform/audio/"), home.index("/platform/other/"))
        self.assertIn('class="md-body topic-list"', self.page("platform/audio"))
        self.assertNotIn('class="meta-strip"', self.page("platform/audio"))
        docs = json.loads((self.out / "kb-index.json").read_text())["documents"]
        self.assertNotIn("platform/audio/README.md", [d["source_path"] for d in docs])
        self.assertNotIn('"/platform/audio/"', (self.out / "assets/search-index.js").read_text())

    def test_directory_shows_collection_without_intro_or_metadata(self):
        self.article("README.md", "[Open](section/README.md)")
        self.article("section/README.md", "INTRO\n\n**关联阅读**　[Article](a.md)\n\n"
                     "## 目录索引\n\n- [Article](a.md)", "description: INTRO\nlocal_index: true\n")
        self.article("section/a.md", "ARTICLE BODY", "description: Summary\n")
        self.cli()
        hub = self.page("section").split('<main ', 1)[1].split('</main>')[0]
        self.assertEqual(hub.count(">本专题收录文档</h2>"), 1)
        self.assertIn('href="/ethenslab/section/a/"', hub)
        for marker in ("INTRO", "关联阅读", "meta-strip", "doc-lead", "kb-footer", "topic-guide"):
            self.assertNotIn(marker, hub)
        article = self.page("section/a")
        self.assertIn('class="backlink-card" href="/ethenslab/section/"', article)
        for marker in ("ARTICLE BODY", "meta-strip", "doc-lead"):
            self.assertIn(marker, article)

    def test_only_named_series_link_across_folders_in_weight_order(self):
        self.article("a/a.md", "Independent")
        self.article("a/b.md", "Independent", "series: '  '\n")
        self.article("a/c.md", "Independent", "series: null\n")
        self.article("a/README.md", "A guide", "series: Audio\nweight: 2\n")
        self.article("a/end.md", "End", "series: Audio\nweight: 3\n")
        self.article("b/start.md", "Start", "series: Audio\nweight: 1\n")
        self.article("b/solo.md", "Solo", "series: Display\nweight: 2\n")
        self.cli()
        for route in ("a", "a/a", "a/b", "a/c", "b/solo"):
            self.assertNotIn('class="series-nav"', self.page(route))
        self.assertIn('rel="next" href="/ethenslab/a/end/"', self.page("b/start"))
        self.assertIn('rel="prev" href="/ethenslab/b/start/"', self.page("a/end"))


if __name__ == "__main__":
    unittest.main()
