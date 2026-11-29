(() => {
    const section = document.currentScript?.dataset.section;
    if (section) {
        const sectionPath = new URL(section, document.baseURI).pathname.replace(/\/$/, "");
        for (const link of document.querySelectorAll("#menu a")) {
            if (link.pathname.replace(/\/$/, "") === sectionPath) {
                link.setAttribute("aria-current", location.pathname.replace(/\/$/, "") === sectionPath ? "page" : "location");
            }
        }
    }

    const doc = document.querySelector(".clean-doc");
    if (!doc) return;

    const outline = doc.querySelector(".clean-doc-outline");
    const menu = doc.querySelector(".clean-doc-toc-menu");
    if (!outline || !menu) return;

    function targetOf(hash) {
        // Handwritten fragment links may contain a literal percent sign.
        try {
            return document.getElementById(decodeURIComponent(hash.slice(1)));
        } catch {
            return document.getElementById(hash.slice(1));
        }
    }

    const mobileLinks = menu.querySelectorAll("nav a");
    const entries = Array.from(outline.querySelectorAll("nav a"), (link, index) => ({
        link,
        mobileLink: mobileLinks[index],
        heading: targetOf(link.hash)
    })).filter(entry => entry.heading && entry.mobileLink);
    if (!entries.length) return;

    // Keep handwritten tables and their anchors, including annotations and custom link labels.
    const legacyContents = document.getElementById("目录");
    const list = legacyContents?.nextElementSibling;
    let foldedContents;
    if (legacyContents?.matches(".clean-doc-content > :is(h1,h2,h3,h4,h5,h6)") && list?.matches("ul, ol")) {
        foldedContents = document.createElement("details");
        foldedContents.className = "clean-doc-authored-toc";
        const summary = document.createElement("summary");
        legacyContents.before(foldedContents);
        summary.append(legacyContents);
        foldedContents.append(summary, list);
    }

    function revealContents(target) {
        if (target === legacyContents && target) {
            if (foldedContents) foldedContents.open = true;
            else if (target === doc && menu.offsetWidth) menu.open = true;
        }
    }

    menu.addEventListener("click", event => {
        const link = event.target.closest("nav a");
        if (!link) return;
        const heading = targetOf(link.hash);
        if (!heading) return;
        menu.open = false;
        revealContents(heading);
        heading.tabIndex = -1;
        heading.focus({preventScroll: true});
    }, true);
    outline.addEventListener("click", event => {
        const link = event.target.closest("a");
        if (link) revealContents(targetOf(link.hash));
    });
    const onFragmentChange = () => revealContents(targetOf(location.hash));
    window.addEventListener("hashchange", onFragmentChange);
    onFragmentChange();

    const header = document.querySelector(".header");
    let selected;
    let scheduled = false;
    const desktopShortcut = outline.querySelector("button.clean-doc-nav-title");
    const mobileShortcut = menu.querySelector("summary");
    const branchSelector = "details.clean-doc-toc-branch";
    const autoOpened = new Set();

    function showCurrentBranches(entry) {
        const path = new Set();
        for (const link of [entry.link, entry.mobileLink]) {
            const children = link.nextElementSibling;
            if (children?.matches(branchSelector)) path.add(children);
            for (let branch = link.closest(branchSelector); branch; branch = branch.parentElement.closest(branchSelector)) {
                path.add(branch);
            }
        }
        for (const branch of autoOpened) {
            if (!path.has(branch) && !branch.contains(document.activeElement)) {
                branch.open = false;
                autoOpened.delete(branch);
            }
        }
        for (const branch of path) {
            if (!branch.open) {
                branch.open = true;
                autoOpened.add(branch);
            }
        }
    }

    // A branch the reader opens by hand stays available while scrolling.
    doc.addEventListener("click", event => {
        const toggle = event.target.closest("details.clean-doc-toc-branch > summary");
        if (toggle) autoOpened.delete(toggle.parentElement);
    });

    function syncContentsShortcut() {
        const active = outline.clientHeight ? desktopShortcut : mobileShortcut;
        const inactive = active === desktopShortcut ? mobileShortcut : desktopShortcut;
        inactive.removeAttribute("accesskey");
        active.accessKey = "c";
    }
    desktopShortcut.addEventListener("click", () => {
        const entry = selected || entries[0];
        showCurrentBranches(entry);
        entry.link.focus();
    });

    function markSection() {
        scheduled = false;
        const threshold = Math.max(0, header?.getBoundingClientRect().bottom || 0) + 24;
        let first = 0;
        let end = entries.length;
        while (first < end) {
            const middle = Math.floor((first + end) / 2);
            if (entries[middle].heading.getBoundingClientRect().top <= threshold) first = middle + 1;
            else end = middle;
        }
        const current = entries[Math.max(0, first - 1)];
        if (selected === current) return;
        if (selected) {
            selected.link.removeAttribute("aria-current");
            selected.mobileLink.removeAttribute("aria-current");
        }
        current.link.setAttribute("aria-current", "location");
        current.mobileLink.setAttribute("aria-current", "location");
        selected = current;
        showCurrentBranches(current);

        if (outline.clientHeight) {
            const item = current.link.getBoundingClientRect();
            const panel = outline.getBoundingClientRect();
            if (item.bottom > panel.bottom) outline.scrollTop += item.bottom - panel.bottom;
            else if (item.top < panel.top) outline.scrollTop -= panel.top - item.top;
        }
    }

    function scheduleUpdate() {
        if (scheduled) return;
        scheduled = true;
        requestAnimationFrame(markSection);
    }

    window.addEventListener("scroll", scheduleUpdate, {passive: true});
    window.addEventListener("resize", () => {
        syncContentsShortcut();
        scheduleUpdate();
    });
    window.addEventListener("load", scheduleUpdate);
    syncContentsShortcut();
    markSection();
})();
