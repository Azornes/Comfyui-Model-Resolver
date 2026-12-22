import { getSvgIcon } from '../utils/icon_utils.js';
import { escapeHtml, safeStorage } from './utils/html_utils.js';
import {
    getResolvedModelCategoryLabel,
    getResolvedModelFilename,
} from './node_context_menu.js';

export const NODE_POPOVER_SORT_MODES = ['default', 'name-asc', 'name-desc'];
export const NODE_POPOVER_DEFAULT_BODY_MAX_HEIGHT = 360;
export const NODE_POPOVER_MIN_BODY_HEIGHT = 120;
export const NODE_POPOVER_VIEWPORT_MARGIN = 10;
export const NODE_POPOVER_EXPAND_BAR_HEIGHT = 28;
export const NODE_POPOVER_ESTIMATED_ROW_HEIGHT = 46;
export const NODE_POPOVER_EXPANDED_STORAGE_KEY = 'mr_node_popover_expanded';

const SORT_MODE_META = {
    default: {
        icon: 'arrowUpDown',
        label: 'Sort',
        tooltip: 'Sort by name: node order (click for A–Z)',
        ariaLabel: 'Sort by name: node order. Click to sort A to Z',
    },
    'name-asc': {
        icon: 'arrowUp',
        label: 'A–Z',
        tooltip: 'Sorted by name: A–Z (click for Z–A)',
        ariaLabel: 'Sorted by name A to Z. Click to sort Z to A',
    },
    'name-desc': {
        icon: 'arrowDown',
        label: 'Z–A',
        tooltip: 'Sorted by name: Z–A (click for node order)',
        ariaLabel: 'Sorted by name Z to A. Click to restore node order',
    },
};

function isModelMissingOrPending(model = {}) {
    return model?.exists === false || Boolean(model?.resolution_pending);
}

function getNormalizedCategoryKey(model = {}) {
    return String(model?.category || 'unknown').trim().toLowerCase() || 'unknown';
}

function normalizeCategorySelection(categories = null, legacyCategory = 'all') {
    const selected = new Set();
    if (categories instanceof Set || Array.isArray(categories)) {
        for (const item of categories) {
            const key = String(item || '').trim().toLowerCase();
            if (key && key !== 'all') {
                selected.add(key);
            }
        }
        return selected;
    }
    const single = String(legacyCategory || 'all').trim().toLowerCase();
    if (single && single !== 'all') {
        selected.add(single);
    }
    return selected;
}

function getActiveFilterCount(
    selectedCategories,
    statusFilter = 'all',
    { hasCategories = false, hasMixedStatus = false } = {},
) {
    let count = 0;
    if (hasCategories && selectedCategories?.size > 0) {
        count += selectedCategories.size;
    }
    if (hasMixedStatus && statusFilter && statusFilter !== 'all') {
        count += 1;
    }
    return count;
}

function getSortModeMeta(sortMode = 'default') {
    return SORT_MODE_META[sortMode] || SORT_MODE_META.default;
}

function renderSortButtonInnerHtml(sortMode = 'default') {
    const meta = getSortModeMeta(sortMode);
    return `${getSvgIcon(meta.icon)}<span>${meta.label}</span>`;
}

function renderFilterButtonInnerHtml(activeCount = 0) {
    const badge = activeCount > 0
        ? `<span class="mr-node-popover-filter-badge">${activeCount}</span>`
        : '';
    return `${getSvgIcon('filter')}${badge}`;
}

function getExpandButtonLabel(isExpanded = false, visibleCount = 0) {
    if (isExpanded) return 'Show Less';
    return visibleCount > 0 ? `Show All (${visibleCount})` : 'Show All';
}

/**
 * Computes popover body max-height, total max-height, and vertical top position
 * so expanding fills the visible viewport cleanly without overflowing.
 * @param {Object} params Layout parameters
 * @returns {{ canExpand: boolean, isExpanded: boolean, bodyMaxHeight: number, totalHeight: number, top: number }}
 */
export function computePopoverLayout({
    viewportHeight = 900,
    originalTop = 100,
    overheadHeight = 110,
    contentHeight = 0,
    wantsExpanded = false,
    defaultBodyMaxHeight = NODE_POPOVER_DEFAULT_BODY_MAX_HEIGHT,
    viewportMargin = NODE_POPOVER_VIEWPORT_MARGIN,
    minBodyHeight = NODE_POPOVER_MIN_BODY_HEIGHT,
    expandBarHeight = NODE_POPOVER_EXPAND_BAR_HEIGHT,
    hasExpandBar = false,
} = {}) {
    const safeViewportHeight = Math.max(200, Number(viewportHeight) || 900);
    const safeMargin = Math.max(0, Number(viewportMargin) || 0);
    const safeContentHeight = Math.max(0, Number(contentHeight) || 0);
    const safeOriginalTop = Number.isFinite(Number(originalTop)) ? Number(originalTop) : safeMargin;
    const baseOverhead = Math.max(0, Number(overheadHeight) || 0);

    const maxExpandedTotal = Math.max(0, safeViewportHeight - safeMargin * 2);
    const expandedOverhead = baseOverhead + (hasExpandBar ? 0 : expandBarHeight);
    const maxExpandedBodyHeight = Math.max(minBodyHeight, maxExpandedTotal - expandedOverhead);
    const compactBodyMaxHeight = Math.min(
        defaultBodyMaxHeight,
        Math.max(minBodyHeight, maxExpandedTotal - baseOverhead),
    );

    const needsOverflow = safeContentHeight > compactBodyMaxHeight + 2;
    const canExpand = needsOverflow && maxExpandedBodyHeight > compactBodyMaxHeight + 8;

    if (canExpand && wantsExpanded) {
        const bodyMaxHeight = Math.min(safeContentHeight, maxExpandedBodyHeight);
        const totalHeight = Math.min(maxExpandedTotal, bodyMaxHeight + expandedOverhead);
        let top = safeOriginalTop;
        if (top + totalHeight > safeViewportHeight - safeMargin) {
            top = safeViewportHeight - safeMargin - totalHeight;
        }
        top = Math.max(safeMargin, top);
        return {
            canExpand: true,
            isExpanded: true,
            bodyMaxHeight: Math.ceil(bodyMaxHeight),
            totalHeight: Math.ceil(totalHeight),
            top: Math.round(top),
        };
    }

    const activeOverhead = canExpand ? expandedOverhead : baseOverhead;
    const bodyCap = canExpand
        ? Math.min(defaultBodyMaxHeight, Math.max(minBodyHeight, maxExpandedTotal - activeOverhead))
        : compactBodyMaxHeight;
    const visibleBodyHeight = Math.min(safeContentHeight, bodyCap);
    const totalHeight = Math.min(maxExpandedTotal, visibleBodyHeight + activeOverhead);
    let top = safeOriginalTop;
    if (top + totalHeight > safeViewportHeight - safeMargin) {
        top = safeViewportHeight - safeMargin - totalHeight;
    }
    top = Math.max(safeMargin, top);

    return {
        canExpand,
        isExpanded: false,
        bodyMaxHeight: Math.ceil(bodyCap),
        totalHeight: Math.ceil(totalHeight),
        top: Math.round(top),
    };
}

