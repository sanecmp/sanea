"use strict";

(() => {
    const dateSelector = "input[data-period-date]";
    const destroyDate = (field) => {
        field._flatpickr?.destroy();
        delete field._flatpickr;
    };
    const selectDay = (field) => {
        const period = field.form.elements.namedItem(field.dataset.periodField);
        if (field.value) {
            period.value = "day";
        } else if (period.value === "day") {
            period.value = field.dataset.periodDefault;
        }
    };
    const initializeDate = (field) => {
        selectDay(field);
        if (!window.flatpickr || field._flatpickr) {
            return;
        }
        const language = document.documentElement.lang.split("-")[0];
        window.flatpickr(field, {
            dateFormat: "Y-m-d",
            disableMobile: true,
            // Keep the calendar's month controls out of generic searchable selects.
            monthSelectorType: "static",
            ariaDateFormat: "j F Y",
            locale: window.flatpickr.l10ns[language] || "default",
        });
    };
    const initialize = (root) => {
        if (root.matches?.(dateSelector)) {
            initializeDate(root);
        }
        root.querySelectorAll(dateSelector).forEach(initializeDate);
    };

    document.addEventListener("DOMContentLoaded", () => initialize(document));
    document.addEventListener("htmx:load", (event) => initialize(event.detail.elt));
    document.addEventListener("change", (event) => {
        if (event.target.matches?.(dateSelector)) {
            selectDay(event.target);
        }
    }, true);
    document.addEventListener("htmx:beforeCleanupElement", (event) => destroyDate(event.detail.elt));
    document.addEventListener("htmx:beforeHistorySave", (event) => {
        const fields = Array.from(event.detail.historyElt.querySelectorAll(dateSelector));
        fields.forEach((field) => {
            destroyDate(field);
            field.setAttribute("value", field.value);
            const period = field.form.elements.namedItem(field.dataset.periodField);
            period.setAttribute("value", period.value);
        });
        queueMicrotask(() => fields.filter((field) => field.isConnected).forEach(initializeDate));
    });
    document.addEventListener("htmx:historyRestore", () => {
        const query = new URLSearchParams(window.location.search);
        document.querySelectorAll(dateSelector).forEach((field) => {
            // The outgoing form may already contain the next request's selection.
            // The restored URL, not that cached input value, identifies this report.
            destroyDate(field);
            const period = field.form.elements.namedItem(field.dataset.periodField);
            field.value = query.get(field.name) || "";
            period.value = query.get(period.name) || field.dataset.periodDefault;
            initializeDate(field);
        });
    });
})();
