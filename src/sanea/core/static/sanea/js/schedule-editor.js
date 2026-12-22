// Relative imports do not inherit the editor's staticv query string.
const {allowsSessions, buildSubmission, checkSchedule, createClock, createInterval, describeReplacement, getAccess, getAccountZones, getAvailableApps, importSchedule} =
    await import("./schedule.js" + new URL(import.meta.url).search);

function createElement(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
}

function initializeEditor(form) {
    const readData = id => JSON.parse(document.getElementById(id).textContent);
    const before = readData("schedule-data");
    const labels = form.dataset;
    const get = selector => form.querySelector(selector);
    const all = selector => form.querySelectorAll(selector);
    const picker = get("[data-interval]");
    const presets = [...all("[data-days]")];
    const dayFormat = new Intl.DateTimeFormat(document.documentElement.lang, {weekday: "short", timeZone: "UTC"});
    const weekdays = Array.from({length: 7}, (_, index) => dayFormat.format(new Date(Date.UTC(2024, 0, index + 1))));
    const scheduleName = get("[name=name]");
    const targets = [...all("[data-target-zone]")];
    const getSelected = () => targets.filter(input => input.checked);
    const zones = new Map();
    if (scheduleName && !before.intervals.length) before.intervals.push(createInterval());

    function getLocalAccess() {
        const selectedZones = scheduleName ? getSelected().map(input => input.dataset.targetZone) : getAccountZones(state, labels.zone);
        return [...new Set(selectedZones)].map(zone => {
            if (!zones.has(zone)) zones.set(zone, createClock(zone));
            const {day, time} = zones.get(zone)();
            return {zone, day, time, access: getAccess(state.intervals, day, time)};
        });
    }
    const suggestions = Object.entries(readData("app-options"));
    const catalogue = readData("app-catalogue");
    const processes = new Map(Object.entries(readData("app-processes")));
    const title = get("[data-title]").textContent;
    const error = get("[data-save-error]");
    let state = structuredClone(before);
    const initialInterval = () => state.intervals.find(item => item.enabled && location.hash === "#interval-" + item.id)
        || state.intervals.find(item => item.enabled) || state.intervals[0];
    let selected = initialInterval();
    let dirty = false;
    let validating = false;

    function describe(item, index) {
        const preset = presets.find(button => Number(button.dataset.days) === item.weekdays);
        const days = preset?.textContent || weekdays.filter((_, day) => item.weekdays & (1 << day)).join(", ");
        const display = days || labels.intervalLabel + " " + (index + 1);
        return (item.enabled ? "" : labels.omitted + " · ") + display + " · " +
            (item.since || "–:–") + "–" + (item.till || "–:–");
    }

    function getProcess(app) {
        const [rule] = app.detections;
        if (app.detections.length !== 1) return "";
        return rule.prc_name_match === "exact" ? rule.prc_name : processes.get(rule.app_id) || "";
    }

    function matches(app, id, process) {
        return app.detections.some(rule => {
            if (rule.exe || rule.wnd_title) return false;
            if (rule.app_id) return rule.app_id === id && !rule.prc_name;
            return rule.prc_name_match === "exact" && rule.prc_name === process;
        });
    }

    function makeApplication(name, id) {
        const rule = id ? {app_id: id} : {prc_name: name, prc_name_match: "exact"};
        return {id: "", name: name.slice(0, 160), enabled: true, detections: [rule], max_time: "", max_launches: ""};
    }

    function closeActions(menu) {
        menu.open = false;
        menu.querySelector("summary").focus();
    }

    document.addEventListener("click", event => {
        const menu = get(".rule-actions[open]");
        if (menu && !menu.contains(event.target)) menu.open = false;
    });
    form.addEventListener("keydown", event => {
        const menu = get(".rule-actions[open]");
        if (event.key === "Escape" && menu) closeActions(menu);
    });

    function renderActions(container, item) {
        const menu = container.querySelector(".rule-actions");
        for (const button of menu.querySelectorAll("[data-flag]")) {
            const {flag, on, off} = button.dataset;
            button.textContent = item[flag] ? off : on;
            button.hidden = flag === "quotas_enabled" && !item.enabled;
            button.onclick = () => {
                item[flag] = !item[flag];
                closeActions(menu);
                renderActions(container, item);
                refresh();
            };
        }
        if (item === selected) container.classList.toggle("omitted", !item.enabled);
        else container.querySelector("[data-paused]").hidden = item.enabled;
    }

    function renderApp(app) {
        const row = get("template[data-app]").content.firstElementChild.cloneNode(true);
        row.dataset.limitedProcess = getProcess(app);
        renderActions(row, app);
        for (const field of row.querySelectorAll("[data-limit]")) {
            const key = field.dataset.limit;
            field.value = app[key];
            field.setAttribute("aria-label", app.name + " · " + field.closest("label").textContent.trim());
            field.oninput = () => { app[key] = field.validity.badInput ? null : field.value; };
        }
        row.querySelector("[data-remove]").onclick = () => {
            selected.apps.splice(selected.apps.indexOf(app), 1);
            render();
            get("[data-add-app]").focus();
        };
        row.querySelector("[data-app-name]").textContent = app.name;
        row.querySelector("[data-count]").textContent = app.detections.length;
        row.querySelector("[data-edit-rules]").onclick = async () => {
            const {editDetections} = await import("./detections.js" + new URL(import.meta.url).search);
            const rules = await editDetections(app.name, app.detections);
            if (!rules) return;
            for (const other of state.intervals.flatMap(item => item.apps)) {
                if (other === app || (app.id && other.id === app.id)) other.detections = rules;
            }
            render();
        };
        const logo = row.querySelector(".app-logo");
        logo.textContent = Array.from(app.name)[0]?.toUpperCase() || "";
        logo.dataset.app = app.name.toLowerCase();
        return row;
    }

    get("[data-add-app]").onclick = () => {
        const modal = document.getElementById("add-application");
        const dialogForm = modal.querySelector("form");
        const {app, process, minutes, launches} = dialogForm.elements;
        const problem = modal.querySelector("[role=alert]");
        const available = getAvailableApps(catalogue.entries, state.intervals, selected);
        for (const [id, name] of suggestions) {
            if (![...available, ...selected.apps].some(item => matches(item, id, processes.get(id)))) {
                available.push(makeApplication(name, id));
            }
        }
        dialogForm.reset();
        problem.textContent = "";
        app.replaceChildren(app.querySelector('[value=""]'), ...available.map((item, index) => {
            const duplicate = available.some(other => other !== item && other.name === item.name);
            const detail = item.id ? "#" + item.id : item.detections[0].app_id;
            return new Option(duplicate ? item.name + " · " + detail : item.name, index);
        }));
        app.closest("label").hidden = !available.length;
        app.value = available.length ? "0" : "";
        app.onchange = () => {
            process.closest("label").hidden = Boolean(app.value);
            process.required = !app.value;
        };
        app.onchange();
        dialogForm.onsubmit = event => {
            event.preventDefault();
            const typed = process.value.trim();
            const item = app.value ? structuredClone(available[Number(app.value)]) : makeApplication(typed, "");
            if (!item.name || (!minutes.value && !launches.value)) {
                problem.textContent = item.name ? labels.quota : labels.invalid;
                return;
            }
            if (!app.value && selected.apps.some(other => matches(other, "", typed))) {
                problem.textContent = labels.duplicate;
                return;
            }
            selected.apps.push({...item, enabled: true, max_time: minutes.value, max_launches: launches.value});
            modal.close();
            render();
        };
        modal.showModal();
    };

    function render() {
        const restrict = state.mode === "restrict";
        all("[data-mode]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.mode === state.mode)));
        all("[data-mode-info]").forEach(node => { node.hidden = node.dataset.modeInfo !== state.mode; });
        get("[data-schedule]").hidden = get(".side").hidden = !restrict;
        get("[data-slot]").hidden = picker.hidden = !selected;
        if (!scheduleName) {
            const current = get("[data-current-schedule]");
            if (current) current.hidden = state.shared;
            get("[data-hours]").hidden = Boolean(current && !state.shared);
            get("[data-sharing]").hidden = !state.shared;
            get("[data-name]").textContent = state.schedule_name;
            get("[data-recipients]").replaceChildren(...state.recipients.map(name => createElement("li", name)));
        }
        picker.replaceChildren(...state.intervals.map((item, index) => new Option(describe(item, index), index)));
        if (selected) {
            picker.selectedIndex = state.intervals.indexOf(selected);
            renderActions(get("[data-slot]"), selected);
            for (const input of all("[data-clock],[data-field]")) {
                const key = input.dataset.clock || input.dataset.field;
                input.value = selected[key];
                input.oninput = () => { selected[key] = input.validity.badInput ? null : input.value.trim(); };
            }
        }
        get("[data-apps]").replaceChildren(...(selected?.apps || []).map(renderApp));
        refresh();
    }

    function drawPreview(container) {
        if (scheduleName) container.append(createElement("p", labels.local, "hint"));
        const week = createElement("div", undefined, "week");
        const minutes = value => Number(value.slice(0, 2)) * 60 + Number(value.slice(3));
        const axis = createElement("div", undefined, "axis");
        for (const hour of [0, 6, 12, 18, 24]) axis.append(createElement("span", hour));
        week.append(createElement("span"), axis);
        weekdays.forEach((name, index) => {
            const track = createElement("div", undefined, "track");
            for (const item of state.intervals) {
                if (!allowsSessions(item) || !(item.weekdays & (1 << index))) continue;
                const bar = createElement("i");
                bar.style.left = minutes(item.since) / 14.4 + "%";
                bar.style.right = (1440 - minutes(item.till)) / 14.4 + "%";
                bar.title = describe(item);
                bar.classList.toggle("selected", item === selected);
                track.append(bar);
            }
            week.append(createElement("span", name), track);
        });
        container.append(week);
        const localAccess = getLocalAccess();
        for (const {zone, day, time, access} of localAccess) {
            const clock = createElement("p", zone + " · " + weekdays[day] + ", " + time, "hint");
            if (scheduleName || localAccess.length > 1) container.append(clock);
            else container.prepend(clock);
            const notice = createElement("div", access.open ? labels.open : labels.closed, "summary");
            if (!access.open) {
                notice.classList.add("warn");
                if (access.clock) notice.append(createElement("p", labels.next + ": " + weekdays[access.day] + ", " + access.clock));
            }
            container.append(notice);
        }
    }

    function checkBudgets() {
        for (const item of state.intervals) {
            if (!item.break_duration || ![item.max_sessions, ...item.apps.map(app => app.max_launches)]
                .every(value => /^\d{0,10}$/.test(value))) return {item, message: labels.invalid};
            if ([item.break_duration, item.max_duration, ...item.apps.map(app => app.max_time)]
                .some(value => value === null || Number(value) < 0)) return {item, message: labels.invalid};
            if (item.apps.some(app => !app.max_time && !app.max_launches)) return {item, message: labels.quota};
        }
        return null;
    }

    function refresh() {
        const restrict = state.mode === "restrict";
        const scheduleChanged = Boolean(state.source) || JSON.stringify(state.intervals) !== JSON.stringify(before.intervals);
        dirty = state.mode !== before.mode || (restrict && (scheduleChanged || state.scope === "copy"));
        if (scheduleName) {
            dirty ||= scheduleName.value !== before.schedule_name;
            for (const input of targets) {
                const changed = input.checked !== input.defaultChecked;
                dirty ||= changed;
                const row = input.closest("label");
                const next = scheduleName.value.trim();
                const message = changed && input.checked ? describeReplacement(labels, input.dataset.previous, next) : "";
                const replacement = row.querySelector(".replacement");
                replacement.hidden = !message;
                replacement.textContent = message;
                row.querySelector("small").hidden = Boolean(message);
                const change = row.querySelector("small strong");
                change.hidden = !changed || Boolean(message);
                if (changed && !message) {
                    const {fallback, observe} = get(".targets").dataset;
                    change.textContent = "→ " + (input.checked ? next || fallback : observe);
                }
            }
            const count = getSelected().length;
            get("[data-target-count]").textContent = count ? labels.assigned + ": " + count : labels.unassigned;
        } else {
            get("[data-open=assign-dialog]").hidden = dirty;
            get("[data-suspended]").hidden = restrict || !dirty || !(before.intervals.length || scheduleChanged);
            const message = state.source
                ? describeReplacement(labels, before.schedule_name, state.schedule_name, state.scope === "copy") : "";
            get("[data-shared-name]").hidden = Boolean(message);
            get("[data-replacement]").hidden = !message;
            get("[data-replacement]").textContent = message;
            get("[data-together]").hidden = state.scope === "copy";
            get("[data-apart]").hidden = state.scope !== "copy";
        }
        get(".actions").hidden = !dirty;
        get("[data-title]").textContent = dirty ? labels.after : title;
        const showLimits = restrict && selected?.enabled && selected.quotas_enabled;
        get("[data-unlimited]").hidden = !selected?.enabled || selected.quotas_enabled;
        all("[data-budgets]").forEach(node => { node.hidden = !showLimits; });
        all("[data-scope]").forEach(button => button.setAttribute("aria-pressed", String(state.scope === button.dataset.scope)));
        get("[data-budget-warning]").hidden = state.scope !== "copy";
        if (selected) {
            presets.forEach(button => button.setAttribute("aria-pressed", String(Number(button.dataset.days) === selected.weekdays)));
            all(".days button").forEach((button, index) => {
                button.setAttribute("aria-pressed", String(Boolean(selected.weekdays & (1 << index))));
            });
            const label = describe(selected, picker.selectedIndex);
            picker.selectedOptions[0].textContent = label;
            all("[data-selected]").forEach(node => { node.textContent = label; });
        }
        const excluded = readData("excluded-names");
        const conflicts = new Set(state.intervals.filter(item => item.enabled && item.quotas_enabled)
            .flatMap(item => item.apps.filter(app => app.enabled && excluded.includes(getProcess(app))).map(app => app.name)));
        get("[data-excluded]").hidden = !restrict || !conflicts.size;
        get("[data-excluded] span").textContent = [...conflicts].join(", ");
        const preview = get("[data-preview]");
        preview.replaceChildren();
        const problem = get("[data-problem]");
        const scheduleError = checkSchedule(state.intervals);
        if (restrict && !scheduleError) drawPreview(preview);
        const warning = labels[scheduleError] || checkBudgets()?.message ||
            (!scheduleName && state.shared && scheduleChanged && !state.scope ? labels.choose : "");
        problem.textContent = restrict && validating ? warning : "";
        problem.hidden = !problem.textContent;
    }

    function showError(text) {
        error.textContent = text;
        error.hidden = false;
        error.scrollIntoView({block: "center"});
    }

    function enableLimits() {
        state.mode = "restrict";
        if (!state.intervals.length) state.intervals.push(createInterval());
        selected ??= state.intervals[0];
    }

    picker.onchange = () => {
        selected = state.intervals[picker.selectedIndex];
        render();
    };
    for (const button of presets) {
        button.onclick = () => {
            selected.weekdays = Number(button.dataset.days);
            refresh();
        };
    }
    weekdays.forEach((name, day) => {
        const button = createElement("button", name);
        button.type = "button";
        button.onclick = () => {
            selected.weekdays ^= 1 << day;
            refresh();
        };
        get(".days").append(button);
    });
    get("[data-add-slot]").onclick = () => {
        const used = state.intervals.reduce((mask, item) => item.enabled ? mask | item.weekdays : mask, 0);
        selected = createInterval(127 ^ used, "", "");
        state.intervals.push(selected);
        validating = false;
        render();
        get("[data-clock]").focus();
    };
    get("[data-remove-slot]").onclick = event => {
        event.currentTarget.closest("details").open = false;
        const index = picker.selectedIndex;
        state.intervals.splice(index, 1);
        selected = state.intervals[index] || state.intervals.at(-1);
        render();
        (selected ? picker : get("[data-add-slot]")).focus();
    };
    all("[data-scope]").forEach(button => {
        button.onclick = () => {
            state.scope = button.dataset.scope;
            refresh();
        };
    });
    const copy = document.getElementById("copy-settings");
    if (copy) {
        const dialogForm = copy.querySelector("form");
        dialogForm.onsubmit = async event => {
            event.preventDefault();
            const failure = dialogForm.querySelector("[data-failure]");
            const source = dialogForm.elements.source;
            const controller = new AbortController();
            const cancel = () => controller.abort();
            copy.addEventListener("close", cancel, {once: true});
            const fields = dialogForm.querySelectorAll("select, [type=submit]");
            fields.forEach(node => { node.disabled = true; });
            try {
                const response = await fetch(source.value, {mode: "same-origin", signal: controller.signal});
                const draft = response.ok && await response.json();
                if (!copy.open || controller.signal.aborted) return;
                if (!draft || !importSchedule(state, draft, source.selectedOptions[0].dataset.schedule, event.submitter.value)) {
                    failure.textContent = dialogForm.dataset.loadError;
                    return;
                }
                selected = state.intervals.find(item => item.enabled);
                validating = false;
                copy.close();
                render();
                get("[data-schedule]").scrollIntoView({block: "start"});
            } catch {
                if (!controller.signal.aborted) failure.textContent = dialogForm.dataset.loadError;
            } finally {
                fields.forEach(node => { node.disabled = false; });
                copy.removeEventListener("close", cancel);
            }
        };
    }

    all("[data-mode]").forEach(button => {
        button.onclick = () => {
            if (button.dataset.mode === state.mode) return;
            if (button.dataset.mode === "restrict") enableLimits();
            else state.mode = button.dataset.mode;
            validating = false;
            render();
        };
    });
    form.oninput = event => {
        if (event.target !== picker) refresh();
    };
    get("[data-cancel]").onclick = () => {
        validating = false;
        error.hidden = true;
        form.reset();
        state = structuredClone(before);
        selected = initialInterval();
        render();
    };
    window.addEventListener("beforeunload", event => {
        if (dirty) event.preventDefault();
    });
    form.onsubmit = async event => {
        event.preventDefault();
        if (!dirty || form.inert) return;
        error.hidden = true;
        if (state.mode === "restrict") {
            validating = true;
            const invalid = checkBudgets();
            if (invalid && !checkSchedule(state.intervals) && selected !== invalid.item) {
                selected = invalid.item;
                render();
            } else refresh();
            const problem = get("[data-problem]");
            if (!problem.hidden) {
                const node = problem.textContent === labels.choose ? get("[data-sharing]") : problem;
                node.scrollIntoView({block: "center"});
                return;
            }
            if (!form.reportValidity()) return;
            if (getLocalAccess().some(item => !item.access.open) && !window.confirm(labels.confirm)) return;
        }
        const data = new FormData(form);
        if (scheduleName) data.set("targets", JSON.stringify(getSelected().map(input => input.value)));
        data.set("catalogue_version", catalogue.version);
        for (const [name, value] of Object.entries(buildSubmission(state))) data.set(name, value);
        form.inert = true;
        try {
            const response = await fetch(form.action, {
                method: "POST", body: data, mode: "same-origin", headers: {Accept: "application/json"},
            });
            const result = await response.json();
            if (response.ok && result.url) {
                dirty = false;
                location.replace(result.url);
                return;
            }
            showError(result.error || error.dataset.failure);
        } catch {
            showError(error.dataset.failure);
        } finally {
            form.inert = false;
        }
    };

    render();
    form.hidden = false;
    document.addEventListener("exclusions-saved", () => {
        const delivery = get(".delivery");
        if (delivery) {
            delivery.className = "delivery wait";
            delivery.textContent = labels.pending;
            delivery.title = labels.status + ": " + labels.pending;
        }
        refresh();
    });
    window.setInterval(refresh, 60000);
}

const card = document.getElementById("schedule-card");
if (card) initializeEditor(card);