/**
 * Cycles the popover sort mode: default -> name-asc -> name-desc -> default.
 * @param {string} currentMode Current sort mode identifier
 * @returns {string} Next sort mode identifier
 */
export function getNextSortMode(currentMode = 'default') {
    const idx = NODE_POPOVER_SORT_MODES.indexOf(currentMode);
    if (idx === -1) return 'name-asc';
    return NODE_POPOVER_SORT_MODES[(idx + 1) % NODE_POPOVER_SORT_MODES.length];
}

/**
 * Formats the compact count badge text and descriptive tooltip.
 * @param {number} visibleCount Number of currently visible models
 * @param {number} totalCount Total number of models on the node
 * @returns {{ text: string, tooltip: string }}
 */
export function formatPopoverCountLabel(visibleCount = 0, totalCount = 0) {
    const safeTotal = Math.max(0, Number(totalCount) || 0);
    const safeVisible = Math.max(0, Math.min(safeTotal, Number(visibleCount) || 0));
    if (safeVisible === safeTotal) {
        return {
            text: `${safeTotal}`,
            tooltip: safeTotal === 1 ? '1 model' : `${safeTotal} models`,
        };
    }
    return {
        text: `${safeVisible}/${safeTotal}`,
        tooltip: `${safeVisible} of ${safeTotal} models`,
    };
}

/**
 * Collects unique categories present across the popover models.
 * @param {Array} models List of model references
 * @param {Function|null} formatCategory Optional category formatter
 * @returns {Array<{ key: string, label: string, colorKey: string, count: number }>}
 */
export function getPopoverCategoryFilters(models = [], formatCategory = null) {
    const map = new Map();
    for (const model of Array.isArray(models) ? models : []) {
        const key = getNormalizedCategoryKey(model);
        const existing = map.get(key);
        if (existing) {
            existing.count += 1;
            continue;
        }
        const label = getResolvedModelCategoryLabel(model, formatCategory);
        map.set(key, {
            key,
            label,
            colorKey: getCategoryColorKey(model?.category || label),
            count: 1,
        });
    }
    return Array.from(map.values()).sort((a, b) => (
        a.label.localeCompare(b.label, undefined, { numeric: true, sensitivity: 'base' })
    ));
}

/**
 * Returns status counts across the popover models.
 * @param {Array} models List of model references
 * @returns {{ local: number, missing: number, hasMixed: boolean }}
 */
function getPopoverStatusCounts(models = []) {
    let local = 0;
    let missing = 0;
    for (const model of Array.isArray(models) ? models : []) {
        if (isModelMissingOrPending(model)) {
            missing += 1;
        } else {
            local += 1;
        }
    }
    return {
        local,
        missing,
        hasMixed: local > 0 && missing > 0,
    };
}

/**
 * Filters and sorts popover models while preserving each entry's original array index.
 * @param {Array} models List of model references
 * @param {Object} options Filter and sort options
 * @returns {Array<{ model: Object, index: number, details: Object, isMissingOrPending: boolean, categoryKey: string }>}
 */
export function filterAndSortPopoverModels(
    models = [],
    {
        query = '',
        sort = 'default',
        category = 'all',
        categories = null,
        status = 'all',
        formatCategory = null,
    } = {},
) {
    const list = Array.isArray(models) ? models : [];
    const tokens = String(query || '')
        .trim()
        .toLowerCase()
        .split(/\s+/)
        .filter(Boolean);
    const selectedCategories = normalizeCategorySelection(categories, category);
    const normalizedStatus = String(status || 'all').trim().toLowerCase() || 'all';

    const items = [];
    for (let index = 0; index < list.length; index++) {
        const model = list[index];
        const categoryKey = getNormalizedCategoryKey(model);
        const missingOrPending = isModelMissingOrPending(model);

        if (selectedCategories.size > 0 && !selectedCategories.has(categoryKey)) {
            continue;
        }
        if (normalizedStatus === 'local' && missingOrPending) {
            continue;
        }
        if (normalizedStatus === 'missing' && !missingOrPending) {
            continue;
        }

        const details = getModelDisplayDetails(model, formatCategory);
        if (tokens.length > 0) {
            const haystack = [
                details.filename,
                details.category,
                model?.category,
                details.widgetName,
                details.subfolder,
                details.fullPath,
                model?.original_path,
                model?.relative_path,
            ]
                .filter(Boolean)
                .join(' ')
                .toLowerCase();

            if (!tokens.every(token => haystack.includes(token))) {
                continue;
            }
        }

        items.push({
            model,
            index,
            details,
            isMissingOrPending: missingOrPending,
            categoryKey,
        });
    }

    if (sort === 'name-asc' || sort === 'name-desc') {
        const direction = sort === 'name-asc' ? 1 : -1;
        items.sort((a, b) => {
            const cmp = a.details.filename.localeCompare(
                b.details.filename,
                undefined,
                { numeric: true, sensitivity: 'base' },
            );
            if (cmp !== 0) return cmp * direction;
            return a.index - b.index;
        });
    }

    return items;
}

