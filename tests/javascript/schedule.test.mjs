import assert from "node:assert/strict";
import test from "node:test";

import {
    buildSubmission, checkSchedule, createClock, createInterval, describeReplacement, getAccess, getAccountZones, getAvailableApps, importSchedule,
} from "../../src/sanea/core/static/sanea/js/schedule.js";

function createWeeklyForm() {
    return {
        version: "abc", mode: "restrict", shared: true, schedule_name: "Week", recipients: ["Alex", "Sam"], zones: ["UTC"],
        intervals: [{
            ...createInterval(127, "16:00", "19:00"), id: "9007199254740993", max_duration: "60", break_duration: "10",
            apps: [{
                id: "456", name: "Firefox", enabled: true, max_time: "30", max_launches: "",
                detections: [{app_id: "desktop:firefox.desktop"}],
            }],
        }],
    };
}

test("edit retains the interval ID, application identity and draft version", () => {
    const state = createWeeklyForm();
    assert.deepEqual(JSON.parse(buildSubmission(state).intervals), state.intervals);
    state.intervals[0].since = "15:45";
    state.intervals[0].apps[0].max_time = "35";

    const fields = buildSubmission(state);
    const [row] = JSON.parse(fields.intervals);
    assert.equal(fields.version, "abc");
    assert.equal(row.id, "9007199254740993");
    assert.equal(row.weekdays, 127);
    assert.equal(row.since, "15:45");
    assert.equal(row.apps[0].id, "456");
    assert.equal(row.apps[0].detections[0].app_id, "desktop:firefox.desktop");
    assert.equal(row.apps[0].max_time, "35");
});

test("splitting weekends creates an interval, not another application", () => {
    const state = createWeeklyForm();
    state.intervals[0].weekdays = 31;
    const weekend = createInterval(96, "10:00", "18:00");
    weekend.apps = structuredClone(state.intervals[0].apps);
    weekend.apps[0].max_time = "45";
    state.intervals.push(weekend);

    const [week, rest] = JSON.parse(buildSubmission(state).intervals);
    assert.equal(week.weekdays, 31);
    assert.equal(rest.weekdays, 96);
    assert.equal(rest.id, "");
    assert.equal(rest.apps[0].id, week.apps[0].id);
    assert.equal(week.apps[0].max_time, "30");
    assert.equal(rest.apps[0].max_time, "45");
});

test("the picker reuses shared applications and local edits without repeating selected limits", () => {
    const {intervals} = createWeeklyForm();
    const [weekday] = intervals;
    const weekend = createInterval(96);
    const catalogue = structuredClone(weekday.apps);
    const remote = {id: "789", name: "Firefox", detections: [{app_id: "flatpak:org.mozilla.firefox"}]};
    catalogue.push(remote);
    weekday.apps[0].detections.push({prc_name: "firefox", prc_name_match: "exact"});

    assert.deepEqual(getAvailableApps(catalogue, intervals, weekday), [remote]);
    assert.deepEqual(getAvailableApps(catalogue, intervals, weekend), [weekday.apps[0], remote]);
    assert.equal(catalogue[0].detections.length, 1);
});

test("monitoring only does not submit unsaved quota changes", () => {
    const state = createWeeklyForm();
    state.intervals[0].apps[0].max_time = "11";
    state.mode = "observe";
    assert.deepEqual(buildSubmission(state), {mode: "observe", version: "abc"});
});

test("preview respects half-open times, the end of day, and the next week", () => {
    const intervals = [createInterval(1, "16:00", "19:00")];
    assert.deepEqual(getAccess(intervals, 0, "16:00"), {open: true});
    assert.deepEqual(getAccess(intervals, 0, "19:00"), {open: false, day: 0, clock: "16:00"});
    assert.deepEqual(getAccess(intervals, 6, "19:48"), {open: false, day: 0, clock: "16:00"});
    intervals.push(createInterval(1, "19:00", "24:00"));
    assert.equal(checkSchedule(intervals), "");
    assert.equal(getAccess(intervals, 0, "23:59").open, true);
    intervals[1].since = "18:59";
    assert.equal(checkSchedule(intervals), "overlap");
    intervals[1].till = "24:01";
    assert.equal(checkSchedule(intervals), "time");
    intervals[1].weekdays = 0;
    assert.equal(checkSchedule(intervals), "day");
    assert.equal(checkSchedule([]), "empty");
});

