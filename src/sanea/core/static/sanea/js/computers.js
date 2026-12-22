(() => {
    "use strict";

    const refreshIds = new Set(["computer-live-refresh", "command-live-refresh"]);
    const isBackground = (source) => refreshIds.has(source?.id);
    const shouldPauseRefresh = (source) => source?.id === "computer-live-refresh"
        && Boolean(document.getElementById("computer-editor")?.querySelector("[data-dialog-panel]"));

    const preserveOpenCommands = (current, refreshed) => {
        if (current.id === "command-history-results") {
            current.querySelectorAll("details[open]").forEach((command) => {
                const replacement = refreshed.querySelector(`#${command.id}`);
                if (replacement) {
                    replacement.open = true;
                }
            });
        }
    };

    document.body.addEventListener("htmx:beforeRequest", (event) => {
        if (shouldPauseRefresh(event.detail.elt)) {
            event.preventDefault();
        }
    });

    document.body.addEventListener("htmx:beforeSwap", (event) => {
        const detail = event.detail;
        const source = detail.requestConfig?.elt;
        if (shouldPauseRefresh(source)) {
            detail.shouldSwap = false;
            return;
        }
        if (!detail.shouldSwap) {
            return;
        }

        if (isBackground(source) && detail.serverResponse) {
            const refreshed = new DOMParser().parseFromString(detail.serverResponse, "text/html")
                .getElementById(detail.target.id);
            if (refreshed) {
                preserveOpenCommands(detail.target, refreshed);
                // Compare parsed markup, ignoring request classes on the outer target.
                if (detail.target.innerHTML === refreshed.innerHTML) {
                    detail.shouldSwap = false;
                    return;
                }
                detail.serverResponse = refreshed.outerHTML;
            }
        }
    });

    document.addEventListener("visibilitychange", () => {
        if (document.hidden || !window.htmx) {
            return;
        }
        refreshIds.forEach((identifier) => {
            const refresh = document.getElementById(identifier);
            if (refresh) {
                window.htmx.trigger(refresh, "computer-refresh");
            }
        });
    });
})();

document.addEventListener("change", event => {
    const form = event.target.form;
    if (form?.id !== "issue-filter") return;
    const day = form.elements["issues-day"];
    if (form.elements["issues-period"].value !== "day") {
        day.value = "";
    } else if (!day.value) {
        day.focus();
        return;
    }
    form.requestSubmit();
});

function initializeLog() {
    const editor = document.getElementById("computer-editor");
    if (!editor) return;
    const search = editor.querySelector("[data-log-search]");
    if (!search) return;
    const output = editor.querySelector("[data-log-output]");
    const copy = editor.querySelector("[data-copy-lines]");
    const notice = editor.querySelector("[role=status]");
    const lines = output.textContent.split("\n");
    search.oninput = () => {
        const query = search.value.toLowerCase().trim();
        const matches = lines.filter(line => line.toLowerCase().includes(query));
        output.textContent = matches.join("\n");
        notice.textContent = matches.length ? "" : notice.dataset.empty;
        copy.disabled = !matches.length;
    };
    copy.onclick = async () => {
        try {
            await navigator.clipboard.writeText(output.textContent);
            notice.textContent = copy.dataset.success;
        } catch {
            notice.textContent = copy.dataset.error;
        }
    };
}
document.addEventListener("DOMContentLoaded", initializeLog);
document.addEventListener("htmx:afterSwap", event => {
    if (event.detail.target?.id === "computer-editor") initializeLog();
});
