import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { createEvents } from "./support/events.mjs";

const script = readFileSync(new URL("../../src/sanea/core/static/sanea/js/activity-charts.js", import.meta.url), "utf8");

function createElement(tag) {
    return {
        tag, children: [], dataset: {}, style: {setProperty(name, value) { this[name] = value; }},
        append(...nodes) { this.children.push(...nodes); },
        setAttribute(name, value) { this[name] = value; },
        get firstElementChild() { return this.children[0]; },
    };
}

function createPage() {
    const payload = {
        labels: ["13.10", "14.10"], ticks: ["Tue", "Wed"],
        datasets: [
            {label: "Demo", data: [3661, 0], backgroundColor: "green"},
            {label: "<i>Other</i>", data: [59, 0], backgroundColor: "orange"},
        ],
        units: {hour: "h", minute: "min", second: "sec"},
        tooltipTitles: ["13.10.2026 — 14.10.2026", "14.10.2026 — 15.10.2026"],
    };
    const elements = new Map([
        ["activity-chart", createElement("div")],
        ["activity-chart-data", {textContent: JSON.stringify(payload)}],
    ]);
    const document = {...createEvents(), createElement, getElementById: id => elements.get(id)};
    runInNewContext(script, {document});
    return {document, elements};
}

test("stacked activity bars show exact times in focusable tooltips and keep empty days", () => {
    const {document, elements} = createPage();
    document.emit("DOMContentLoaded");

    const [active, empty] = elements.get("activity-chart").children;
    const [minutes, bar, label, tip] = active.children;
    assert.equal(active.tabIndex, 0);
    assert.equal(active["aria-label"], "13.10.2026 — 14.10.2026 · 1 h 2 min · Demo: 1 h 1 min 1 sec · <i>Other</i>: 59 sec");
    assert.equal(minutes.textContent, "62");
    assert.equal(label.textContent, "Tue");
    assert.equal(bar.style.height, "100%");
    assert.deepEqual(bar.children.map(part => part.style.flex), ["3661", "59"]);
    assert.equal(tip.children[2].children[1], "<i>Other</i>");
    assert.equal(empty.children[1].style.height, "0%");
});

test("HTMX refresh draws a replacement once without duplicating columns", () => {
    const {document, elements} = createPage();
    document.emit("DOMContentLoaded");
    const dialog = {open: true};
    elements.set("quick-limit", dialog);
    const swap = (openList = null) => {
        const target = {id: "activity-usage", querySelector: () => openList};
        const event = {target, preventDefault() { this.cancelled = true; }};
        document.emit("htmx:beforeSwap", event);
        return !event.cancelled;
    };
    assert.equal(swap(), false);
    dialog.open = false;
    assert.equal(swap({open: true}), false);
    assert.equal(swap(), true);
    document.emit("htmx:load");
    assert.equal(elements.get("activity-chart").children.length, 2);

    elements.set("activity-chart", createElement("div"));
    document.emit("htmx:load");
    assert.equal(elements.get("activity-chart").children.length, 2);
});