test("copying settings retains both versions and the source identities for validation", () => {
    const target = {version: "dest", intervals: [], mode: "observe"};
    const draft = createWeeklyForm();
    assert.equal(importSchedule(target, draft, "12", "copy"), true);
    assert.deepEqual(getAccountZones(target, "Asia/Novosibirsk"), ["Asia/Novosibirsk"]);
    target.intervals[0].apps[0].max_time = "12";
    assert.equal(draft.intervals[0].apps[0].max_time, "30");
    const fields = buildSubmission(target);
    const [row] = JSON.parse(fields.intervals);
    assert.equal(fields.version, "dest");
    assert.equal(fields.source_version, draft.version);
    assert.equal(fields.scope, "copy");
    assert.equal(fields.source, "12");
    assert.equal(row.id, draft.intervals[0].id);
    assert.equal(row.apps[0].id, "456");
    assert.equal(row.apps[0].max_time, "12");
    assert.equal(fields.mode, "restrict");
});

test("replacement distinguishes a shared assignment from a copy and treats names literally", () => {
    const labels = {replace: "{previous} to {next}", replaceCopy: "copy {next} instead of {previous}"};
    assert.equal(describeReplacement(labels, "", "School"), "");
    assert.equal(describeReplacement(labels, "School", ""), "");
    assert.equal(describeReplacement(labels, "{next}", "$&"), "{next} to $&");
    assert.equal(describeReplacement(labels, "School", "Weekend", true), "copy Weekend instead of School");
});

test("incomplete or inactive schedules cannot overwrite a draft", () => {
    const target = createWeeklyForm();
    const before = buildSubmission(target);
    assert.equal(importSchedule(target, {...createWeeklyForm(), mode: "observe"}, "42", "copy"), false);
    assert.equal(importSchedule(target, {...createWeeklyForm(), intervals: []}, "42", "copy"), false);
    assert.deepEqual(buildSubmission(target), before);
});

test("the same instant crosses midnight only on the eastern computer", () => {
    const instant = new Date("2026-12-20T17:00:00Z");
    const west = createClock("UTC")(instant);
    const east = createClock("Asia/Novosibirsk")(instant);
    assert.deepEqual(west, {day: 6, time: "17:00"});
    assert.deepEqual(east, {day: 0, time: "00:00"});
    const schedule = [createInterval(1)];
    assert.equal(getAccess(schedule, west.day, west.time).open, false);
    assert.equal(getAccess(schedule, east.day, east.time).open, true);
});

test("inactive intervals and blocked sessions do not promise access", () => {
    const interval = createInterval();
    const ignored = {...interval, enabled: false};
    assert.equal(checkSchedule([ignored, interval]), "");
    assert.equal(checkSchedule([ignored]), "empty");
    interval.max_sessions = "0";
    assert.deepEqual(getAccess([ignored, interval], 6, "23:59"), {open: false});
    interval.max_sessions = "";
    interval.max_duration = "0.5";
    assert.equal(getAccess([interval], 6, "23:59").open, false);
    interval.quotas_enabled = false;
    assert.equal(getAccess([interval], 6, "23:59").open, true);
});

test("abandoning a shared edit does not mutate either schedule", () => {
    const original = createWeeklyForm();
    const source = createWeeklyForm();
    const draft = structuredClone(original);
    assert.equal(importSchedule(draft, source, "33", "all"), true);
    assert.deepEqual(getAccountZones(draft, "Asia/Novosibirsk"), ["Asia/Novosibirsk", "UTC"]);
    draft.intervals[0].apps[0].max_launches = "2";
    assert.equal(buildSubmission(draft).scope, "all");
    draft.mode = "disabled";
    assert.deepEqual(buildSubmission(draft), {mode: "disabled", version: original.version});
    assert.deepEqual(original, createWeeklyForm());
    assert.deepEqual(source, original);
});
