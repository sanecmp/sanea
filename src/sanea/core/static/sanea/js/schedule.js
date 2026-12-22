export function createClock(timeZone) {
    const clock = new Intl.DateTimeFormat("en-GB", {
        timeZone, weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    return (at = new Date()) => {
        const parts = Object.fromEntries(clock.formatToParts(at).map(part => [part.type, part.value]));
        return {day: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(parts.weekday),
            time: parts.hour + ":" + parts.minute};
    };
}

export function createInterval(weekdays = 127, since = "00:00", till = "24:00") {
    return {
        id: "", weekdays, since, till, enabled: true, quotas_enabled: true,
        max_sessions: "", max_duration: "", break_duration: "0", apps: [],
    };
}

export function importSchedule(target, draft, schedule, scope) {
    if (!schedule || !["all", "copy"].includes(scope) || draft.mode !== "restrict" || checkSchedule(draft.intervals)) {
        return false;
    }
    // Send source identities even when copying. Only the server allocates new IDs.
    Object.assign(target, {
        mode: "restrict", source: schedule, source_version: draft.version, scope, shared: true,
        schedule_name: draft.schedule_name, recipients: draft.recipients, zones: draft.zones,
        intervals: structuredClone(draft.intervals),
    });
    return true;
}

export function getAccountZones(state, zone) {
    return state.scope === "all" ? [zone, ...state.zones] : [zone];
}

export function describeReplacement(labels, previous, next, copy = false) {
    if (!previous || !next) return "";
    const message = copy ? labels.replaceCopy : labels.replace;
    return message.replace(/\{(previous|next)\}/g, (_, key) => key === "previous" ? previous : next);
}

export function getAvailableApps(entries, intervals, selected) {
    const choices = new Map(entries.map(item => [item.id, item]));
    for (const interval of intervals) {
        for (const app of interval.apps) {
            // Unsaved detection edits take precedence over the stored catalogue.
            if (app.id) choices.set(app.id, app);
        }
    }
    for (const app of selected.apps) choices.delete(app.id);
    return [...choices.values()];
}

export function buildSubmission(state) {
    const {intervals, mode, version, source, source_version, scope} = state;
    const fields = {mode, version};
    if (mode !== "restrict") return fields;
    if (source) Object.assign(fields, {source, source_version});
    if (scope) fields.scope = scope;
    fields.intervals = JSON.stringify(intervals);
    return fields;
}

export function checkSchedule(intervals) {
    const clock = /^([01]\d|2[0-3]):[0-5]\d$/;
    if (!intervals.some(item => item.enabled)) return "empty";
    for (const [index, item] of intervals.entries()) {
        if (!item.weekdays) return "day";
        if (!clock.test(item.since) || (!clock.test(item.till) && item.till !== "24:00") ||
            item.since >= item.till) return "time";
        if (item.enabled && intervals.slice(0, index).some(other => other.enabled && other.since < item.till &&
            other.till > item.since && (item.weekdays & other.weekdays))) return "overlap";
    }
    return "";
}

export function allowsSessions(item) {
    // Sanex refuses sessions shorter than one minute even before the first tick.
    return item.enabled && (!item.quotas_enabled || (
        (item.max_sessions === "" || Number(item.max_sessions) > 0) &&
        (item.max_duration === "" || Math.round(Number(item.max_duration) * 60) >= 60)
    ));
}

export function getAccess(intervals, day, clock) {
    const allowed = intervals.filter(allowsSessions);
    if (allowed.some(item => (item.weekdays & (1 << day)) && item.since <= clock && clock < item.till)) {
        return {open: true};
    }
    for (let offset = 0; offset <= 7; offset++) {
        const weekday = (day + offset) % 7;
        const starts = allowed.filter(item => (item.weekdays & (1 << weekday)) && (offset || item.since > clock))
            .map(item => item.since).sort();
        if (starts.length) return {open: false, day: weekday, clock: starts[0]};
    }
    return {open: false};
}
