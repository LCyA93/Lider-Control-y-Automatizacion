/*
 * ISO controlled document viewer.
 *
 * Wraps the PDF.js viewer shipped with Odoo and turns it into a read-only viewer:
 * download, print, open-file and annotation tools are hidden, the matching keyboard
 * shortcuts are blocked, printing produces a blank page and every page carries a
 * watermark with the reader's name and the date.
 *
 * This is a deterrent, not DRM: a determined user can still capture what the browser
 * displays. What the server enforces is that users without the file right cannot fetch
 * superseded revisions or open the file outside this viewer.
 */
(function () {
    "use strict";

    const frame = document.getElementById("iso_pdf_frame");
    if (!frame) {
        return;
    }

    const HIDDEN_CONTROLS = [
        "#downloadButton",
        "#secondaryDownload",
        "#printButton",
        "#secondaryPrint",
        "#openFile",
        "#secondaryOpenFile",
        "#viewBookmark",
        "#secondaryViewBookmark",
        "#viewBookmarkSeparator",
        "#editorModeButtons",
        "#editorModeSeparator",
        "#printContainer",
    ];
    const BLOCKED_KEYS = new Set(["s", "p", "o"]);

    function blockShortcuts(event) {
        if ((event.ctrlKey || event.metaKey) && BLOCKED_KEYS.has((event.key || "").toLowerCase())) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }

    function blockEvent(event) {
        event.preventDefault();
    }

    function addWatermark(doc, text) {
        const layer = doc.createElement("div");
        layer.className = "iso-watermark";
        for (let i = 0; i < 40; i++) {
            const mark = doc.createElement("span");
            mark.textContent = text;
            layer.appendChild(mark);
        }
        doc.body.appendChild(layer);
    }

    function lockViewer() {
        const doc = frame.contentDocument;
        const win = frame.contentWindow;
        if (!doc || !doc.head || doc.documentElement.dataset.isoLocked) {
            return;
        }
        doc.documentElement.dataset.isoLocked = "1";

        const style = doc.createElement("style");
        style.textContent = `
            ${HIDDEN_CONTROLS.join(", ")} { display: none !important; }
            @media print { body { display: none !important; } }
            .iso-watermark {
                position: fixed; inset: 0; z-index: 100000; pointer-events: none;
                display: flex; flex-wrap: wrap; align-content: space-around;
                justify-content: space-around; overflow: hidden; user-select: none;
            }
            .iso-watermark span {
                display: inline-block; margin: 40px 30px; transform: rotate(-30deg);
                font: 600 15px sans-serif; color: rgba(200, 30, 30, 0.13); white-space: nowrap;
            }
        `;
        doc.head.appendChild(style);

        win.addEventListener("keydown", blockShortcuts, true);
        doc.addEventListener("contextmenu", blockEvent, true);
        doc.addEventListener("dragstart", blockEvent, true);
        // PDF.js prints through window.print(): make it a no-op
        win.print = function () {};
        addWatermark(doc, frame.dataset.watermark || "CONTROLLED COPY");
    }

    window.addEventListener("keydown", blockShortcuts, true);
    document.addEventListener("contextmenu", blockEvent, true);
    frame.addEventListener("load", lockViewer);
    lockViewer();
})();