/**
 * Builds the preview image endpoint URL for a given model if a path is present.
 * @param {Object} model Model reference or metadata object
 * @returns {string} URL to query model preview or empty string
 */
export function getModelPreviewUrl(model = {}) {
    const modelPath = String(
        model.resolved_path
        || model.path
        || model.full_path
        || model.original_path
        || ''
    ).trim();
    if (!modelPath) return '';

    const apiRef = (typeof api !== 'undefined' && api)
        || (typeof window !== 'undefined' ? window.app?.api : null);
    const endpoint = typeof apiRef?.apiURL === 'function'
        ? apiRef.apiURL('/model_resolver/model-preview')
        : '/model_resolver/model-preview';

    return `${endpoint}?path=${encodeURIComponent(modelPath)}`;
}

/**
 * Maps a category name to the corresponding model type color token.
 * @param {string} category Model category string
 * @returns {string} Token name matching CSS type classes (e.g. 'lora', 'model', 'vae')
 */
export function getCategoryColorKey(category = '') {
    const raw = String(category || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '_');
    const mapping = {
        loras: 'lora',
        lora: 'lora',
        lycoris: 'lora',
        locon: 'lora',
        dora: 'lora',
        hypernetworks: 'lora',
        hypernetwork: 'lora',
        style_models: 'lora',
        style_model: 'lora',
        checkpoints: 'model',
        checkpoint: 'model',
        ckpt: 'model',
        diffusion_models: 'model',
        diffusion_model: 'model',
        diffusion: 'model',
        unet: 'model',
        model: 'model',
        vae: 'vae',
        vaes: 'vae',
        vae_approx: 'vae',
        taesd: 'vae',
        controlnet: 'controlnet',
        controlnets: 'controlnet',
        t2i_adapter: 'controlnet',
        t2i_adapters: 'controlnet',
        clip: 'clip',
        text_encoders: 'clip',
        text_encoder: 'clip',
        clip_vision: 'clip',
        embeddings: 'conditioning',
        embedding: 'conditioning',
        textual_inversion: 'conditioning',
        upscale_models: 'image',
        upscale_model: 'image',
    };
    return mapping[raw] || 'generic';
}

/**
 * Extracts display details for a model entry in the node popover.
 * @param {Object} model Model reference or metadata object
 * @param {Function|null} formatCategory Optional category formatter
 * @returns {Object} { filename, category, categoryKey, widgetName, subtitle, tooltip, slot, subfolder, fullPath, previewUrl }
 */
