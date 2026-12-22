import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { createEvents } from "./support/events.mjs";

const script = readFileSync(new URL("../../src/sanea/core/static/sanea/js/computers.js", import.meta.url), "utf8");

const createRegion = (id, content, commands = []) => ({
    id, content,
    get innerHTML() { return this.content + commands.map((command) => `${command.id}:${command.open}`).join(";"); },
    get outerHTML() { return `${this.id}:${this.innerHTML}`; },
    querySelector(selector) {
        return commands.find((command) => selector === `#${command.id}`);
    },
    querySelectorAll: () => commands.filter((command) => command.open),
});

const createPage = (refreshId = "computer-live-refresh") => {
    const body = createEvents();
    const refresh = { id: refreshId };
    const elements = new Map([[refreshId, refresh]]);
    const document = {
        ...createEvents(), body, hidden: false,
        getElementById: (id) => elements.get(id),
    };
    const requests = [];
    const window = { htmx: { trigger: (...args) => requests.push(args) } };
    const responses = new Map();
    class DOMParser {
        parseFromString(response) {
            return { getElementById: (id) => responses.get(response)?.id === id ? responses.get(response) : null };
        }
    }
    runInNewContext(script, { document, window, DOMParser });
    return { document, window, body, elements, requests, refresh, responses };
};

const buildSwap = (page, target, response = "result") => ({
    target, requestConfig: { elt: page.refresh }, shouldSwap: true, serverResponse: response,
});

test("only changed computer cards are swapped, preserving focus during idle polls", () => {
    const page = createPage();
    const target = createRegion("computer-table", "cards");
    page.responses.set("result", createRegion(target.id, "cards"));
    const unchanged = buildSwap(page, target);

    page.body.emit("htmx:beforeSwap", { detail: unchanged });

    assert.equal(unchanged.shouldSwap, false);

    const replacement = createRegion(target.id, "new cards");
    page.responses.set("result", replacement);
    const changed = buildSwap(page, target);
    page.body.emit("htmx:beforeSwap", { detail: changed });

    assert.equal(changed.shouldSwap, true);
    assert.equal(changed.serverResponse, replacement.outerHTML);
});

test("background requests and in-flight responses pause for both read-only and editable computer dialogs", () => {
    const page = createPage();
    page.elements.set("computer-editor", { querySelector: () => ({}) });
    let prevented = false;
    const event = { detail: { elt: page.refresh }, preventDefault: () => { prevented = true; } };
    const detail = buildSwap(page, createRegion("computer-table", "rows"));

    page.body.emit("htmx:beforeRequest", event);
    page.body.emit("htmx:beforeSwap", { detail });
    assert.equal(prevented, true);
    assert.equal(detail.shouldSwap, false);

    page.elements.delete("computer-editor");
    prevented = false;
    detail.shouldSwap = true;
    page.body.emit("htmx:beforeRequest", event);
    page.body.emit("htmx:beforeSwap", { detail });
    assert.equal(prevented, false);
    assert.equal(detail.shouldSwap, true);
});

test("log filtering only announces empty results, never a bare line count", () => {
    const page = createPage();
    const search = {};
    const output = {textContent: "INFO connected\nWARN unavailable"};
    const copy = {};
    const notice = {dataset: {empty: "No matches"}};
    const fields = {"[data-log-search]": search, "[data-log-output]": output, "[data-copy-lines]": copy, "[role=status]": notice};
    page.elements.set("computer-editor", {querySelector: selector => fields[selector]});
    page.document.emit("DOMContentLoaded");

    search.value = "warn";
    search.oninput();
    assert.equal(output.textContent, "WARN unavailable");
    assert.equal(notice.textContent, "");
    search.value = "failed";
    search.oninput();
    assert.equal(notice.textContent, "No matches");
    assert.equal(copy.disabled, true);

    search.value = "";
    search.oninput();
    assert.equal(notice.textContent, "");
    assert.equal(copy.disabled, false);
    assert.equal(output.textContent, "INFO connected\nWARN unavailable");
});

