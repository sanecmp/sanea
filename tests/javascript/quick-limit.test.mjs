import assert from "node:assert/strict";
import test from "node:test";

import { openQuickLimit } from "../../src/sanea/core/static/sanea/js/quick-limit.js";

const createSelect = () => ({
    focus() {},
    replaceChildren(...options) { this.options = options; this.selectedIndex = 0; },
    prepend(option) { this.options.unshift(option); },
    get value() { return this.options[this.selectedIndex].value; },
});

function createPage(ids, paused = false) {
    const application = createSelect();
    const interval = createSelect();
    const minutes = {focus() {}, select() {}, removeAttribute() {}, setAttribute() {}, validity: {valid: true}};
    const nodes = {".app-logo": {dataset: {}}, ".people": {replaceChildren() {}}};
    const get = selector => nodes[selector] ??= {};
    const form = {
        elements: {application, interval, minutes}, dataset: {invalid: "Check minutes"}, reset() {},
        querySelector: get, querySelectorAll: selector => selector === "[data-dismiss]" ? [get(selector)] : [],
    };
    const dialog = {
        querySelector: () => form, isConnected: true,
        showModal() { this.open = true; }, close() { this.open = false; this.onclose(); },
    };
    const document = {getElementById: () => dialog, createElement: () => ({})};
    const button = {dataset: {name: "Firefox", quickLimit: "run-42"}, closest: () => form};
    const location = {reloads: 0, reload() { this.reloads++; }};
    const requests = [];
    async function fetch(url, options) {
        requests.push({url, ...options});
        return {ok: true, json: async () => options.body ? {ok: true} : {
            version: "draft", shared: true, mode: "restrict", recipients: ["Alex", "Sam"],
            intervals: [{id: "7", label: "Weekdays"}, {id: "9", label: "Weekends"}],
            applications: ids.map(id => ({
                id, name: "Firefox", quotas: {"7": {minutes: "45", launches: "3", reason: paused ? "Paused" : ""}}, detections: [{app_id: "desktop:firefox"}],
            })),
        }};
    }

    class FormData extends Map {
        constructor(form) { super(Object.entries(form.elements).map(([name, field]) => [name, field.value])); }
    }
    function Option(text, value) { return {text, value}; }
    const editDetections = async (name, rules) => [...rules, {app_id: "flatpak:org.mozilla.firefox"}];
    const open = () => openQuickLimit(button, {document, location, fetch, FormData, Option}, editDetections);
    const submit = () => form.onsubmit({preventDefault() {}});
    return {get, dialog, open, submit, application, interval, minutes, requests, location};
}

test("cancelling while loading or after editing detection rules never publishes a draft", async () => {
    const {open, get, dialog, requests} = createPage(["12"]);
    const pending = open();
    assert.equal(dialog.open, true);
    get("[data-dismiss]").onclick();
    assert.ok(requests[0].signal.aborted);
    await pending;
    assert.equal(get("[data-fields]").hidden, true);

    await open();
    await get("[data-rules]").onclick();
    assert.equal(get("[data-count]").textContent, 2);
    get("[data-dismiss]").onclick();
    assert.equal(dialog.open, false);

    await open();
    assert.equal(get("[data-count]").textContent, 1);
    assert.equal(requests.length, 3);
    assert.ok(requests.every(request => !request.body));
});

test("a paused limit links to settings without blocking the other interval", async () => {
    const {open, submit, get, interval, minutes, requests} = createPage(["12"], true);
    await open();
    assert.equal(get("[data-reason]").textContent, "Paused");
    assert.equal(get("[data-configure]").hidden, false);
    assert.equal(get("[data-configure]").hash, "interval-7");
    assert.equal(get("[data-editable]").hidden, true);
    await submit();
    assert.equal(requests.length, 1);
    interval.selectedIndex = 1;
    interval.onchange();
    assert.equal(get("[data-configure]").hidden, true);
    assert.equal(get("[data-editable]").hidden, false);
    assert.equal(get("[data-launches]").hidden, true);
    assert.equal(minutes.value, "30");
});

test("ambiguous applications require an explicit choice and only one valid submission", async () => {
    const {open, submit, get, application, minutes, requests, location} = createPage(["12", "19"]);
    await open();
    assert.equal(get("[data-fields]").hidden, true);
    assert.notEqual(application.options[1].text, application.options[2].text);
    await submit();
    application.selectedIndex = 2;
    application.onchange();
    assert.equal(minutes.value, "45");
    assert.equal(get("[data-launches] strong").textContent, "3");
    minutes.value = "1.5";
    await submit();
    assert.equal(get("[role=alert]").textContent, "Check minutes");
    assert.equal(requests.length, 1);

    minutes.value = "15";
    await get("[data-rules]").onclick();
    await Promise.all([submit(), submit()]);

    assert.equal(requests.length, 2);
    const {url, method, body} = requests[1];
    assert.equal(url, "run-42");
    assert.equal(method, "POST");
    assert.deepEqual(Object.fromEntries(body), {
        application: "19", interval: "7", minutes: "15", scope: "all", version: "draft",
        detections: JSON.stringify([{app_id: "desktop:firefox"}, {app_id: "flatpak:org.mozilla.firefox"}]),
    });
    assert.equal(location.reloads, 1);
});