export function getModelDisplayDetails(model = {}, formatCategory = null) {
    const filename = getResolvedModelFilename(model);
    const category = getResolvedModelCategoryLabel(model, formatCategory);
    const categoryKey = getCategoryColorKey(model.category || category);
    const widgetName = String(model.widget_name || '').trim();
    const slot = widgetName ? `${category} · ${widgetName}` : category;

    const originalPath = String(model.original_path || model.path || model.full_path || '').trim();
    let subfolder = '';
    const normalized = originalPath.replace(/\\/g, '/');
    const lastSlash = normalized.lastIndexOf('/');
    if (lastSlash > 0) {
        subfolder = normalized.substring(0, lastSlash).replace(/\//g, '\\');
    }

    let subtitle = slot;
    if (subfolder && subfolder !== '.') {
        subtitle = `${slot} (${subfolder})`;
    }

    const fullPath = String(model.full_path || model.path || model.resolved_path || originalPath || filename);
    const tooltip = (fullPath && fullPath !== filename) ? `${filename}\n${fullPath}` : filename;
    const previewUrl = getModelPreviewUrl(model);

    return {
        filename,
        category,
        categoryKey,
        widgetName,
        subtitle,
        tooltip,
        slot,
        subfolder,
        fullPath,
        previewUrl,
    };
}

/**
 * Renders the rows or empty state inside the popover body.
 * @param {Array} items Filtered and sorted items returned by filterAndSortPopoverModels
 * @param {Object} options Rendering context
 * @param {number} options.totalCount Total number of models on the node
 * @returns {string} HTML string
 */
export function renderNodeModelRowsHtml(items = [], { totalCount = 0 } = {}) {
    if (totalCount === 0) {
        return `
            <div class="mr-node-popover-empty">
                <span>No models detected on this node</span>
            </div>
        `;
    }

    if (items.length === 0) {
        return `
            <div class="mr-node-popover-empty">
                <span>No models match your filter</span>
                <button type="button" class="mr-node-popover-empty-reset" data-action="clear-filters">Clear filters</button>
            </div>
        `;
    }

    return items.map(({ model, index, details, isMissingOrPending }) => {
        const hasLocalPath = !isMissingOrPending && Boolean(
            model?.exists
            || model?.resolved_path
            || model?.full_path
            || model?.path
            || model?.original_path
        );
        return `
            <div class="mr-node-popover-row" data-model-index="${index}">
                <div class="mr-node-popover-model" data-tooltip="${escapeHtml(details.tooltip)}"${details.previewUrl ? ` data-tooltip-image="${escapeHtml(details.previewUrl)}"` : ''}>
                    <span class="mr-node-popover-model-name">${escapeHtml(details.filename)}</span>
                    <small class="mr-node-popover-model-sub">
                        <span class="mr-node-popover-tag mr-node-popover-tag--${details.categoryKey}">${escapeHtml(details.category)}</span>
                        ${details.widgetName ? `<span class="mr-node-popover-widget-name">· ${escapeHtml(details.widgetName)}</span>` : ''}
                        ${details.subfolder ? `<span class="mr-node-popover-subfolder">(${escapeHtml(details.subfolder)})</span>` : ''}
                    </small>
                </div>
                <div class="mr-node-popover-actions">
                    <button type="button" class="mr-node-popover-action-btn mr-action-search"
                        data-action="search"
                        data-tooltip="Show in Model Resolver"
                        aria-label="Show in Model Resolver">${getSvgIcon('search')}</button>
                    ${hasLocalPath ? `<button type="button" class="mr-node-popover-action-btn mr-action-use"
                        data-action="use"
                        data-tooltip="Use on Canvas"
                        aria-label="Use on Canvas">${getSvgIcon('circlePlus')}</button>` : ''}
                    <button type="button" class="mr-node-popover-action-btn mr-action-info"
                        data-action="info"
                        data-tooltip="Show info"
                        aria-label="Show info">${getSvgIcon('info')}</button>
                    ${hasLocalPath ? `<button type="button" class="mr-node-popover-action-btn mr-action-folder"
                        data-action="folder"
                        data-tooltip="Open containing folder"
                        aria-label="Open containing folder">${getSvgIcon('folderOpen')}</button>` : ''}
                </div>
            </div>
        `;
    }).join('');
}

function renderPopoverFilterPanelHtml({
    categoryFilters = [],
    selectedCategories = new Set(),
    statusCounts = { local: 0, missing: 0, hasMixed: false },
    activeStatus = 'all',
    totalCount = 0,
    isOpen = false,
} = {}) {
    const showCategories = categoryFilters.length > 1;
    const showStatus = statusCounts.hasMixed;
    if (!showCategories && !showStatus) return '';

    const normalizedStatus = String(activeStatus || 'all').trim().toLowerCase() || 'all';
    const hasSelectedCategories = selectedCategories.size > 0;

    const categorySectionHtml = showCategories
        ? `
            <div class="mr-node-popover-filter-section">
                <div class="mr-node-popover-filter-section-header">
                    <span>Categories</span>
                    <button type="button"
                        class="mr-node-popover-filter-reset"
                        data-action="clear-categories"${hasSelectedCategories ? '' : ' hidden'}>Reset</button>
                </div>
                <div class="mr-node-popover-filter-options" role="group" aria-label="Filter by category">
                    <button type="button"
                        class="mr-node-popover-filter-option${hasSelectedCategories ? '' : ' is-checked'}"
                        role="checkbox"
                        aria-checked="${hasSelectedCategories ? 'false' : 'true'}"
                        data-action="clear-categories">
                        <span class="mr-node-popover-filter-check" aria-hidden="true">${getSvgIcon('check')}</span>
                        <span class="mr-node-popover-filter-label">All</span>
                        <span class="mr-node-popover-filter-count">${totalCount}</span>
                    </button>
                    ${categoryFilters.map(item => {
                        const isChecked = selectedCategories.has(item.key);
                        return `<button type="button"
                            class="mr-node-popover-filter-option${isChecked ? ' is-checked' : ''}"
                            role="checkbox"
                            aria-checked="${isChecked ? 'true' : 'false'}"
                            data-action="toggle-category"
                            data-category="${escapeHtml(item.key)}">
                            <span class="mr-node-popover-filter-check" aria-hidden="true">${getSvgIcon('check')}</span>
                            <span class="mr-node-popover-filter-dot mr-node-popover-filter-dot--${item.colorKey}" aria-hidden="true"></span>
                            <span class="mr-node-popover-filter-label">${escapeHtml(item.label)}</span>
                            <span class="mr-node-popover-filter-count">${item.count}</span>
                        </button>`;
                    }).join('')}
                </div>
            </div>
        `
        : '';

    const statusSectionHtml = showStatus
        ? `
            <div class="mr-node-popover-filter-section">
                <div class="mr-node-popover-filter-section-header">
                    <span>Status</span>
                </div>
                <div class="mr-node-popover-filter-status-row" role="group" aria-label="Filter by status">
                    <button type="button" class="mr-node-popover-filter-chip${normalizedStatus === 'all' ? ' is-active' : ''}" data-action="filter-status" data-status="all" aria-pressed="${normalizedStatus === 'all' ? 'true' : 'false'}">All</button>
                    <button type="button" class="mr-node-popover-filter-chip${normalizedStatus === 'local' ? ' is-active' : ''}" data-action="filter-status" data-status="local" aria-pressed="${normalizedStatus === 'local' ? 'true' : 'false'}">Local <span class="mr-node-popover-filter-count">${statusCounts.local}</span></button>
                    <button type="button" class="mr-node-popover-filter-chip${normalizedStatus === 'missing' ? ' is-active' : ''}" data-action="filter-status" data-status="missing" aria-pressed="${normalizedStatus === 'missing' ? 'true' : 'false'}">Missing <span class="mr-node-popover-filter-count">${statusCounts.missing}</span></button>
                </div>
            </div>
        `
        : '';

    return `
        <div class="mr-node-popover-filter-panel" aria-label="Model filters"${isOpen ? '' : ' hidden'}>
            ${categorySectionHtml}
            ${statusSectionHtml}
        </div>
    `;
}

/**
 * Renders the HTML markup for the node model popover.
 * @param {Object} options Configuration object
 * @param {Array} options.models List of model references
 * @param {Function|null} options.formatCategory Optional category formatter
 * @param {string} options.query Initial search query
 * @param {string} options.sort Initial sort mode ('default' | 'name-asc' | 'name-desc')
 * @param {string} options.category Legacy single category filter
 * @param {Array|Set|null} options.categories Multi-select category filters
 * @param {string} options.status Initial status filter ('all' | 'local' | 'missing')
 * @param {boolean} options.filterMenuOpen Whether the collapsible filter panel is open
 * @param {boolean} options.isExpanded Whether the list is expanded to viewport height
 * @param {boolean} options.canExpand Whether the expand toggle button should be visible
 * @returns {string} HTML string
 */
export function renderNodeModelPopoverHtml({
    models = [],
    formatCategory = null,
    query = '',
    sort = 'default',
    category = 'all',
    categories = null,
    status = 'all',
    filterMenuOpen = false,
    isExpanded = false,
    canExpand = false,
} = {}) {
    const safeModels = Array.isArray(models) ? models : [];
    const totalCount = safeModels.length;
    const selectedCategories = normalizeCategorySelection(categories, category);
    const filteredItems = filterAndSortPopoverModels(safeModels, {
        query,
        sort,
        categories: selectedCategories,
        status,
        formatCategory,
    });
    const countInfo = formatPopoverCountLabel(filteredItems.length, totalCount);
    const sortMode = NODE_POPOVER_SORT_MODES.includes(sort) ? sort : 'default';
    const sortMeta = getSortModeMeta(sortMode);
    const categoryFilters = getPopoverCategoryFilters(safeModels, formatCategory);
    const statusCounts = getPopoverStatusCounts(safeModels);
    const hasCategories = categoryFilters.length > 1;
    const hasFilterOptions = hasCategories || statusCounts.hasMixed;
    const activeFilterCount = getActiveFilterCount(selectedCategories, status, {
        hasCategories,
        hasMixedStatus: statusCounts.hasMixed,
    });
    const filterBtnClasses = [
        'mr-node-popover-filter-btn',
        filterMenuOpen ? 'is-open' : '',
        activeFilterCount > 0 ? 'is-active' : '',
    ].filter(Boolean).join(' ');
    const filterTooltip = activeFilterCount > 0
        ? `Filter models (${activeFilterCount} active)`
        : 'Filter by category or status';
    const filterButtonHtml = hasFilterOptions
        ? `<button type="button"
                class="${filterBtnClasses}"
                data-action="toggle-filter-menu"
                aria-expanded="${filterMenuOpen ? 'true' : 'false'}"
                aria-label="${escapeHtml(filterTooltip)}"
                data-tooltip="${escapeHtml(filterTooltip)}">${renderFilterButtonInnerHtml(activeFilterCount)}</button>`
        : '';
    const filtersPanelHtml = renderPopoverFilterPanelHtml({
        categoryFilters,
        selectedCategories,
        statusCounts,
        activeStatus: status,
        totalCount,
        isOpen: filterMenuOpen,
    });
    const rowsHtml = renderNodeModelRowsHtml(filteredItems, { totalCount });
    const expandLabel = getExpandButtonLabel(isExpanded, filteredItems.length);
    const expandTooltip = isExpanded ? 'Collapse list' : 'Expand list to fit screen';

    return `
        <div class="mr-node-popover-header">
            <span class="mr-node-popover-logo" aria-hidden="true">${getSvgIcon('modelResolver')}</span>
            <div class="mr-node-popover-search${totalCount === 0 ? ' is-disabled' : ''}">
                <span class="mr-node-popover-search-icon" aria-hidden="true">${getSvgIcon('search')}</span>
                <input type="text"
                    class="mr-node-popover-search-input"
                    value="${escapeHtml(query)}"
                    placeholder="Search models..."
                    autocomplete="off"
                    spellcheck="false"
                    aria-label="Search models"${totalCount === 0 ? ' disabled' : ''}>
                <button type="button"
                    class="mr-node-popover-search-clear"
                    data-action="clear-search"
                    aria-label="Clear search"
                    data-tooltip="Clear search"${query ? '' : ' hidden'}>${getSvgIcon('x')}</button>
            </div>
            ${filterButtonHtml}
            <button type="button"
                class="mr-node-popover-sort-btn${sortMode !== 'default' ? ' is-active' : ''}"
                data-action="toggle-sort"
                data-sort="${sortMode}"
                aria-label="${escapeHtml(sortMeta.ariaLabel)}"
                aria-pressed="${sortMode !== 'default' ? 'true' : 'false'}"
                data-tooltip="${escapeHtml(sortMeta.tooltip)}"${totalCount < 2 ? ' disabled' : ''}>${renderSortButtonInnerHtml(sortMode)}</button>
            <span class="mr-node-popover-count"
                data-tooltip="${escapeHtml(countInfo.tooltip)}"
                aria-label="${escapeHtml(countInfo.tooltip)}">${escapeHtml(countInfo.text)}</span>
            <button type="button" class="mr-node-popover-close-btn" data-action="close"
                aria-label="Close" data-tooltip="Close">${getSvgIcon('x')}</button>
        </div>
        ${filtersPanelHtml}
        <div class="mr-node-popover-body">
            ${rowsHtml}
        </div>
        <button type="button"
            class="mr-node-popover-expand-btn${isExpanded ? ' is-expanded' : ''}"
            data-action="toggle-expand"
            aria-expanded="${isExpanded ? 'true' : 'false'}"
            data-tooltip="${escapeHtml(expandTooltip)}"${canExpand ? '' : ' hidden'}>
            <span class="mr-node-popover-expand-icon" aria-hidden="true">${getSvgIcon('chevronDown')}</span>
            <span class="mr-node-popover-expand-label">${escapeHtml(expandLabel)}</span>
        </button>
        <div class="mr-node-popover-footer">
            <button type="button" class="mr-node-popover-open-btn" data-action="open-resolver">
                <span class="mr-node-popover-open-icon" aria-hidden="true">${getSvgIcon('modelResolver')}</span>
                <span>Open Model Resolver</span>
            </button>
        </div>
    `.trim();
}

/**
 * Controller class for managing the floating node model popover overlay.
 */
export class NodeModelPopover {
    static activeInstance = null;

    static closeActive() {
        if (NodeModelPopover.activeInstance) {
            NodeModelPopover.activeInstance.close();
        }
    }

    static toggle(options = {}) {
        if (NodeModelPopover.activeInstance) {
            const sameNode = NodeModelPopover.activeInstance.node === options.node;
            NodeModelPopover.closeActive();
            if (sameNode) {
                return null;
            }
        }
        const popover = new NodeModelPopover(options);
        popover.open();
        return popover;
    }

    constructor({
        node = null,
        models = [],
        handlers = {},
        formatCategory = null,
        anchorElement = null,
        point = null,
        owner = null,
        initialExpanded = null,
    } = {}) {
        this.node = node;
        this.models = models || [];
        this.handlers = handlers || {};
        this.formatCategory = formatCategory;
        this.anchorElement = anchorElement;
        this.point = point;
        this.owner = owner;
        this.element = null;
        this.searchQuery = '';
        this.sortMode = 'default';
        this.selectedCategories = new Set();
        this.statusFilter = 'all';
        this.isFilterMenuOpen = false;
        this.wantsExpanded = typeof initialExpanded === 'boolean'
            ? initialExpanded
            : safeStorage.getItem(NODE_POPOVER_EXPANDED_STORAGE_KEY, '0') === '1';
        this.isExpanded = false;
        this.originalTop = null;
        this._categoryFilters = getPopoverCategoryFilters(this.models, this.formatCategory);
        this._statusCounts = getPopoverStatusCounts(this.models);
        this._boundPointerDown = null;
        this._boundKeyDown = null;
        this._boundClose = null;
    }

    getDialogRef() {
        return this.owner?.dialog || (typeof window !== 'undefined' ? window.ModelResolverDialog : null);
    }

    getFilteredItems() {
        return filterAndSortPopoverModels(this.models, {
            query: this.searchQuery,
            sort: this.sortMode,
            categories: this.selectedCategories,
            status: this.statusFilter,
            formatCategory: this.formatCategory,
        });
    }

    open() {
        if (typeof document === 'undefined') return;

        NodeModelPopover.closeActive();
        NodeModelPopover.activeInstance = this;

        const container = document.createElement('div');
        container.className = 'mr-node-popover';
        container.setAttribute('role', 'dialog');
        container.setAttribute('aria-modal', 'false');
        container.setAttribute('aria-label', 'Node Models');
        container.innerHTML = renderNodeModelPopoverHtml({
            node: this.node,
            models: this.models,
            formatCategory: this.formatCategory,
            query: this.searchQuery,
            sort: this.sortMode,
            categories: this.selectedCategories,
            status: this.statusFilter,
            filterMenuOpen: this.isFilterMenuOpen,
            isExpanded: false,
            canExpand: false,
        });

        container.style.position = 'fixed';
        container.style.visibility = 'hidden';
        container.style.opacity = '0';
        container.style.top = '0px';
        container.style.left = '0px';

        document.body.appendChild(container);
        this.element = container;

        // Lock the rendered width so live filtering does not shift header controls horizontally.
        if (container.offsetWidth > 0) {
            const lockedWidth = Math.min(480, Math.max(360, Math.ceil(container.offsetWidth)));
            container.style.width = `${lockedWidth}px`;
        }

        this.bindEvents();
        this.position();
        this.updateLayout();

        container.style.visibility = 'visible';
        container.style.opacity = '1';

        const dialog = this.getDialogRef();
        if (dialog?.bindTooltips) {
            dialog.bindTooltips(container);
        }

        if (this.models.length > 1) {
            const searchInput = container.querySelector?.('.mr-node-popover-search-input');
            searchInput?.focus?.({ preventScroll: true });
        }
    }

    updateFilterControlsUi() {
        if (!this.element) return;

        const hasCategories = this._categoryFilters.length > 1;
        const hasMixedStatus = this._statusCounts.hasMixed;
        const activeFilterCount = getActiveFilterCount(this.selectedCategories, this.statusFilter, {
            hasCategories,
            hasMixedStatus,
        });

        const filterBtn = this.element.querySelector?.('.mr-node-popover-filter-btn');
        if (filterBtn) {
            const tooltip = activeFilterCount > 0
                ? `Filter models (${activeFilterCount} active)`
                : 'Filter by category or status';
            filterBtn.classList?.toggle('is-open', this.isFilterMenuOpen);
            filterBtn.classList?.toggle('is-active', activeFilterCount > 0);
            filterBtn.setAttribute('aria-expanded', this.isFilterMenuOpen ? 'true' : 'false');
            filterBtn.setAttribute('aria-label', tooltip);
            filterBtn.setAttribute('data-tooltip', tooltip);
            filterBtn.innerHTML = renderFilterButtonInnerHtml(activeFilterCount);
        }

        const filterPanel = this.element.querySelector?.('.mr-node-popover-filter-panel');
        if (filterPanel) {
            filterPanel.hidden = !this.isFilterMenuOpen;
        }

        const resetBtn = this.element.querySelector?.('.mr-node-popover-filter-reset');
        if (resetBtn) {
            resetBtn.hidden = this.selectedCategories.size === 0;
        }

        const optionButtons = this.element.querySelectorAll?.('.mr-node-popover-filter-option');
        if (optionButtons) {
            optionButtons.forEach((btn) => {
                let checked = false;
                if (btn.dataset.action === 'clear-categories') {
                    checked = this.selectedCategories.size === 0;
                } else if (btn.dataset.action === 'toggle-category') {
                    checked = this.selectedCategories.has(btn.dataset.category || '');
                }
                btn.classList?.toggle('is-checked', checked);
                btn.setAttribute('aria-checked', checked ? 'true' : 'false');
            });
        }

        const filterChips = this.element.querySelectorAll?.('.mr-node-popover-filter-chip');
        if (filterChips) {
            filterChips.forEach((chip) => {
                if (chip.dataset.action === 'filter-status') {
                    const isActive = (chip.dataset.status || 'all') === this.statusFilter;
                    chip.classList?.toggle('is-active', isActive);
                    chip.setAttribute('aria-pressed', isActive ? 'true' : 'false');
                }
            });
        }
    }

    updateLayout(filteredCount = null) {
        if (!this.element) return;

        const bodyEl = this.element.querySelector?.('.mr-node-popover-body');
        const expandBtn = this.element.querySelector?.('.mr-node-popover-expand-btn');
        if (!bodyEl || !expandBtn) return;

        const visibleCount = typeof filteredCount === 'number'
            ? filteredCount
            : this.getFilteredItems().length;
        const headerEl = this.element.querySelector?.('.mr-node-popover-header');
        const filterPanel = this.element.querySelector?.('.mr-node-popover-filter-panel');
        const footerEl = this.element.querySelector?.('.mr-node-popover-footer');

        const borderHeight = 2;
        const headerHeight = headerEl?.offsetHeight || 42;
        const filterPanelHeight = (filterPanel && !filterPanel.hidden)
            ? (filterPanel.offsetHeight || 0)
            : 0;
        const footerHeight = footerEl?.offsetHeight || 42;
        const hasExpandBar = !expandBtn.hidden && expandBtn.offsetHeight > 0;
        const expandBarHeight = hasExpandBar ? expandBtn.offsetHeight : NODE_POPOVER_EXPAND_BAR_HEIGHT;
        const overheadHeight = borderHeight + headerHeight + filterPanelHeight + footerHeight + (hasExpandBar ? expandBarHeight : 0);
        const contentHeight = bodyEl.scrollHeight > 0
            ? bodyEl.scrollHeight
            : (visibleCount > 0 ? visibleCount * NODE_POPOVER_ESTIMATED_ROW_HEIGHT : 56);
        const viewportHeight = (typeof window !== 'undefined' && window.innerHeight > 0)
            ? window.innerHeight
            : 900;
        const baseTop = this.originalTop !== null ? this.originalTop : NODE_POPOVER_VIEWPORT_MARGIN;

        const layout = computePopoverLayout({
            viewportHeight,
            originalTop: baseTop,
            overheadHeight,
            contentHeight,
            wantsExpanded: this.wantsExpanded,
            expandBarHeight,
            hasExpandBar,
        });

        this.isExpanded = layout.isExpanded;
        expandBtn.hidden = !layout.canExpand;
        expandBtn.classList?.toggle('is-expanded', layout.isExpanded);
        expandBtn.setAttribute('aria-expanded', layout.isExpanded ? 'true' : 'false');
        const expandTooltip = layout.isExpanded ? 'Collapse list' : 'Expand list to fit screen';
        expandBtn.setAttribute('data-tooltip', expandTooltip);
        const labelEl = expandBtn.querySelector?.('.mr-node-popover-expand-label');
        const labelText = getExpandButtonLabel(layout.isExpanded, visibleCount);
        if (labelEl) {
            labelEl.textContent = labelText;
        }

        bodyEl.style.maxHeight = `${layout.bodyMaxHeight}px`;
        this.element.style.maxHeight = layout.isExpanded ? `${layout.totalHeight}px` : '';
        if (this.originalTop !== null) {
            this.element.style.top = `${layout.top}px`;
        }
    }

    toggleExpand() {
        this.wantsExpanded = !this.isExpanded;
        safeStorage.setItem(NODE_POPOVER_EXPANDED_STORAGE_KEY, this.wantsExpanded ? '1' : '0');
        this.getDialogRef()?.hideTooltip?.();
        this.updateLayout();
    }

    toggleFilterMenu() {
        this.isFilterMenuOpen = !this.isFilterMenuOpen;
        this.getDialogRef()?.hideTooltip?.();
        this.updateFilterControlsUi();
        this.updateLayout();
    }

    toggleCategory(categoryKey) {
        const normalized = String(categoryKey || '').trim().toLowerCase();
        if (!normalized || normalized === 'all') {
            this.selectedCategories.clear();
        } else if (this.selectedCategories.has(normalized)) {
            this.selectedCategories.delete(normalized);
        } else {
            this.selectedCategories.add(normalized);
            if (
                this._categoryFilters.length > 0
                && this.selectedCategories.size >= this._categoryFilters.length
            ) {
                this.selectedCategories.clear();
            }
        }
        this.updateView();
    }

    updateView() {
        if (!this.element) return;

        const dialog = this.getDialogRef();
        dialog?.hideTooltip?.();

        const filteredItems = this.getFilteredItems();

        const bodyEl = this.element.querySelector?.('.mr-node-popover-body');
        if (bodyEl) {
            bodyEl.innerHTML = renderNodeModelRowsHtml(filteredItems, {
                totalCount: this.models.length,
            });
            bodyEl.scrollTop = 0;
            if (dialog?.bindTooltips) {
                dialog.bindTooltips(bodyEl);
            }
        }

        const countEl = this.element.querySelector?.('.mr-node-popover-count');
        if (countEl) {
            const countInfo = formatPopoverCountLabel(filteredItems.length, this.models.length);
            countEl.textContent = countInfo.text;
            countEl.setAttribute('data-tooltip', countInfo.tooltip);
            countEl.setAttribute('aria-label', countInfo.tooltip);
        }

        const clearBtn = this.element.querySelector?.('.mr-node-popover-search-clear');
        if (clearBtn) {
            clearBtn.hidden = !this.searchQuery;
        }

        const sortBtn = this.element.querySelector?.('.mr-node-popover-sort-btn');
        if (sortBtn) {
            const sortMeta = getSortModeMeta(this.sortMode);
            sortBtn.dataset.sort = this.sortMode;
            sortBtn.classList?.toggle('is-active', this.sortMode !== 'default');
            sortBtn.setAttribute('aria-label', sortMeta.ariaLabel);
            sortBtn.setAttribute('aria-pressed', this.sortMode !== 'default' ? 'true' : 'false');
            sortBtn.setAttribute('data-tooltip', sortMeta.tooltip);
            sortBtn.innerHTML = renderSortButtonInnerHtml(this.sortMode);
        }

        this.updateFilterControlsUi();
        this.updateLayout(filteredItems.length);
    }

    resetFilters({ focusSearch = false } = {}) {
        this.searchQuery = '';
        this.selectedCategories.clear();
        this.statusFilter = 'all';
        const searchInput = this.element?.querySelector?.('.mr-node-popover-search-input');
        if (searchInput) {
            searchInput.value = '';
        }
        this.updateView();
        if (focusSearch) {
            searchInput?.focus?.({ preventScroll: true });
        }
    }

    bindEvents() {
        if (!this.element) return;

        // Stop propagation of selection and context menu events so selecting or copying
        // text inside the popover is not blocked or hijacked by canvas/window event hooks.
        this.element.addEventListener('pointerdown', (event) => {
            event.stopPropagation();
        });
        this.element.addEventListener('mousedown', (event) => {
            event.stopPropagation();
        });
        this.element.addEventListener('contextmenu', (event) => {
            event.stopPropagation();
        });

        const searchInput = this.element.querySelector?.('.mr-node-popover-search-input');
        if (searchInput) {
            searchInput.addEventListener('input', (event) => {
                this.searchQuery = event?.target?.value ?? '';
                this.updateView();
            });
            const stopShortcutPropagation = (event) => {
                if (event.key !== 'Escape') {
                    event.stopPropagation();
                }
            };
            searchInput.addEventListener('keydown', stopShortcutPropagation);
            searchInput.addEventListener('keyup', stopShortcutPropagation);
            searchInput.addEventListener('keypress', stopShortcutPropagation);
        }

        this.element.addEventListener('click', (event) => {
            const target = event.target;
            const btn = target.closest('button');
            if (!btn) return;

            const action = btn.dataset.action;
            if (action === 'close') {
                this.close();
                return;
            }

            if (action === 'open-resolver') {
                this.close();
                this.handlers.openResolver?.();
                return;
            }

            if (action === 'clear-search') {
                this.searchQuery = '';
                const input = this.element?.querySelector?.('.mr-node-popover-search-input');
                if (input) {
                    input.value = '';
                }
                this.updateView();
                input?.focus?.({ preventScroll: true });
                return;
            }

            if (action === 'clear-filters') {
                this.resetFilters({ focusSearch: true });
                return;
            }

            if (action === 'toggle-sort') {
                this.sortMode = getNextSortMode(this.sortMode);
                this.updateView();
                return;
            }

            if (action === 'toggle-filter-menu') {
                this.toggleFilterMenu();
                return;
            }

            if (action === 'toggle-category') {
                this.toggleCategory(btn.dataset.category);
                return;
            }

            if (action === 'clear-categories') {
                this.selectedCategories.clear();
                this.updateView();
                return;
            }

            if (action === 'filter-status') {
                const nextStatus = btn.dataset.status || 'all';
                this.statusFilter = (nextStatus === this.statusFilter && nextStatus !== 'all')
                    ? 'all'
                    : nextStatus;
                this.updateView();
                return;
            }

            if (action === 'toggle-expand') {
                this.toggleExpand();
                return;
            }

            const row = btn.closest('.mr-node-popover-row');
            if (!row) return;

            const index = Number(row.dataset.modelIndex);
            const model = this.models[index];
            if (!model) return;

            if (action === 'search') {
                this.close();
                this.handlers.showInResolver?.(model);
            } else if (action === 'use') {
                this.close();
                this.handlers.useOnCanvas?.(model);
            } else if (action === 'info') {
                this.close();
                this.handlers.showInfo?.(model);
            } else if (action === 'folder') {
                this.close();
                this.handlers.openContainingFolder?.(model);
            }
        });

        this._boundKeyDown = (event) => {
            if (event.key === 'Escape') {
                if (this.isFilterMenuOpen) {
                    event.preventDefault();
                    event.stopPropagation();
                    this.isFilterMenuOpen = false;
                    this.updateFilterControlsUi();
                    this.updateLayout();
                    return;
                }
                const activeSearchInput = this.element?.querySelector?.('.mr-node-popover-search-input');
                if (this.searchQuery && activeSearchInput && event.target === activeSearchInput) {
                    event.preventDefault();
                    event.stopPropagation();
                    this.searchQuery = '';
                    activeSearchInput.value = '';
                    this.updateView();
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                this.close();
            }
        };
        if (typeof document !== 'undefined') {
            document.addEventListener('keydown', this._boundKeyDown, true);
        }

        this._boundPointerDown = (event) => {
            if (!this.element) return;
            if (this.element.contains(event.target)) return;
            if (this.anchorElement && this.anchorElement.contains(event.target)) return;
            this.close();
        };
        setTimeout(() => {
            if (this.element && typeof document !== 'undefined') {
                document.addEventListener('pointerdown', this._boundPointerDown, true);
            }
        }, 10);

        this._boundClose = () => this.close();
        if (typeof window !== 'undefined') {
            window.addEventListener('resize', this._boundClose, { passive: true, once: true });
        }
        if (typeof app !== 'undefined' && app?.canvas?.canvas) {
            app.canvas.canvas.addEventListener('wheel', this._boundClose, { passive: true, once: true });
        }
    }

    position() {
        if (!this.element) return;

        const margin = NODE_POPOVER_VIEWPORT_MARGIN;
        const popoverWidth = this.element.offsetWidth || 380;
        const popoverHeight = this.element.offsetHeight || 160;

        let left;
        let top;

        if (this.anchorElement?.getBoundingClientRect) {
            const rect = this.anchorElement.getBoundingClientRect();
            left = rect.left;
            top = rect.bottom + 6;

            if (top + popoverHeight > window.innerHeight - margin) {
                if (rect.top - popoverHeight - 6 >= margin) {
                    top = rect.top - popoverHeight - 6;
                } else {
                    top = Math.max(margin, window.innerHeight - popoverHeight - margin);
                }
            }
        } else if (this.point && typeof this.point.x === 'number') {
            left = this.point.x;
            top = this.point.y + 6;
            if (top + popoverHeight > window.innerHeight - margin) {
                top = Math.max(margin, window.innerHeight - popoverHeight - margin);
            }
        } else {
            left = Math.round((window.innerWidth - popoverWidth) / 2);
            top = Math.round((window.innerHeight - popoverHeight) / 2);
        }

        if (left + popoverWidth > window.innerWidth - margin) {
            left = Math.max(margin, window.innerWidth - popoverWidth - margin);
        }
        if (left < margin) {
            left = margin;
        }

        this.originalTop = Math.round(top);
        this.element.style.left = `${Math.round(left)}px`;
        this.element.style.top = `${this.originalTop}px`;
    }

    close() {
        const dialog = this.getDialogRef();
        dialog?.hideTooltip?.();

        if (this._boundKeyDown) {
            if (typeof document !== 'undefined') {
                document.removeEventListener('keydown', this._boundKeyDown, true);
            }
            this._boundKeyDown = null;
        }
        if (this._boundPointerDown) {
            if (typeof document !== 'undefined') {
                document.removeEventListener('pointerdown', this._boundPointerDown, true);
            }
            this._boundPointerDown = null;
        }
        if (this._boundClose) {
            if (typeof window !== 'undefined') {
                window.removeEventListener('resize', this._boundClose);
            }
            if (typeof app !== 'undefined' && app?.canvas?.canvas) {
                app.canvas.canvas.removeEventListener('wheel', this._boundClose);
            }
            this._boundClose = null;
        }

        if (this.element && this.element.parentNode) {
            this.element.parentNode.removeChild(this.element);
        }
        this.element = null;

        if (NodeModelPopover.activeInstance === this) {
            NodeModelPopover.activeInstance = null;
        }
    }
}
