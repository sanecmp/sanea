"use strict";

(() => {
    document.querySelectorAll("[data-editor-dialog]").forEach((dialog) => {
        const editor = dialog.querySelector("[data-dialog-editor]");
        if (!editor) {
            return;
        }

        let returnFocusId = dialog.dataset.dialogFallback;
        let requestSource = null;

        const focusEditor = () => {
            const field = editor.querySelector("[aria-invalid='true']")
                || editor.querySelector("input:not([type='hidden']):not([disabled]), select:not([disabled]), textarea:not([disabled])")
                || editor.querySelector("[data-dialog-focus]");
            const focusTarget = field?.tomselect || field;
            focusTarget?.focus();
        };

        const synchronizeDialog = () => {
            if (!editor.querySelector("[data-dialog-panel]")) {
                dialog.close();
            } else if (!dialog.open) {
                dialog.showModal();
            }
        };

        dialog.addEventListener("close", () => {
            if (requestSource) {
                window.htmx?.trigger(requestSource, "htmx:abort");
                requestSource = null;
            }
            editor.querySelectorAll("select").forEach((field) => field.tomselect?.destroy());
            editor.replaceChildren();
            const opener = document.getElementById(returnFocusId)
                || document.getElementById(dialog.dataset.dialogFallback);
            opener?.focus();
        });
        dialog.addEventListener("click", (event) => {
            if (event.target === dialog || event.target.closest("[data-dialog-close]")) {
                event.preventDefault();
                dialog.close();
            }
        });

        document.addEventListener("htmx:beforeRequest", (event) => {
            if (event.detail.target !== editor) {
                return;
            }
            requestSource = event.detail.elt;
            if (!dialog.contains(requestSource)) {
                returnFocusId = requestSource.id || dialog.dataset.dialogFallback;
            }
        });
        document.addEventListener("htmx:afterRequest", (event) => {
            if (event.detail.elt === requestSource) {
                requestSource = null;
            }
        });
        document.addEventListener("htmx:afterSwap", (event) => {
            if (event.detail.target === editor) {
                synchronizeDialog();
            }
        });
        document.addEventListener("htmx:afterSettle", (event) => {
            if (event.detail.target === editor && editor.querySelector("[data-dialog-panel]")) {
                focusEditor();
            }
        });
        document.addEventListener("DOMContentLoaded", () => {
            // An ordinary editor URL starts open even without JavaScript.
            if (dialog.open) {
                dialog.open = false;
                dialog.showModal();
                focusEditor();
            }
        });
    });
})();
