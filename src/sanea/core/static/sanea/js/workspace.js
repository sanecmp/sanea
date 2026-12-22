"use strict";

(() => {
    const assignment = () => document.querySelector("[data-assignment]");
    const exclusions = document.querySelector("[data-exclusions]");
    const names = document.getElementById("excluded-names");
    const readNames = () => JSON.parse(names.textContent);
    const list = exclusions?.querySelector(".exclusion-list");
    const registration = document.getElementById("registration");
    if (registration?.open) {
        registration.open = false;
        registration.showModal();
    }

    function addProcess(name) {
        const row = exclusions.querySelector("template").content.firstElementChild.cloneNode(true);
        const input = row.querySelector("input");
        input.value = name;
        row.querySelector("button").onclick = () => {
            row.remove();
            updateWarning();
        };
        list.append(row);
        return input;
    }

    function updateWarning() {
        const selected = new FormData(exclusions).getAll("process").map(value => value.trim());
        const processes = [...document.querySelectorAll("[data-limited-process]")].map(node => node.dataset.limitedProcess);
        const conflicts = [...new Set(processes.filter(process => process && selected.includes(process)))];
        const warning = exclusions.querySelector("[data-conflicts]");
        warning.hidden = !conflicts.length;
        warning.querySelector("span").textContent = conflicts.join(", ");
    }

    exclusions?.addEventListener("input", updateWarning);
    document.addEventListener("click", event => {
        const button = event.target.closest("button,a");
        if (!button) return;
        const data = button.dataset;
        if (button.hasAttribute("data-close")) button.closest("dialog").close();
        if (data.open || data.assign) {
            event.preventDefault();
            const dialog = document.getElementById(data.open || "assign-dialog");
            const error = dialog.querySelector("[data-failure]");
            if (error) error.textContent = "";
            if (data.assign) {
                assignment().elements.person.value = data.assign;
                dialog.querySelector("[data-user-name]").textContent = data.name;
            } else if (data.open === "exclusions-dialog") {
                list.replaceChildren();
                readNames().forEach(addProcess);
                updateWarning();
            } else if (data.open === "assign-dialog") {
                const fields = assignment().elements;
                fields.name.disabled = true;
                fields.name.closest("label").hidden = true;
                fields.person.disabled = false;
                fields.person.closest("label").hidden = false;
                fields.person.value = fields.previous.value;
                assignment().querySelector("[data-create-user]").hidden = false;
            }
            dialog.showModal();
        }
        if (button.hasAttribute("data-create-user")) {
            const fields = assignment().elements;
            fields.person.disabled = true;
            fields.person.closest("label").hidden = true;
            fields.name.disabled = false;
            fields.name.closest("label").hidden = false;
            fields.name.value = "";
            fields.name.focus();
            button.hidden = true;
        }
        if (button.hasAttribute("data-add-process")) addProcess("").focus();
    });

    document.addEventListener("submit", async event => {
        const form = event.target;
        if (form !== exclusions && form !== assignment()) return;
        event.preventDefault();
        const data = new FormData(form);
        const save = form.querySelector("[type=submit]");
        if (save.disabled) return;
        if (form === exclusions) {
            data.set("previous", names.textContent);
            data.set("names", JSON.stringify(data.getAll("process")));
            data.delete("process");
        }
        const error = form.querySelector("[data-failure]");
        save.disabled = true;
        try {
            const response = await fetch(form.action, {method: "POST", body: data, mode: "same-origin"});
            const result = await response.json();
            if (!response.ok) {
                error.textContent = result.error || error.dataset.failure;
                return;
            }
            if (form === exclusions) {
                names.textContent = JSON.stringify(result.names);
                document.querySelectorAll("[data-exclusion-count]").forEach(node => { node.textContent = result.names.length; });
                document.dispatchEvent(new CustomEvent("exclusions-saved"));
            } else {
                location.reload();
            }
            form.closest("dialog").close();
        } catch {
            error.textContent = error.dataset.failure;
        } finally {
            save.disabled = false;
        }
    });
})();
