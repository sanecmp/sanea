(() => {
    const selector = "select";

    const initializeControl = (control) => {
        if (!window.TomSelect || control.tomselect || control.dataset.selectSearch === "never"
            || (control.dataset.selectSearch !== "always" && control.options.length < 10)) {
            return;
        }
        const searchLabel = document.body.dataset.selectSearch;
        const labels = Array.from(control.labels, (label) => ({ label, target: label.htmlFor }));
        const settings = {
            plugins: ["dropdown_input"],
            // Keep the search inside the dialog's focus trap.
            dropdownParent: control.closest("[data-editor-dialog]") ? null : "body",
            allowEmptyOption: true,
            create: false,
            maxOptions: null,
            onInitialize() {
                this.wrapper?.classList?.remove("select", "input");
                this.control_input.placeholder = searchLabel;
                this.control_input.setAttribute("aria-label", searchLabel);
                this.on("destroy", () => labels.forEach(({ label, target }) => { label.htmlFor = target; }));
            },
            render: {
                no_results() {
                    const message = document.createElement("div");
                    message.className = "no-results";
                    message.textContent = document.body.dataset.selectEmpty;
                    return message;
                },
            },
        };
        new window.TomSelect(control, settings);
    };

    const initialize = (root) => {
        if (root.matches?.("select")) {
            initializeControl(root);
        }
        root.querySelectorAll(selector).forEach(initializeControl);
    };

    document.addEventListener("DOMContentLoaded", () => initialize(document));
    document.addEventListener("htmx:load", (event) => initialize(event.detail.elt));
    document.addEventListener("htmx:beforeCleanupElement", (event) => event.detail.elt.tomselect?.destroy());
    document.addEventListener("htmx:beforeHistorySave", (event) => {
        const controls = Array.from(event.detail.historyElt.querySelectorAll(selector)).filter((control) => control.tomselect);
        controls.forEach((control) => {
            const options = Array.from(control.childNodes);
            const selected = Array.from(control.selectedOptions, (option) => option.value);
            control.tomselect.destroy();
            control.replaceChildren(...options);
            Array.from(control.options).forEach((option) => { option.selected = selected.includes(option.value); });
        });
        // HTMX snapshots synchronously. Rebuild surviving controls, not the unsettled response DOM.
        queueMicrotask(() => controls.filter((control) => control.isConnected).forEach(initializeControl));
    });
})();
