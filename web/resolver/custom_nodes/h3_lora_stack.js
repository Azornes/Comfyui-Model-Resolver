const H3_LORA_STACK_NODE_TYPES = Object.freeze([
    'H3VideoLoraStackForImage',
]);

function parseH3LoraRows(value) {
    if (Array.isArray(value)) return value;
    if (typeof value !== 'string' || !value.trim()) return [];
    try {
        const parsed = JSON.parse(value);
        return Array.isArray(parsed) ? parsed : [];
    } catch {
        return [];
    }
}

function isH3RowEnabled(row) {
    const enabled = row?.enabled;
    if (enabled === false || enabled === 0) return false;
    if (typeof enabled === 'string') {
        const normalized = enabled.trim().toLowerCase();
        if (['false', '0', 'off', 'disable', 'disabled'].includes(normalized)) {
            return false;
        }
    }
    return true;
}

function getH3LoraStackEntries(node) {
    const widgets = Array.isArray(node?.widgets) ? node.widgets : [];
    const lorasWidget = widgets.find(widget => widget?.name === 'loras');
    const rows = parseH3LoraRows(lorasWidget?.value);
    return rows
        .filter((row) => {
            if (!row || typeof row !== 'object') return false;
            const name = String(row.name || '').trim();
            return Boolean(name) && name.toLowerCase() !== 'none';
        })
        .map((row) => {
            const rawStrength = row.strength ?? 1;
            const numericStrength = Number(rawStrength);
            const isZeroStrength = Number.isFinite(numericStrength) && numericStrength === 0;
            return {
                identity: String(row.name || '').trim(),
                active: isH3RowEnabled(row) && !isZeroStrength,
                strength: rawStrength,
            };
        });
}

function observeH3LoraStack(node, notify) {
    const queueInspection = (() => {
        let inspectionQueued = false;
        return () => {
            if (inspectionQueued) return;
            inspectionQueued = true;
            queueMicrotask(() => {
                inspectionQueued = false;
                notify();
            });
        };
    })();

    if (
        typeof node.setDirtyCanvas !== 'function'
        || node.setDirtyCanvas.__modelResolverCustomNodeAdapter
    ) {
        return;
    }

    const originalSetDirtyCanvas = node.setDirtyCanvas;
    const wrappedSetDirtyCanvas = function() {
        const result = originalSetDirtyCanvas.apply(this, arguments);
        queueInspection();
        return result;
    };
    wrappedSetDirtyCanvas.__modelResolverCustomNodeAdapter = true;
    node.setDirtyCanvas = wrappedSetDirtyCanvas;
}

export const h3LoraStackAdapter = Object.freeze({
    id: 'h3-lora-stack',
    nodeTypes: H3_LORA_STACK_NODE_TYPES,
    category: 'loras',
    supportsAppend: true,
    isModelWidget: widgetName => widgetName === 'loras',
    getModelEntries: getH3LoraStackEntries,
    observe: observeH3LoraStack,
});
