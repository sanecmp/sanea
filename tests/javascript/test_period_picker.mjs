import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { createEvents } from "./support/events.mjs";

const scripts = ["period-picker", "activity-charts"].map(name =>
    readFileSync(new URL(`../../src/sanea/core/static/sanea/js/${name}.js`, import.meta.url), "utf8")
);

function createPage(language = "ru-RU") {
    const input = (name, value) => ({
        name, value, attributes: {},
        setAttribute(name, value) { this.attributes[name] = value; },
    });
    const period = input("period", "7-days");
    const field = {
        ...input("day", ""), isConnected: true,
        dataset: {periodField: "period", periodDefault: "today"},
        form: {id: "activity-filter", elements: {period, namedItem: name => name === "period" ? period : null}},
        matches: () => true,
        querySelectorAll: () => [],
    };
    const document = {
        ...createEvents(), documentElement: {lang: language},
        querySelectorAll: () => [field], getElementById: () => null,
    };
    let destroyed = 0;
    const flatpickr = (input, settings) => {
        input._flatpickr = {settings, destroy() { destroyed += 1; }};
    };
    flatpickr.l10ns = {ru: {firstDayOfWeek: 1}};
    const microtasks = [];
    const window = {flatpickr, location: {search: ""}};

    for (const script of scripts) {
        runInNewContext(script, {document, window, URLSearchParams, queueMicrotask: callback => microtasks.push(callback)});
    }
    return {document, field, period, window, microtasks, get destroyed() { return destroyed; }};
}

for (const native of [false, true]) {
    test(`${native ? "native" : "Flatpickr"} calendar keeps preset periods until a day is selected and cleared`, () => {
        const {document, field, period, window} = createPage();
        if (native) delete window.flatpickr;

        document.emit("DOMContentLoaded");
        assert.equal(period.value, "7-days");
        document.emit("change", {target: field});
        assert.equal(period.value, "7-days");

        period.value = "30-days";
        document.emit("change", {target: field});
        assert.equal(period.value, "30-days");

        field.value = "2026-10-02";
        document.emit("change", {target: field});
        assert.equal(period.value, "day");

        field.value = "";
        document.emit("change", {target: field});
        assert.equal(period.value, "today");
    });
}

test("activity calendar survives swaps and history without duplicate instances", () => {
    const page = createPage();
    const {document, field, period, window} = page;
    document.emit("DOMContentLoaded");
    const instance = field._flatpickr;
    assert.equal(instance.settings.locale, window.flatpickr.l10ns.ru);
    assert.equal(instance.settings.monthSelectorType, "static");
    document.emit("htmx:load", {detail: {elt: field}});
    assert.equal(field._flatpickr, instance);

    document.emit("htmx:beforeCleanupElement", {detail: {elt: field}});
    assert.equal(page.destroyed, 1);
    field.value = "2026-10-02";
    document.emit("htmx:load", {detail: {elt: field}});
    assert.equal(period.value, "day");

    document.emit("htmx:beforeHistorySave", {detail: {historyElt: document}});
    assert.equal(page.destroyed, 2);
    assert.equal(field.attributes.value, "2026-10-02");
    assert.equal(period.attributes.value, "day");
    assert.equal(field._flatpickr, undefined);
    page.microtasks.forEach(callback => callback());
    assert.ok(field._flatpickr);
});

test("history restores the report's URL selection, not the outgoing form", () => {
    const {document, field, period, window} = createPage("en");
    document.emit("DOMContentLoaded");
    assert.equal(field._flatpickr.settings.locale, "default");

    window.location.search = "?day=2026-10-23";
    document.emit("htmx:historyRestore");
    assert.equal(period.value, "day");
    assert.equal(field.value, "2026-10-23");

    window.location.search = "?period=30-days";
    document.emit("htmx:historyRestore");
    assert.equal(period.value, "30-days");
    assert.equal(field.value, "");

    window.location.search = "";
    document.emit("htmx:historyRestore");
    assert.equal(period.value, "today");
    assert.equal(field.value, "");
});
