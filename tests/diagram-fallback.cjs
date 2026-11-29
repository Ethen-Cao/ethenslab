// Exercise the built page's diagram hooks without a CDN connection.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const html = fs.readFileSync(process.argv[2], "utf8");
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map(match => match[1]);
const adapter = scripts.find(script => script.includes("plantumlEncoder"));
const initialize = scripts.find(script => script.includes("mermaid.initialize"));
assert.ok(adapter && initialize, "Diagram integration scripts must be present");

let autoRender = false;
const mermaid = {initialize: options => { autoRender = options.startOnLoad; }};
vm.runInNewContext(initialize, {window: {mermaid}, mermaid});
assert.equal(autoRender, true);
vm.runInNewContext(initialize, {window: {}});
vm.runInNewContext(adapter, {window: {}});

const images = [];
const codes = ["primary", "legacy"].map(source => ({
    innerText: source,
    parentElement: {replaceWith(image) { this.replacement = image; }}
}));
const document = {
    querySelectorAll(selector) {
        for (const spelling of ["plantuml", "planuml"]) {
            assert.ok(selector.includes("code.language-" + spelling));
        }
        return codes;
    },
    createElement(tag) {
        assert.equal(tag, "img");
        const image = {
            style: {}, dataset: {}, handlers: {},
            addEventListener(event, callback) { this.handlers[event] = callback; }
        };
        images.push(image);
        return image;
    }
};
const plantumlEncoder = {encode: source => "encoded-" + source};
vm.runInNewContext(adapter, {window: {plantumlEncoder}, plantumlEncoder, document});

for (const [index, code] of codes.entries()) {
    const image = images[index];
    assert.equal(image.src, "https://www.plantuml.com/plantuml/svg/encoded-" + code.innerText);
    assert.equal(code.parentElement.replacement, undefined, "Keep the source while loading");
}
images[0].handlers.load();
assert.equal(codes[0].parentElement.replacement, images[0]);
images[1].handlers.error?.();
assert.equal(codes[1].parentElement.replacement, undefined, "Keep the source after failure");
console.log("Diagram initialization, both spellings and image failure fallback passed.");
