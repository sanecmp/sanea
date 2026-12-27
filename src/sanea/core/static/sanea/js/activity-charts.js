"use strict";

(() => {
    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function renderChart() {
        const chart = document.getElementById("activity-chart");
        if (!chart || chart.firstElementChild) return;
        const {labels, ticks, datasets, tooltipTitles, units} = JSON.parse(document.getElementById("activity-chart-data").textContent);
        const totals = labels.map((_, index) => datasets.reduce((total, series) => total + series.data[index], 0));
        const peak = Math.max(1, ...totals);
        const format = seconds => {
            const hours = Math.floor(seconds / 3600);
            const minutes = Math.floor(seconds / 60) % 60;
            return [hours && hours + " " + units.hour, minutes && minutes + " " + units.minute,
                seconds % 60 && seconds % 60 + " " + units.second].filter(Boolean).join(" ") || "0 " + units.minute;
        };

        totals.forEach((total, index) => {
            const column = element("div", undefined, "column");
            column.tabIndex = 0;
            column.setAttribute("role", "img");
            const bar = element("div", undefined, "chart-bar");
            bar.style.height = 100 * total / peak + "%";
            const tip = element("div", undefined, "chart-tip");
            tip.setAttribute("aria-hidden", "true");
            tip.style.setProperty("--center", (index + 0.5) * 100 / totals.length + "%");
            tip.append(element("strong", tooltipTitles[index]));
            const description = [tooltipTitles[index], format(total)];
            for (const series of datasets) {
                const value = series.data[index];
                const mark = element("i");
                mark.style.background = series.backgroundColor;
                const line = element("span");
                line.append(mark, series.label, element("b", format(value)));
                tip.append(line);
                description.push(series.label + ": " + format(value));
                if (value) {
                    const segment = element("i");
                    segment.style.background = series.backgroundColor;
                    segment.style.flex = String(value);
                    bar.append(segment);
                }
            }
            const sum = element("span", chart.dataset.total);
            sum.append(element("b", format(total)));
            tip.append(sum);
            column.setAttribute("aria-label", description.join(" · "));
            const minutes = total < 60 ? "<1" : String(Math.floor(total / 60));
            column.append(element("b", total ? minutes : ""), bar, element("span", ticks[index]), tip);
            chart.append(column);
        });
    }

    document.addEventListener("DOMContentLoaded", renderChart);
    document.addEventListener("htmx:beforeSwap", event => {
        // Keep the initiating button in the document so Escape can return focus to it.
        if (event.target.id === "activity-usage" &&
            (document.getElementById("quick-limit")?.open || event.target.querySelector("dialog[open]"))) {
            event.preventDefault();
        }
    });
    document.addEventListener("htmx:afterSwap", event => {
        if (event.target.id === "activity-details") {
            event.target.showModal();
            event.target.scrollTop = 0;
        }
    });
    document.addEventListener("htmx:load", renderChart);
    document.addEventListener("htmx:historyRestore", renderChart);
    document.addEventListener("click", event => {
        if (event.target.closest("#activity-details [data-dismiss]")) {
            event.target.closest("dialog").close();
            return;
        }
        const opener = event.target.closest("[data-all-apps]");
        if (opener) {
            const dialog = document.getElementById(opener.getAttribute("aria-controls"));
            const search = dialog.querySelector("input");
            const rows = dialog.querySelectorAll(".usage");
            const list = dialog.querySelector("[data-app-list]");
            const empty = dialog.querySelector("[role=status]");
            search.oninput = () => {
                const query = search.value.trim().toLowerCase();
                for (const row of rows) row.hidden = !row.dataset.search.includes(query);
                empty.hidden = Boolean(list.querySelector(".usage:not([hidden])"));
                list.scrollTop = 0;
            };
            search.value = "";
            search.oninput();
            dialog.showModal();
            return;
        }
        const button = event.target.closest('[aria-controls="more-filters"]');
        if (!button) return;
        const fields = document.getElementById("more-filters");
        fields.hidden = !fields.hidden;
        button.setAttribute("aria-expanded", String(!fields.hidden));
    });
    document.addEventListener("change", event => {
        const form = event.target.form;
        if (form?.id !== "activity-filter") return;
        if (["person", "computer"].includes(event.target.name)) {
            const field = form.elements.account;
            if (field.tomselect) field.tomselect.clear(true);
            else field.value = "";
        }
    }, true);
})();
