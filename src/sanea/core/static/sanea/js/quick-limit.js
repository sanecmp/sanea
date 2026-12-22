export async function openQuickLimit(button, window, editDetections) {
    const {document, FormData, Option, fetch, location} = window;
    // History restoration can replace the whole dashboard, not just its report.
    const dialog = document.getElementById("quick-limit");
    if (dialog.open) return;
    const form = dialog.querySelector("form");
    const get = selector => form.querySelector(selector);
    const labels = form.dataset;
    const {application, interval, minutes} = form.elements;
    const save = get("[type=submit]");
    const problem = get("[role=alert]");
    const loading = get("[data-loading]");
    const configure = get("[data-configure]");
    const endpoint = button.dataset.quickLimit;
    const controller = new AbortController();
    const {signal} = controller;
    let selected;

    function displayName(name) {
        const logo = get(".app-logo");
        logo.dataset.app = name.toLowerCase();
        logo.textContent = Array.from(name)[0]?.toUpperCase() || "";
        get("[data-name]").textContent = name;
    }

    function showError(text) {
        problem.textContent = text;
        problem.hidden = false;
    }

    form.reset();
    form.onsubmit = event => event.preventDefault();
    form.querySelectorAll("[data-dismiss]").forEach(node => { node.onclick = () => dialog.close(); });
    dialog.onclose = () => controller.abort();
    dialog.oncancel = event => { if (form.inert) event.preventDefault(); };
    displayName(button.dataset.name);
    get("[data-recipient]").textContent = "";
    get("[data-fields]").hidden = get("[data-candidates]").hidden = true;
    save.hidden = problem.hidden = configure.hidden = true;
    configure.href = button.closest("section").querySelector("[data-settings]").href;
    loading.hidden = false;
    dialog.showModal();

    let draft;
    try {
        const response = await fetch(endpoint, {mode: "same-origin", signal});
        draft = await response.json();
        if (signal.aborted || !dialog.open) return;
        loading.hidden = true;
        if (!response.ok || !draft.intervals.length || !draft.applications.length) {
            configure.hidden = false;
            return showError(draft.error || labels.noInterval);
        }
    } catch {
        if (signal.aborted) return;
        loading.hidden = false;
        configure.hidden = false;
        return showError(labels.loadError);
    }

    const {applications, intervals, daily, shared, schedule_name, recipients, recipient, mode} = draft;
    const enabling = mode !== "restrict";
    get("[data-recipient]").textContent = recipient;
    get("[data-enable-note]").hidden = !enabling;
    get("[data-new]").hidden = Boolean(schedule_name);
    get("[data-existing]").hidden = !schedule_name;
    get("[data-shared]").hidden = !shared;
    get("[data-shared] strong span").textContent = schedule_name;
    get(".people").replaceChildren(...recipients.map(name => {
        const entry = document.createElement("span");
        entry.textContent = name;
        return entry;
    }));
    get("[data-slots]").hidden = daily;
    get(".duration").textContent = daily ? labels.day : labels.interval;
    interval.replaceChildren(...intervals.map(item => new Option(item.label, item.id)));
    save.textContent = shared ? labels.saveAll : enabling ? labels.enable : labels.save;

    const presets = form.querySelectorAll("[data-time]");
    function highlight() {
        problem.hidden = true;
        minutes.removeAttribute("aria-invalid");
        presets.forEach(node => node.setAttribute("aria-pressed", String(node.dataset.time === minutes.value)));
    }
    function selectInterval() {
        const quotas = selected.quotas;
        const {minutes: duration, launches, reason} = quotas[interval.value] || {};
        problem.hidden = true;
        configure.hidden = get("[data-reason]").hidden = !reason;
        get("[data-reason]").textContent = reason || "";
        save.hidden = get("[data-editable]").hidden = Boolean(reason);
        if (reason) {
            configure.hash = "interval-" + interval.value;
            return;
        }
        minutes.value = duration || "30";
        get("[data-launches]").hidden = !launches;
        get("[data-launches] strong").textContent = launches || "";
        get("[data-unlimited-time]").hidden = Boolean(duration);
        const others = intervals.filter(item => item.id !== interval.value && quotas[item.id]?.minutes && !quotas[item.id].reason);
        get("[data-other]").hidden = intervals.length === 1;
        get("[data-other] span").textContent = others.length === 1 ?
            others[0].label + " · " + quotas[others[0].id].minutes + " " + get(".number small").textContent : "";
        highlight();
    }
    function selectApplication() {
        selected = applications.find(item => item.id === application.value);
        if (!selected) return;
        get("[data-fields]").hidden = false;
        displayName(selected.name);
        get("[data-count]").textContent = selected.detections.length;
        get("[data-global]").hidden = !selected.modified;
        selectInterval();
        if (save.hidden) return;
        minutes.focus({preventScroll: true});
        minutes.select();
    }

    minutes.oninput = highlight;
    presets.forEach(node => {
        node.onclick = () => {
            minutes.value = node.dataset.time;
            highlight();
        };
    });
    interval.onchange = selectInterval;
    application.onchange = selectApplication;
    application.replaceChildren(...applications.map(item => {
        const duplicate = applications.some(other => other !== item && other.name === item.name);
        return new Option(duplicate ? item.name + " · #" + item.id : item.name, item.id);
    }));
    if (applications.length > 1) {
        const placeholder = new Option(labels.choose, "-");
        placeholder.disabled = true;
        application.prepend(placeholder);
        application.selectedIndex = 0;
        get("[data-candidates]").hidden = false;
        application.focus();
    } else {
        selectApplication();
    }

    get("[data-rules]").onclick = async () => {
        const rules = await editDetections(selected.name, selected.detections);
        if (rules === null || signal.aborted) return;
        selected.detections = rules;
        selected.modified = true;
        get("[data-count]").textContent = rules.length;
        get("[data-global]").hidden = false;
        highlight();
    };

    form.onsubmit = async event => {
        event.preventDefault();
        if (form.inert || !selected || save.hidden) return;
        if (!/^\d+$/.test(minutes.value) || !minutes.validity.valid) {
            showError(labels.invalid);
            minutes.setAttribute("aria-invalid", "true");
            minutes.focus();
            return;
        }
        const data = new FormData(form);
        data.set("version", draft.version);
        data.set("detections", JSON.stringify(selected.detections));
        if (shared) data.set("scope", "all");
        form.inert = true;
        try {
            const response = await fetch(endpoint, {
                method: "POST", body: data, mode: "same-origin", headers: {Accept: "application/json"},
            });
            const result = await response.json();
            if (!dialog.isConnected) return;
            if (response.ok && result.ok) {
                location.reload();
                return;
            }
            showError(result.error || labels.saveError);
        } catch {
            showError(labels.saveError);
        } finally {
            form.inert = false;
        }
    };
}

if (typeof document !== "undefined") {
    const {editDetections} = await import("./detections.js" + new URL(import.meta.url).search);
    document.addEventListener("click", event => {
        const button = event.target.closest("[data-quick-limit]");
        if (button) openQuickLimit(button, window, editDetections);
    });
}