test("issue presets clear the previous day and wait for a calendar selection", () => {
    const {document} = createPage();
    const period = {value: "day"};
    const day = {value: "", focus() { this.focused = true; }};
    const submitted = [];
    const form = {
        id: "issue-filter",
        elements: {"issues-day": day, "issues-period": period},
        requestSubmit() { submitted.push([period.value, day.value]); },
    };
    const change = () => document.emit("change", {target: {form}});

    change();
    assert.equal(day.focused, true);
    assert.deepEqual(submitted, []);

    day.value = "2026-12-21";
    change();
    period.value = "30-days";
    change();
    assert.deepEqual(submitted, [["day", "2026-12-21"], ["30-days", ""]]);
});

test("explicit dialog and filter requests are never blocked by the background refresh guard", () => {
    const page = createPage();
    page.elements.set("computer-editor", { querySelector: () => ({}) });

    for (const id of ["computer-save", "computer-configure-12", "computer-details-open-12", "command-filter"]) {
        const detail = { target: createRegion("computer-editor", "details"), requestConfig: { elt: { id } }, shouldSwap: true };
        page.body.emit("htmx:beforeRequest", {
            detail: { elt: { id } }, preventDefault: () => assert.fail(`Blocked explicit request ${id}`),
        });
        page.body.emit("htmx:beforeSwap", { detail });
        assert.equal(detail.shouldSwap, true);
    }
});

test("command polling retains expanded rows while applying new statuses, and skips truly unchanged results", () => {
    const page = createPage("command-live-refresh");
    const current = createRegion("command-history-results", "pending", [
        { id: "command-12", open: true }, { id: "command-removed", open: true },
    ]);
    const refreshedCommand = { id: "command-12", open: false };
    const replacement = createRegion(current.id, "done", [refreshedCommand]);
    page.responses.set("result", replacement);
    const detail = buildSwap(page, current);

    page.body.emit("htmx:beforeSwap", { detail });
    assert.equal(detail.shouldSwap, true);
    assert.equal(refreshedCommand.open, true);
    assert.match(detail.serverResponse, /done/);

    page.responses.set("result", createRegion(current.id, "done", [{ id: "command-12", open: false }]));
    const unchanged = buildSwap(page, replacement);
    page.body.emit("htmx:beforeSwap", { detail: unchanged });
    assert.equal(unchanged.shouldSwap, false);
});

test("visibility refresh uses only the current page and is harmless without HTMX", () => {
    const page = createPage("command-live-refresh");
    page.document.hidden = true;
    page.document.emit("visibilitychange");
    assert.equal(page.requests.length, 0);
    page.document.hidden = false;
    page.document.emit("visibilitychange");
    assert.deepEqual(page.requests, [[page.refresh, "computer-refresh"]]);
    delete page.window.htmx;
    page.document.emit("visibilitychange");
    assert.equal(page.requests.length, 1);
});

test("the registration clock and progress use the remaining time and refresh only at expiry", () => {
    const countdown = readFileSync(new URL("../../src/sanea/core/static/sanea/js/registration-window.js", import.meta.url), "utf8");
    const progress = { max: 30000 };
    const timer = {
        isConnected: true,
        dataset: { registrationCountdown: "12500" },
        parentElement: { querySelector: (selector) => selector === "progress" ? progress : null },
    };
    let elapsed = 0;
    let refreshes = 0;
    const pending = [];
    const document = {
        ...createEvents(), body: createEvents(),
        querySelectorAll: () => [timer],
        getElementById: (id) => id === "registration-refresh" ? { click() { refreshes++; } } : null,
    };
    runInNewContext(countdown, {
        document, performance: { now: () => elapsed }, window: { setTimeout: (callback) => pending.push(callback) },
    });

    document.body.emit("htmx:afterSwap", { target: document });
    document.body.emit("htmx:afterSwap", { target: document });

    assert.equal(timer.textContent, "00:13");
    assert.equal(progress.value, 12500);
    assert.equal(pending.length, 1);

    elapsed = 12450;
    pending.shift()();
    assert.equal(timer.textContent, "00:01");
    assert.equal(progress.value, 50);
    assert.equal(refreshes, 0);

    elapsed = 12600;
    pending.shift()();
    assert.equal(timer.textContent, "00:00");
    assert.equal(progress.value, 0);
    assert.equal(refreshes, 1);
    assert.equal(pending.length, 0);
});
