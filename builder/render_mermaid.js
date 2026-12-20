// Build-time only. Input and output are JSON text nodes in an isolated local page.
(async () => {
  const diagrams = JSON.parse(document.getElementById("input").textContent);
  const results = [];
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    suppressErrorRendering: true,
    deterministicIds: true,
    deterministicIDSeed: "kb",
    handDrawnSeed: 1,
    fontFamily: 'Arial, "Noto Sans CJK SC", sans-serif',
    htmlLabels: false,
    flowchart: { htmlLabels: false },
  });
  for (const [id, source] of diagrams) {
    try {
      const { svg } = await mermaid.render(id, source);
      // Give standalone images their measured size, including in the zoom dialog.
      const xml = new DOMParser().parseFromString(svg, "image/svg+xml");
      const root = xml.documentElement;
      if (root.localName !== "svg") throw new Error("Mermaid 未生成有效的 SVG");
      // Mermaid 11 numbers sequence actors across the entire batch, even
      // with deterministicIds. Keep each standalone SVG independent of drafts.
      if (root.getAttribute("aria-roledescription") === "sequence") {
        const numbers = new Map();
        for (const node of root.querySelectorAll("[id]")) {
          const match = /^(actor|actor-man-torso|actor-man-arms|root-)(\d+)$/.exec(node.id);
          if (!match) continue;
          const [, prefix, key] = match;
          if (!numbers.has(key)) numbers.set(key, numbers.size);
          node.id = prefix + numbers.get(key);
        }
      }
      const { width, height } = root.viewBox.baseVal;
      if (width > 0 && height > 0) {
        root.setAttribute("width", Math.ceil(width));
        root.setAttribute("height", Math.ceil(height));
        root.style.removeProperty("max-width");
      }
      results.push({ svg: new XMLSerializer().serializeToString(root) });
    } catch (error) {
      results.push({ error: String(error) });
    }
  }
  const output = document.createElement("pre");
  output.id = "result";
  output.textContent = JSON.stringify(results);
  document.body.replaceChildren(output);
})();
