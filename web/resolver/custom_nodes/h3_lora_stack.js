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

function getH3LoraStackEntries(node) {
    const widgets = Array.isArray(node?.widgets) ? node.widgets : [];
    const lorasWidget = widgets.find(widget => widget?.name === 'loras');
    const rows = parseH3LoraRows(lorasWidget?.value);
    return rows
        .filter(row => row && typeof row === 'object' && String(row.name || '').trim())
        .map((row) => {
            const rawStrength = row.strength ?? 1;
            const numericStrength = Number(rawStrength);
            const isZeroStrength = Number.isFinite(numericStrength) && numericStrength === 0;
            return {
                identity: String(row.name || '').trim(),
                active: row.enabled !== false && !isZeroStrength,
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
    isModelWidget: widgetName => widgetName === 'loras',
    getModelEntries: getH3LoraStackEntries,
    observe: observeH3LoraStack,
});
