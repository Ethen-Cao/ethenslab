(() => {
  const scheme = document.querySelector('meta[name="color-scheme"]');
  const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
  function applyTheme(value) {
    scheme.content = value === "light" || value === "dark" ? value : "light dark";
  }
  try {
    applyTheme(localStorage.getItem("color-scheme"));
  } catch {
    // The toggle still works when local storage is unavailable.
  }

  document.getElementById("kb-theme-toggle").addEventListener("click", () => {
    const dark = scheme.content === "dark" || (scheme.content === "light dark" && systemDark.matches);
    const target = dark ? "light" : "dark";
    const next = target === (systemDark.matches ? "dark" : "light") ? null : target;
    applyTheme(next);
    try {
      if (next) localStorage.setItem("color-scheme", next);
      else localStorage.removeItem("color-scheme");
    } catch {
      // Keep the selection for this page.
    }
  });
  window.addEventListener("storage", (event) => {
    if (event.key === "color-scheme") applyTheme(event.newValue);
  });

  // Let the native disclosure work without scripts; dismiss its floating panel on exit.
  const topics = document.querySelector(".topic-menu");
  if (topics) {
    function closeOutside(event) {
      if (topics.open && !topics.contains(event.target)) topics.open = false;
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("focusin", closeOutside);
    topics.addEventListener("keydown", (event) => {
      if (topics.open && event.key === "Escape") {
        topics.open = false;
        topics.querySelector("summary").focus();
      }
    });
  }

  // The current topic link and its arrow control the same native disclosure.
  const currentTopic = document.querySelector('.kb-sidebar .nav-branch > a[aria-current="page"]');
  const branch = currentTopic?.nextElementSibling;
  if (branch?.matches("details.nav-details")) {
    const syncExpanded = () => currentTopic.setAttribute("aria-expanded", String(branch.open));
    syncExpanded();
    branch.addEventListener("toggle", syncExpanded);
    currentTopic.addEventListener("click", (event) => {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
          event.shiftKey || event.altKey) return;
      // Inside a guide, following the topic link returns to the document list.
      if (document.querySelector(".topic-guide:target, .topic-guide :target")) return;
      event.preventDefault();
      branch.open = !branch.open;
    });
  }

  for (const menu of document.querySelectorAll("details[data-wide]")) {
    const wide = window.matchMedia(`(min-width: ${menu.dataset.wide}px)`);
    menu.open = wide.matches;
    wide.addEventListener("change", () => { menu.open = wide.matches; });
    menu.addEventListener("click", (event) => {
      if (!wide.matches && event.target.closest('a[href^="#"]')) menu.open = false;
    });
  }

  for (const dialog of document.querySelectorAll(".kb-dialog")) {
    if (!("closedBy" in dialog)) {
      dialog.addEventListener("click", (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right ||
            event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
      });
    }
  }

  const search = document.getElementById("kb-search-dialog");
  const input = document.getElementById("kb-search-input");
  const results = document.getElementById("kb-search-results");
  const siteRoot = document.documentElement.dataset.siteRoot;
  let pages;
  let loading = false;
  function loadIndex() {
    if (pages || loading) return;
    loading = true;
    const script = document.createElement("script");
    script.src = siteRoot + "assets/search-index.js?v=" + document.documentElement.dataset.searchVersion;
    script.onload = () => {
      pages = window.KB_SEARCH_INDEX.map((doc) => ({
        doc,
        title: doc.title.toLowerCase(),
        meta: [doc.tags, doc.scope, doc.section, doc.type_label, doc.description].join("\n").toLowerCase(),
        text: doc.text.toLowerCase(),
      }));
      loading = false;
      renderHits();
    };
    script.onerror = () => {
      loading = false;
      results.replaceChildren(element("p", "search-message", "索引加载失败，请重新打开搜索。"));
      script.remove();
    };
    document.head.append(script);
  }

  function element(tag, style, text) {
    const node = document.createElement(tag);
    node.className = style;
    if (text) node.textContent = text;
    return node;
  }

  // Keep arbitrary article text and search input out of HTML parsing.
  function highlighted(tag, style, value, terms) {
    const node = element(tag, style);
    const folded = value.toLowerCase();
    let cursor = 0;
    while (cursor < value.length) {
      let start = value.length, length = 0;
      for (const term of terms) {
        const at = folded.indexOf(term, cursor);
        if (at >= 0 && (at < start || (at === start && term.length > length))) {
          start = at;
          length = term.length;
        }
      }
      node.append(value.slice(cursor, start));
      if (!length) break;
      node.append(element("mark", "search-term", value.slice(start, start + length)));
      cursor = start + length;
    }
    return node;
  }

  function renderHits() {
    results.replaceChildren();
    const query = input.value.trim().toLowerCase();
    if (!pages) {
      results.append(element("p", "search-message", "正在加载本地索引…"));
      return;
    }
    if (!query) {
      results.append(element("p", "search-message", "用空格分隔多个关键词，查找同时包含这些词的文档。"));
      return;
    }
    const terms = [...new Set(query.split(/\s+/))];
    const hits = [];
    for (const {doc, title, meta, text} of pages) {
      let score = 0;
      let offset = -1;
      for (const term of terms) {
        const pos = text.indexOf(term);
        if (pos >= 0 && (offset < 0 || pos < offset)) offset = pos;
        if (title.includes(term)) score += 3;
        else if (meta.includes(term)) score += 2;
        else if (pos >= 0) score += 1;
        else { score = 0; break; }
      }
      if (score) {
        if (title === query) score += 4 * terms.length;
        else if (title.includes(query)) score += terms.length;
        hits.push({doc, score, offset});
      }
    }
    const rank = {reviewed: 0, unreviewed: 1, draft: 2, deprecated: 3};
    hits.sort((a, b) => b.score - a.score ||
      rank[a.doc.status] - rank[b.doc.status] || a.doc.weight - b.doc.weight ||
      a.doc.url.localeCompare(b.doc.url, "en"));
    const list = document.createDocumentFragment();
    for (const {doc, offset} of hits.slice(0, 50)) {
      const hit = element("a", "search-hit");
      hit.href = siteRoot + doc.url.replace(/^\/+/, "") + (doc.guide ? "#" + doc.guide : "");
      const header = element("div", "search-hit-top");
      const labels = [doc.type_label, doc.section, doc.status_label || doc.state];
      header.append(highlighted("span", "search-hit-title", doc.title, terms),
                    element("span", "search-hit-badge", labels.filter(Boolean).join(" · ")));
      const start = Math.max(0, offset - 28);
      const end = Math.max(120, offset + query.length + 80);
      const excerpt = offset < 0 && doc.description ? doc.description :
        (start ? "…" : "") + doc.text.slice(start, end) + (end < doc.text.length ? "…" : "");
      hit.append(header, highlighted("div", "search-hit-desc", excerpt, terms));
      list.append(hit);
    }
    if (hits.length > 50) list.append(element("p", "search-message", "已显示前 50 项，请输入更精确的关键词。"));
    if (!hits.length) list.append(element("p", "search-message", "没有匹配的文档"));
    results.append(list);
    results.scrollTop = 0;
  }

  function openSearch() {
    loadIndex();
    renderHits();
    search.showModal();
    input.focus();
    input.select();
  }
  for (const trigger of document.querySelectorAll("[data-open-search]")) {
    trigger.addEventListener("click", openSearch);
    const shortcut = trigger.querySelector("kbd");
    if (shortcut && /Mac|iPhone|iPad/.test(navigator.platform)) shortcut.textContent = "⌘ K";
  }
  input.addEventListener("input", renderHits);
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter") results.querySelector("a")?.click();
    if (event.key === "ArrowDown") {
      event.preventDefault();
      results.querySelector("a")?.focus();
    }
  });
  results.addEventListener("keydown", (event) => {
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      const hit = event.target;
      if (event.key === "ArrowUp") (hit.previousElementSibling || input).focus();
      else hit.nextElementSibling?.focus();
    }
  });
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (search.open) search.close();
      else openSearch();
    }
  });

  // Keep linked images and their native link actions intact.
  const viewer = document.getElementById("kb-figure-dialog");
  const canvas = document.getElementById("kb-figure-body");
  const title = document.getElementById("kb-figure-title");
  const picture = new Image();
  canvas.append(picture);
  function fit() {
    picture.style.width = "";
    picture.style.height = "";
    canvas.scrollTop = canvas.scrollLeft = 0;
  }
  for (const control of viewer.querySelectorAll("[data-zoom]")) {
    control.addEventListener("click", () => {
      if (control.dataset.zoom === "fit") return fit();
      const factor = control.dataset.zoom === "in" ? 1.5 : 1 / 1.5;
      const rect = picture.getBoundingClientRect();
      const ratio = picture.naturalWidth && picture.naturalHeight ?
        picture.naturalWidth / picture.naturalHeight : rect.width / rect.height;
      if (!Number.isFinite(ratio) || ratio <= 0) return;
      const width = Math.min(picture.width, picture.height * ratio) * factor;
      if (width < 48 || width > 16000) return;
      picture.style.width = width + "px";
      picture.style.height = "auto";
    });
  }
  for (const image of document.querySelectorAll(".md-body img")) {
    if (image.closest("a,button")) continue;
    const button = element("button", "zoom-image");
    button.type = "button";
    button.setAttribute("aria-label", "放大查看" + (image.alt || "插图"));
    image.replaceWith(button);
    button.append(image);
    button.addEventListener("click", () => {
      title.textContent = image.alt || "查看插图";
      picture.alt = image.alt;
      picture.src = image.currentSrc || image.src;
      fit();
      viewer.showModal();
    });
  }

  // Keep the active heading stable as long sections scroll through the viewport.
  const headings = [...document.querySelectorAll(".kb-outline a")].map((link) => ({
    link, heading: document.getElementById(link.getAttribute("href").slice(1)),
  })).filter((item) => item.heading);
  if (headings.length) {
    let active;
    function updateHeading() {
      let next = headings[0].link;
      for (const { link, heading } of headings) {
        if (heading.getBoundingClientRect().top > 96) break;
        next = link;
      }
      if (next === active) return;
      active?.classList.remove("is-active");
      next.classList.add("is-active");
      active = next;
    }
    updateHeading();
    window.addEventListener("scroll", updateHeading, {passive: true});
  }
})();
