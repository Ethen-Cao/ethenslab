(() => {
  const content = document.querySelector(".clean-doc-content");
  if (!content) return;

  // Mermaid inserts SVGs asynchronously. PlantUML replaces its source with an image.
  const staticDiagram = '.clean-doc-content > svg[viewBox][role="img"]';
  const figures = "p > img:only-child, figure > img, img[data-plantuml], .mermaid > svg, " + staticDiagram;

  function updateSize(viewport) {
    const image = viewport.firstElementChild;
    const width = image instanceof SVGSVGElement ? image.viewBox.baseVal.width : image.naturalWidth;
    const panel = viewport.parentElement;
    const toggle = panel.firstElementChild;
    const canExpand = width > viewport.clientWidth + 1;
    toggle.hidden = !canExpand;
    if (width > 0) panel.style.setProperty("--clean-doc-figure-width", width + "px");
    if (!canExpand) {
      panel.classList.remove("is-native");
      toggle.setAttribute("aria-pressed", "false");
      viewport.removeAttribute("tabindex");
    }
  }

  const observer = typeof ResizeObserver === "function"
    ? new ResizeObserver(entries => entries.forEach(entry => updateSize(entry.target)))
    : null;

  function addViewer(image) {
    if (image.closest(".clean-doc-figure, a, button, svg foreignObject") || image.hasAttribute("onclick")) return;
    if (image.matches(staticDiagram) && image.querySelector("a, script, [tabindex], [onclick]")) return;
    // Preserve inline images in prose and the structure of embedded interactive diagrams.
    if (image.parentElement.matches("p") && image.parentElement.textContent.trim()) return;
    // Keep the browser's alt text visible while the image is loading or if it fails.
    if (image instanceof HTMLImageElement && !image.naturalWidth) {
      if (!image.complete) {
        image.addEventListener("load", () => {
          if (content.contains(image)) addViewer(image);
        }, {once: true});
      }
      return;
    }
    const panel = document.createElement("span");
    panel.className = "clean-doc-figure";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "clean-doc-figure-toggle";
    toggle.textContent = "原图尺寸";
    toggle.hidden = true;
    toggle.setAttribute("aria-pressed", "false");
    const viewport = document.createElement("span");
    viewport.className = "clean-doc-figure-viewport";
    viewport.setAttribute("role", "group");
    viewport.setAttribute("aria-label", image.getAttribute("alt") || "正文图表");
    image.replaceWith(panel);
    panel.append(toggle, viewport);
    viewport.append(image);

    toggle.addEventListener("click", () => {
      const expanded = panel.classList.toggle("is-native");
      toggle.setAttribute("aria-pressed", String(expanded));
      if (expanded) viewport.tabIndex = 0;
      else {
        viewport.removeAttribute("tabindex");
        viewport.scrollTo(0, 0);
      }
    });
    image.addEventListener("load", () => updateSize(viewport), {once: true});
    if (observer) observer.observe(viewport);
    updateSize(viewport);
  }

  function scan(node) {
    if (!(node instanceof Element)) return;
    if (node.matches(figures)) addViewer(node);
    else node.querySelectorAll(figures).forEach(addViewer);
  }

  scan(content);
  new MutationObserver(records => {
    for (const record of records) record.addedNodes.forEach(scan);
  }).observe(content, {subtree: true, childList: true});

  if (!observer) addEventListener("resize", () => {
    content.querySelectorAll(".clean-doc-figure-viewport").forEach(updateSize);
  });
})();
