(function () {
    "use strict";

    const RED = "#c62828";
    const configElement = document.getElementById("grade-lab-config");
    const documentElement = document.getElementById("lab-document");
    const statusElement = document.getElementById("lab-save-status");
    const messageElement = document.getElementById("lab-message");
    const pageSelect = document.getElementById("lab-page-select");
    const saveButton = document.getElementById("lab-save");
    const finalizeButton = document.getElementById("lab-finalize");
    const annotatedPdfLink = document.getElementById("annotated-pdf-link");
    const config = JSON.parse(configElement.textContent);

    pdfjsLib.GlobalWorkerOptions.workerSrc = config.workerUrl;

    const pageStates = new Map();
    let activePageNumber = 1;
    let activeTool = "select";
    let revision = Number(config.revision || 0);
    let dirty = false;
    let saveTimer = null;
    let zoom = 1;
    let ready = false;
    let saving = false;
    let changeCounter = 0;

    function updateZoom() {
        const availableWidth = Math.max(280, documentElement.clientWidth - 42);
        const baseWidth = Math.min(700, availableWidth);
        documentElement.style.setProperty("--lab-page-width", Math.round(baseWidth * zoom) + "px");
    }

    function showMessage(message) {
        messageElement.textContent = message;
        messageElement.hidden = !message;
    }

    function setStatus(message, state) {
        statusElement.textContent = message;
        statusElement.dataset.state = state || "";
    }

    function serializeCanvas(canvas) {
        return canvas.toJSON(["annotationKind"]);
    }

    function scheduleHistory(state) {
        if (state.suppressHistory) {
            return;
        }
        window.clearTimeout(state.historyTimer);
        state.historyTimer = window.setTimeout(function () {
            const snapshot = JSON.stringify(serializeCanvas(state.canvas));
            if (state.history[state.historyIndex] === snapshot) {
                return;
            }
            state.history = state.history.slice(0, state.historyIndex + 1);
            state.history.push(snapshot);
            if (state.history.length > 60) {
                state.history.shift();
            }
            state.historyIndex = state.history.length - 1;
            markDirty();
        }, 40);
    }

    function markDirty() {
        changeCounter += 1;
        dirty = true;
        config.isFinal = false;
        setStatus("Unsaved changes", "dirty");
        window.clearTimeout(saveTimer);
        saveTimer = window.setTimeout(function () {
            saveDraft(false);
        }, 1400);
    }

    function setObjectMode(canvas, selectable) {
        canvas.selection = selectable;
        canvas.forEachObject(function (object) {
            object.selectable = selectable;
            object.evented = true;
        });
        canvas.discardActiveObject();
        canvas.requestRenderAll();
    }

    function applyTool() {
        document.querySelectorAll("[data-tool]").forEach(function (button) {
            button.classList.toggle("is-active", button.dataset.tool === activeTool);
        });
        pageStates.forEach(function (state) {
            state.canvas.isDrawingMode = activeTool === "pen";
            state.canvas.freeDrawingBrush.color = RED;
            state.canvas.freeDrawingBrush.width = 4;
            setObjectMode(state.canvas, activeTool === "select");
            state.stage.dataset.tool = activeTool;
        });
    }

    function setActivePage(pageNumber) {
        activePageNumber = pageNumber;
        pageSelect.value = String(pageNumber);
        document.querySelectorAll(".grade-lab-page").forEach(function (page) {
            page.classList.toggle("is-active", Number(page.dataset.page) === pageNumber);
        });
    }

    function addRemark(state, pointer) {
        const remark = window.prompt("Enter the remark to place on the response:");
        if (!remark || !remark.trim()) {
            return;
        }
        const text = new fabric.IText(remark.trim().slice(0, 500), {
            left: pointer.x,
            top: pointer.y,
            fill: RED,
            fontSize: 28,
            fontFamily: "Arial",
            annotationKind: "remark",
        });
        state.canvas.add(text);
        state.canvas.setActiveObject(text);
        state.canvas.requestRenderAll();
    }

    function attachDrawingEvents(state) {
        let start = null;
        let draftShape = null;

        state.canvas.on("mouse:down", function (event) {
            setActivePage(state.pageNumber);
            const pointer = state.canvas.getPointer(event.e);

            if (activeTool === "eraser") {
                if (event.target) {
                    state.canvas.remove(event.target);
                }
                return;
            }
            if (activeTool === "remark") {
                addRemark(state, pointer);
                return;
            }
            if (!["circle", "line", "cross"].includes(activeTool)) {
                return;
            }

            start = pointer;
            if (activeTool === "circle") {
                draftShape = new fabric.Ellipse({
                    left: pointer.x,
                    top: pointer.y,
                    rx: 1,
                    ry: 1,
                    fill: "transparent",
                    stroke: RED,
                    strokeWidth: 4,
                    selectable: false,
                    annotationKind: "circle",
                });
                state.canvas.add(draftShape);
            } else if (activeTool === "line") {
                draftShape = new fabric.Line([pointer.x, pointer.y, pointer.x, pointer.y], {
                    stroke: RED,
                    strokeWidth: 4,
                    selectable: false,
                    annotationKind: "line",
                });
                state.canvas.add(draftShape);
            }
        });

        state.canvas.on("mouse:move", function (event) {
            if (!start || !draftShape) {
                return;
            }
            const pointer = state.canvas.getPointer(event.e);
            if (activeTool === "circle") {
                draftShape.set({
                    left: Math.min(start.x, pointer.x),
                    top: Math.min(start.y, pointer.y),
                    rx: Math.abs(pointer.x - start.x) / 2,
                    ry: Math.abs(pointer.y - start.y) / 2,
                });
            } else if (activeTool === "line") {
                draftShape.set({x2: pointer.x, y2: pointer.y});
            }
            draftShape.setCoords();
            state.canvas.requestRenderAll();
        });

        state.canvas.on("mouse:up", function (event) {
            if (!start) {
                return;
            }
            const pointer = state.canvas.getPointer(event.e);
            if (activeTool === "cross") {
                const left = Math.min(start.x, pointer.x);
                const top = Math.min(start.y, pointer.y);
                const width = Math.max(Math.abs(pointer.x - start.x), 24);
                const height = Math.max(Math.abs(pointer.y - start.y), 24);
                const cross = new fabric.Group([
                    new fabric.Line([0, 0, width, height], {stroke: RED, strokeWidth: 4}),
                    new fabric.Line([width, 0, 0, height], {stroke: RED, strokeWidth: 4}),
                ], {
                    left: left,
                    top: top,
                    selectable: false,
                    annotationKind: "cross",
                });
                state.canvas.add(cross);
            }
            start = null;
            draftShape = null;
            scheduleHistory(state);
        });

        ["object:added", "object:modified", "object:removed", "path:created", "text:changed"].forEach(function (eventName) {
            state.canvas.on(eventName, function () {
                scheduleHistory(state);
            });
        });
    }

    function loadCanvasState(state, snapshot) {
        state.suppressHistory = true;
        return new Promise(function (resolve) {
            state.canvas.loadFromJSON(snapshot, function () {
                state.canvas.renderAll();
                state.suppressHistory = false;
                applyTool();
                resolve();
            });
        });
    }

    async function renderPdf() {
        const pdf = await pdfjsLib.getDocument(config.sourceUrl).promise;
        for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
            const page = await pdf.getPage(pageNumber);
            const viewport = page.getViewport({scale: 1.5});
            const pageContainer = document.createElement("section");
            pageContainer.className = "grade-lab-page";
            pageContainer.dataset.page = String(pageNumber);
            pageContainer.style.setProperty("--page-ratio", viewport.width + " / " + viewport.height);
            pageContainer.innerHTML = "<div class=\"lab-page-label\">Page " + pageNumber + "</div>";

            const stage = document.createElement("div");
            stage.className = "lab-page-stage";
            const pdfCanvas = document.createElement("canvas");
            pdfCanvas.className = "lab-pdf-canvas";
            pdfCanvas.width = Math.floor(viewport.width);
            pdfCanvas.height = Math.floor(viewport.height);
            const annotationCanvas = document.createElement("canvas");
            annotationCanvas.width = Math.floor(viewport.width);
            annotationCanvas.height = Math.floor(viewport.height);
            stage.appendChild(pdfCanvas);
            stage.appendChild(annotationCanvas);
            pageContainer.appendChild(stage);
            documentElement.appendChild(pageContainer);

            await page.render({canvasContext: pdfCanvas.getContext("2d"), viewport: viewport}).promise;

            const canvas = new fabric.Canvas(annotationCanvas, {
                width: viewport.width,
                height: viewport.height,
                preserveObjectStacking: true,
                enableRetinaScaling: false,
            });
            canvas.freeDrawingBrush = new fabric.PencilBrush(canvas);
            const state = {
                pageNumber: pageNumber,
                canvas: canvas,
                stage: stage,
                width: viewport.width,
                height: viewport.height,
                history: [],
                historyIndex: -1,
                historyTimer: null,
                suppressHistory: true,
            };
            pageStates.set(pageNumber, state);
            attachDrawingEvents(state);
            stage.addEventListener("pointerdown", function () {
                setActivePage(pageNumber);
            });

            const savedPage = config.annotations && config.annotations.pages && config.annotations.pages[String(pageNumber)];
            await loadCanvasState(state, savedPage ? savedPage.fabric : {version: "5.3.0", objects: []});
            const initialSnapshot = JSON.stringify(serializeCanvas(canvas));
            state.history = [initialSnapshot];
            state.historyIndex = 0;

            const option = document.createElement("option");
            option.value = String(pageNumber);
            option.textContent = String(pageNumber);
            pageSelect.appendChild(option);
        }

        ready = true;
        documentElement.setAttribute("aria-busy", "false");
        pageSelect.disabled = false;
        saveButton.disabled = false;
        finalizeButton.disabled = false;
        setActivePage(1);
        applyTool();
        updateZoom();
        setStatus(config.isFinal ? "Finalized" : "Draft ready", config.isFinal ? "final" : "saved");
    }

    function annotationDocument() {
        const pages = {};
        pageStates.forEach(function (state, pageNumber) {
            const fabricData = serializeCanvas(state.canvas);
            if (fabricData.objects.length) {
                pages[String(pageNumber)] = {
                    width: state.width,
                    height: state.height,
                    fabric: fabricData,
                };
            }
        });
        return {version: 1, pages: pages};
    }

    async function postJson(url, payload) {
        const response = await fetch(url, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload),
        });
        const result = await response.json().catch(function () {
            return {ok: false, message: "The server returned an invalid response."};
        });
        if (!response.ok || !result.ok) {
            const error = new Error(result.message || "Grade Lab could not save the response.");
            error.revision = result.revision;
            throw error;
        }
        return result;
    }

    async function saveDraft(showConfirmation) {
        if (!ready || saving || (!dirty && !showConfirmation)) {
            return;
        }
        saving = true;
        const savedChangeCounter = changeCounter;
        saveButton.disabled = true;
        setStatus("Saving...", "saving");
        try {
            const result = await postJson(config.saveUrl, {
                action_token: config.actionToken,
                revision: revision,
                annotations: annotationDocument(),
            });
            revision = result.revision;
            dirty = changeCounter !== savedChangeCounter;
            config.isFinal = result.is_final;
            setStatus(dirty ? "Unsaved changes" : (showConfirmation ? "Draft saved" : "Autosaved"), dirty ? "dirty" : "saved");
            showMessage("");
            if (dirty) {
                window.clearTimeout(saveTimer);
                saveTimer = window.setTimeout(function () { saveDraft(false); }, 500);
            }
        } catch (error) {
            setStatus("Save failed", "error");
            showMessage(error.message);
        } finally {
            saving = false;
            saveButton.disabled = false;
        }
    }

    async function finalizePdf() {
        if (!ready || saving) {
            return;
        }
        saving = true;
        documentElement.classList.add("is-busy");
        saveButton.disabled = true;
        finalizeButton.disabled = true;
        setStatus("Building checked PDF...", "saving");
        showMessage("");
        try {
            const annotations = annotationDocument();
            const pageImages = {};
            pageStates.forEach(function (state, pageNumber) {
                state.canvas.discardActiveObject();
                state.canvas.renderAll();
                if (state.canvas.getObjects().length) {
                    pageImages[String(pageNumber)] = state.canvas.toDataURL({format: "png", multiplier: 1});
                }
            });
            const result = await postJson(config.finalizeUrl, {
                action_token: config.actionToken,
                revision: revision,
                annotations: annotations,
                page_images: pageImages,
            });
            revision = result.revision;
            dirty = false;
            config.isFinal = true;
            annotatedPdfLink.href = result.pdf_url;
            annotatedPdfLink.hidden = false;
            setStatus("Finalized", "final");
        } catch (error) {
            setStatus("Finalization failed", "error");
            showMessage(error.message);
        } finally {
            saving = false;
            documentElement.classList.remove("is-busy");
            saveButton.disabled = false;
            finalizeButton.disabled = false;
        }
    }

    async function moveHistory(direction) {
        const state = pageStates.get(activePageNumber);
        if (!state) {
            return;
        }
        const nextIndex = state.historyIndex + direction;
        if (nextIndex < 0 || nextIndex >= state.history.length) {
            return;
        }
        state.historyIndex = nextIndex;
        await loadCanvasState(state, JSON.parse(state.history[nextIndex]));
        markDirty();
    }

    document.querySelectorAll("[data-tool]").forEach(function (button) {
        button.addEventListener("click", function () {
            activeTool = button.dataset.tool;
            applyTool();
        });
    });
    document.getElementById("lab-undo").addEventListener("click", function () { moveHistory(-1); });
    document.getElementById("lab-redo").addEventListener("click", function () { moveHistory(1); });
    document.getElementById("lab-delete").addEventListener("click", function () {
        const state = pageStates.get(activePageNumber);
        const selected = state && state.canvas.getActiveObjects();
        if (!selected || !selected.length) {
            return;
        }
        selected.forEach(function (object) { state.canvas.remove(object); });
        state.canvas.discardActiveObject();
        state.canvas.requestRenderAll();
    });
    document.getElementById("lab-clear").addEventListener("click", function () {
        const state = pageStates.get(activePageNumber);
        if (!state || !state.canvas.getObjects().length || !window.confirm("Clear every annotation from this page?")) {
            return;
        }
        state.canvas.clear();
        state.canvas.backgroundColor = "transparent";
        state.canvas.requestRenderAll();
    });
    pageSelect.addEventListener("change", function () {
        const pageNumber = Number(pageSelect.value);
        setActivePage(pageNumber);
        const page = document.querySelector('.grade-lab-page[data-page="' + pageNumber + '"]');
        if (page) {
            page.scrollIntoView({behavior: "smooth", block: "start"});
        }
    });
    document.getElementById("lab-zoom-in").addEventListener("click", function () {
        zoom = Math.min(1.4, zoom + 0.2);
        updateZoom();
    });
    document.getElementById("lab-zoom-out").addEventListener("click", function () {
        zoom = Math.max(0.6, zoom - 0.2);
        updateZoom();
    });
    window.addEventListener("resize", updateZoom);
    saveButton.addEventListener("click", function () { saveDraft(true); });
    finalizeButton.addEventListener("click", finalizePdf);
    window.addEventListener("beforeunload", function (event) {
        if (dirty) {
            event.preventDefault();
            event.returnValue = "";
        }
    });

    renderPdf().catch(function (error) {
        setStatus("Could not load response", "error");
        showMessage(error.message || "The response PDF could not be loaded.");
        documentElement.setAttribute("aria-busy", "false");
    });
}());
