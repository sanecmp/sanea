// Keep edits local to this dialog. The outer limit form owns the only save request.
export async function editDetections(name, detections) {
    const dialog = document.getElementById("detections-dialog");
    const form = dialog.querySelector("form");
    const list = form.querySelector("[data-rule-list]");
    const error = form.querySelector("[role=alert]");
    const add = form.querySelector("[data-add-rule]");
    const save = form.querySelector("[type=submit]");
    const ruleTemplate = dialog.querySelector("template[data-rule]").content.firstElementChild;
    const conditionTemplate = dialog.querySelector("template[data-condition]").content.firstElementChild;
    const fields = [...conditionTemplate.querySelector("[data-field]").options].map(option => option.value);
    const logo = form.querySelector(".app-logo");
    logo.textContent = Array.from(name)[0]?.toUpperCase() || "";
    logo.dataset.app = name.toLowerCase();
    form.querySelector("[data-name]").textContent = name;
    list.replaceChildren();
    error.hidden = true;
    let result = null;
    let original;

    function readRule(box) {
        const values = {};
        for (const field of fields) {
            values[field] = null;
            if (field !== "app_id") values[field + "_match"] = null;
        }
        for (const row of box.querySelector("[data-conditions]").children) {
            const field = row.querySelector("[data-field]").value;
            values[field] = row.querySelector("input").value;
            if (field !== "app_id") values[field + "_match"] = row.querySelector("[data-match]").value;
        }
        return values;
    }

    function changed() {
        error.hidden = true;
        if (original) save.disabled = JSON.stringify(Array.from(list.children, readRule)) === original;
    }

    function showEditor(active) {
        for (const box of list.children) {
            const editing = box === active;
            const overview = box.querySelector("[data-overview]");
            const editor = box.querySelector("[data-editor]");
            overview.hidden = editing;
            editor.hidden = !editing;
            const remove = box.querySelector("[data-remove-rule]");
            remove.hidden = list.children.length === 1;
            if (editing) editor.querySelector("[data-actions]").append(remove);
            else overview.append(remove);
        }
        if (active) active.querySelector("input").focus();
    }

    function refreshRule(box) {
        const rows = [...box.querySelector("[data-conditions]").children];
        const used = rows.map(row => row.querySelector("[data-field]").value);
        const summary = box.querySelector("[data-summary]");
        summary.replaceChildren();
        for (const [index, row] of rows.entries()) {
            const field = row.querySelector("[data-field]");
            for (const option of field.options) option.disabled = !option.selected && used.includes(option.value);
            const selected = field.selectedOptions[0];
            const match = row.querySelector("[data-match]");
            match.parentElement.hidden = field.value === "app_id";
            if (field.value === "app_id") match.value = "exact";
            const input = row.querySelector("input");
            input.setAttribute("aria-label", selected.textContent);
            input.placeholder = selected.dataset.example;
            input.maxLength = Number(selected.dataset.max);
            row.querySelector("[data-remove-condition]").hidden = rows.length === 1;

            const label = document.createElement("small");
            const comparison = match.value === "exact" ? "" : " · " + match.selectedOptions[0].textContent;
            const prefix = index ? row.querySelector(".connector").textContent + " · " : "";
            label.textContent = prefix + selected.textContent + comparison;
            const value = document.createElement("b");
            value.textContent = input.value;
            summary.append(label, value);
        }
        const next = ["prc_name", ...fields].find(field => !used.includes(field));
        const more = box.querySelector("[data-add-condition]");
        more.hidden = !next;
        more.onclick = () => {
            const input = addCondition(box, next, "", "exact");
            refreshRule(box);
            input.focus();
        };
        changed();
    }

    function addCondition(box, field, value, match) {
        const row = conditionTemplate.cloneNode(true);
        const input = row.querySelector("input");
        input.value = value;
        row.querySelector("[data-field]").value = field;
        row.querySelector("[data-match]").value = match || "exact";
        row.querySelector("[data-remove-condition]").onclick = () => {
            row.remove();
            refreshRule(box);
            box.querySelector("input").focus();
        };
        row.onchange = () => refreshRule(box);
        box.querySelector("[data-conditions]").append(row);
        return input;
    }

    function validate() {
        const seen = new Set();
        for (const box of list.children) {
            const missing = [...box.querySelectorAll("input")].find(input =>
                !input.value.trim() || input.value.length > input.maxLength);
            const rule = JSON.stringify(readRule(box));
            if (!missing && !seen.has(rule)) {
                seen.add(rule);
                continue;
            }
            showEditor(box);
            error.textContent = !missing ? error.dataset.duplicate :
                missing.value.trim() ? error.dataset.length : error.dataset.missing;
            error.hidden = false;
            missing?.focus();
            return false;
        }
        return true;
    }

    function addRule(rule) {
        const box = ruleTemplate.cloneNode(true);
        const edit = box.querySelector("[data-edit]");
        const remove = box.querySelector("[data-remove-rule]");
        for (const field of fields) {
            if (rule[field] != null) addCondition(box, field, rule[field], rule[field + "_match"]);
        }
        edit.onclick = () => {
            if (validate()) showEditor(box);
        };
        remove.onclick = () => {
            const sibling = box.nextElementSibling || box.previousElementSibling;
            box.remove();
            showEditor(null);
            changed();
            sibling.querySelector("[data-edit]").focus();
        };
        box.querySelector("[data-done]").onclick = () => {
            if (!validate()) return;
            showEditor(null);
            edit.focus();
        };
        list.append(box);
        refreshRule(box);
        return box;
    }

    for (const rule of detections) addRule(rule);
    original = JSON.stringify(Array.from(list.children, readRule));
    changed();
    showEditor(detections.length ? null : addRule({prc_name: ""}));
    add.onclick = () => {
        if (validate()) showEditor(addRule({prc_name: ""}));
    };
    form.oninput = changed;
    for (const button of form.querySelectorAll("[data-cancel]")) button.onclick = () => dialog.close();
    form.onsubmit = event => {
        event.preventDefault();
        if (save.disabled || !validate()) return;
        result = Array.from(list.children, readRule);
        dialog.close();
    };
    dialog.showModal();
    dialog.scrollTop = 0;
    return new Promise(resolve => {
        dialog.onclose = () => {
            list.replaceChildren();
            resolve(result);
        };
    });
}
