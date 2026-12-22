import assert from 'node:assert/strict';
import test from 'node:test';
import { Window } from 'happy-dom';

import {
  NODE_POPOVER_EXPANDED_STORAGE_KEY,
  computePopoverLayout,
  filterAndSortPopoverModels,
  formatPopoverCountLabel,
  getCategoryColorKey,
  getModelDisplayDetails,
  getModelPreviewUrl,
  getNextSortMode,
  getPopoverCategoryFilters,
  renderNodeModelPopoverHtml,
  NodeModelPopover,
} from '../web/resolver/node_popover.js';
import { safeStorage } from '../web/resolver/utils/html_utils.js';

function withHappyDom(run, { innerHeight = 900, innerWidth = 1280 } = {}) {
  const dom = new Window({ url: 'http://localhost/' });
  dom.innerHeight = innerHeight;
  dom.innerWidth = innerWidth;
  const prevWindow = globalThis.window;
  const prevDocument = globalThis.document;
  const prevEvent = globalThis.Event;
  const prevKeyboardEvent = globalThis.KeyboardEvent;
  const prevMouseEvent = globalThis.MouseEvent;

  globalThis.window = dom;
  globalThis.document = dom.document;
  globalThis.Event = dom.Event;
  globalThis.KeyboardEvent = dom.KeyboardEvent;
  globalThis.MouseEvent = dom.MouseEvent;

  try {
    safeStorage.removeItem(NODE_POPOVER_EXPANDED_STORAGE_KEY);
    return run(dom);
  } finally {
    NodeModelPopover.closeActive();
    safeStorage.removeItem(NODE_POPOVER_EXPANDED_STORAGE_KEY);
    globalThis.window = prevWindow;
    globalThis.document = prevDocument;
    globalThis.Event = prevEvent;
    globalThis.KeyboardEvent = prevKeyboardEvent;
    globalThis.MouseEvent = prevMouseEvent;
    dom.close();
  }
}

test('getCategoryColorKey maps model categories to standard design tokens', () => {
  assert.equal(getCategoryColorKey('loras'), 'lora');
  assert.equal(getCategoryColorKey('lora'), 'lora');
  assert.equal(getCategoryColorKey('checkpoints'), 'model');
  assert.equal(getCategoryColorKey('checkpoint'), 'model');
  assert.equal(getCategoryColorKey('diffusion_models'), 'model');
  assert.equal(getCategoryColorKey('vae'), 'vae');
  assert.equal(getCategoryColorKey('controlnet'), 'controlnet');
  assert.equal(getCategoryColorKey('clip'), 'clip');
  assert.equal(getCategoryColorKey('unknown_custom_type'), 'generic');
});

test('getModelDisplayDetails extracts clean filename, slot, subfolder, tooltip, and previewUrl', () => {
  const modelWithSubfolder = {
    name: 'Realism_Engine_Ideogram_V4.safetensors',
    filename: 'Realism_Engine_Ideogram_V4.safetensors',
    original_path: 'Ideogram 4.0\\base model\\Realism_Engine_Ideogram_V4.safetensors',
    category: 'loras',
    widget_name: 'lora_name_2',
    widget_index: 3,
    exists: true,
    full_path: 'E:\\ComfyUI\\models\\loras\\Ideogram 4.0\\base model\\Realism_Engine_Ideogram_V4.safetensors',
  };

  const details = getModelDisplayDetails(modelWithSubfolder);
  assert.equal(details.filename, 'Realism_Engine_Ideogram_V4.safetensors');
  assert.equal(details.slot, 'LORAS · lora_name_2');
  assert.equal(details.subfolder, 'Ideogram 4.0\\base model');
  assert.equal(details.subtitle, 'LORAS · lora_name_2 (Ideogram 4.0\\base model)');
  assert.match(details.tooltip, /Realism_Engine_Ideogram_V4\.safetensors/);
  assert.match(details.tooltip, /E:\\ComfyUI\\models\\loras/);
  assert.match(details.previewUrl, /\/model_resolver\/model-preview\?path=/);

  const flatModel = {
    original_path: '96YOTTEA-WAI.safetensors',
    category: 'loras',
    widget_name: 'lora_name_3',
  };
  const flatDetails = getModelDisplayDetails(flatModel);
  assert.equal(flatDetails.filename, '96YOTTEA-WAI.safetensors');
  assert.equal(flatDetails.slot, 'LORAS · lora_name_3');
  assert.equal(flatDetails.subfolder, '');
  assert.equal(flatDetails.subtitle, 'LORAS · lora_name_3');
  assert.match(flatDetails.previewUrl, /96YOTTEA-WAI\.safetensors/);

  assert.equal(getModelPreviewUrl({}), '');
});

test('getNextSortMode and formatPopoverCountLabel handle all states cleanly', () => {
  assert.equal(getNextSortMode('default'), 'name-asc');
  assert.equal(getNextSortMode('name-asc'), 'name-desc');
  assert.equal(getNextSortMode('name-desc'), 'default');
  assert.equal(getNextSortMode('unknown'), 'name-asc');

  assert.deepEqual(formatPopoverCountLabel(0, 0), { text: '0', tooltip: '0 models' });
  assert.deepEqual(formatPopoverCountLabel(1, 1), { text: '1', tooltip: '1 model' });
  assert.deepEqual(formatPopoverCountLabel(15, 15), { text: '15', tooltip: '15 models' });
  assert.deepEqual(formatPopoverCountLabel(3, 15), { text: '3/15', tooltip: '3 of 15 models' });
});

test('computePopoverLayout expands to full viewport height, shifts top upward, and respects overhead', () => {
  const shortList = computePopoverLayout({
    viewportHeight: 900,
    originalTop: 200,
    overheadHeight: 86,
    contentHeight: 230,
    wantsExpanded: true,
  });
  assert.equal(shortList.canExpand, false);
  assert.equal(shortList.isExpanded, false);
  assert.equal(shortList.top, 200);

  const collapsedLong = computePopoverLayout({
    viewportHeight: 900,
    originalTop: 300,
    overheadHeight: 86,
    contentHeight: 920,
    wantsExpanded: false,
  });
  assert.equal(collapsedLong.canExpand, true);
  assert.equal(collapsedLong.isExpanded, false);
  assert.equal(collapsedLong.bodyMaxHeight, 360);
  assert.equal(collapsedLong.top, 300);

  const expandedLong = computePopoverLayout({
    viewportHeight: 900,
    originalTop: 300,
    overheadHeight: 86,
    contentHeight: 920,
    wantsExpanded: true,
    hasExpandBar: false,
  });
  assert.equal(expandedLong.canExpand, true);
  assert.equal(expandedLong.isExpanded, true);
  assert.equal(expandedLong.totalHeight, 880);
  assert.equal(expandedLong.bodyMaxHeight, 766);
  assert.equal(expandedLong.top, 10);

  // When an open filter panel increases overhead, body height shrinks to stay inside viewport
  const expandedWithFilters = computePopoverLayout({
    viewportHeight: 900,
    originalTop: 10,
    overheadHeight: 226,
    contentHeight: 920,
    wantsExpanded: true,
    hasExpandBar: true,
  });
  assert.equal(expandedWithFilters.isExpanded, true);
  assert.equal(expandedWithFilters.totalHeight, 880);
  assert.equal(expandedWithFilters.bodyMaxHeight, 654);

  // Tiny viewport where expanding would not add meaningful room hides the expand bar
  const tinyViewport = computePopoverLayout({
    viewportHeight: 470,
    originalTop: 10,
    overheadHeight: 86,
    contentHeight: 920,
    wantsExpanded: true,
  });
  assert.equal(tinyViewport.canExpand, false);
  assert.equal(tinyViewport.isExpanded, false);
});

test('filterAndSortPopoverModels supports multi-token search, natural sorting, multi-select categories, and preserves original index', () => {
  const models = [
    { original_path: 'Anime\\lora_10.safetensors', category: 'loras', widget_name: 'lora_a', exists: true },
    { original_path: 'Style\\lora_2.safetensors', category: 'loras', widget_name: 'lora_b', exists: false },
    { original_path: 'sd_xl_base_1.0.safetensors', category: 'checkpoints', widget_name: 'ckpt_name', exists: true },
    { original_path: 'alpha_vae.safetensors', category: 'vae', widget_name: 'vae_name', exists: true },
  ];

  const asc = filterAndSortPopoverModels(models, { sort: 'name-asc' });
  assert.deepEqual(asc.map(item => item.details.filename), [
    'alpha_vae.safetensors',
    'lora_2.safetensors',
    'lora_10.safetensors',
    'sd_xl_base_1.0.safetensors',
  ]);
  assert.deepEqual(asc.map(item => item.index), [3, 1, 0, 2]);

  const desc = filterAndSortPopoverModels(models, { sort: 'name-desc' });
  assert.deepEqual(desc.map(item => item.details.filename), [
    'sd_xl_base_1.0.safetensors',
    'lora_10.safetensors',
    'lora_2.safetensors',
    'alpha_vae.safetensors',
  ]);

  const multiToken = filterAndSortPopoverModels(models, { query: 'style lora_2' });
  assert.deepEqual(multiToken.map(item => item.index), [1]);

  const byWidget = filterAndSortPopoverModels(models, { query: 'ckpt_name' });
  assert.deepEqual(byWidget.map(item => item.index), [2]);

  const byCategory = filterAndSortPopoverModels(models, { category: 'loras' });
  assert.deepEqual(byCategory.map(item => item.index), [0, 1]);

  const byMultipleCategories = filterAndSortPopoverModels(models, { categories: new Set(['loras', 'vae']) });
  assert.deepEqual(byMultipleCategories.map(item => item.index), [0, 1, 3]);

  const byMissing = filterAndSortPopoverModels(models, { status: 'missing' });
  assert.deepEqual(byMissing.map(item => item.index), [1]);

  const byLocalLoras = filterAndSortPopoverModels(models, { categories: ['loras'], status: 'local' });
  assert.deepEqual(byLocalLoras.map(item => item.index), [0]);

  assert.deepEqual(
    getPopoverCategoryFilters(models).map(c => `${c.key}:${c.count}`),
    ['checkpoints:1', 'loras:2', 'vae:1'],
  );
});

test('renderNodeModelPopoverHtml replaces node title with search/sort header and disables controls when empty', () => {
  const html = renderNodeModelPopoverHtml({
    node: { title: 'Empty Node', type: 'SomeNode' },
    models: [],
  });

  assert.doesNotMatch(html, /Empty Node/);
  assert.doesNotMatch(html, /mr-node-popover-title/);
  assert.match(html, /mr-node-popover-search-input[^>]*disabled/);
  assert.match(html, /mr-node-popover-sort-btn[^>]*disabled/);
  assert.doesNotMatch(html, /data-action="toggle-filter-menu"/);
  assert.match(html, /aria-label="0 models"/);
  assert.match(html, /No models detected on this node/);
  assert.match(html, /mr-node-popover-logo-btn[^>]*data-action="open-resolver"/);
  assert.match(html, /data-tooltip="Open Model Resolver"/);
  assert.doesNotMatch(html, /mr-node-popover-footer/);
  assert.doesNotMatch(html, /mr-node-popover-open-btn/);
  assert.ok(html.indexOf('mr-node-popover-logo-btn') < html.indexOf('mr-node-popover-search'));
});

test('renderNodeModelPopoverHtml hides filter controls for homogeneous local nodes and uses collapsible filter panel for mixed nodes', () => {
  const singleCatHtml = renderNodeModelPopoverHtml({
    node: { title: 'Lora Loader (LoraManager)', type: 'LoraLoader' },
    models: [
      { original_path: 'a.safetensors', category: 'loras', exists: true },
      { original_path: 'b.safetensors', category: 'loras', exists: true },
    ],
  });

  assert.doesNotMatch(singleCatHtml, /Lora Loader \(LoraManager\)/);
  assert.doesNotMatch(singleCatHtml, /data-action="toggle-filter-menu"/);
  assert.doesNotMatch(singleCatHtml, /mr-node-popover-filter-panel/);
  assert.match(singleCatHtml, /mr-node-popover-search-input/);
  assert.match(singleCatHtml, /data-action="toggle-sort"/);
  assert.match(singleCatHtml, /aria-label="2 models"/);

  const mixedHtml = renderNodeModelPopoverHtml({
    node: { title: 'LoRA Stacker', type: 'LoraStacker' },
    models: [
      { original_path: 'Ideogram 4.0\\base model\\Realism_Engine_Ideogram_V4.safetensors', category: 'loras', widget_name: 'lora_name_2', exists: true },
      { original_path: 'Illustrious\\anime\\96YOTTEA-WAI.safetensors', category: 'loras', widget_name: 'lora_name_3', exists: false },
      { original_path: 'sd_xl_base_1.0.safetensors', category: 'checkpoints', widget_name: 'ckpt_name', exists: true },
      { original_path: 'sdxl_vae.safetensors', category: 'vae', widget_name: 'vae_name', exists: true },
    ],
  });

  assert.doesNotMatch(mixedHtml, /LoRA Stacker/);
  assert.match(mixedHtml, /data-action="toggle-filter-menu"/);
  assert.match(mixedHtml, /mr-node-popover-filter-panel[^>]*hidden/);
  assert.match(mixedHtml, /data-action="toggle-category"[\s\S]*?data-category="checkpoints"/);
  assert.match(mixedHtml, /data-action="toggle-category"[\s\S]*?data-category="loras"/);
  assert.match(mixedHtml, /data-action="toggle-category"[\s\S]*?data-category="vae"/);
  assert.match(mixedHtml, /data-action="filter-status" data-status="local"/);
  assert.match(mixedHtml, /data-action="filter-status" data-status="missing"/);
  assert.match(mixedHtml, /aria-label="4 models"/);
  assert.match(mixedHtml, /mr-node-popover-tag--lora/);
  assert.match(mixedHtml, /mr-node-popover-tag--model/);
  assert.match(mixedHtml, /mr-node-popover-tag--vae/);
  assert.match(mixedHtml, /data-tooltip-image="[^"]*model-preview\?path=/);
  assert.match(mixedHtml, /data-action="search"/);
  assert.match(mixedHtml, /data-action="info"/);
  assert.match(mixedHtml, /data-action="folder"/);
  assert.match(mixedHtml, /data-action="toggle-expand"/);
  assert.match(mixedHtml, /mr-node-popover-logo-btn[^>]*data-action="open-resolver"/);
  assert.doesNotMatch(mixedHtml, /mr-node-popover-footer/);
});

test('renderNodeModelPopoverHtml shows active filter badge count when filter menu has active categories', () => {
  const html = renderNodeModelPopoverHtml({
    models: [
      { original_path: 'a.safetensors', category: 'loras', exists: true },
      { original_path: 'b.safetensors', category: 'checkpoints', exists: true },
      { original_path: 'c.safetensors', category: 'vae', exists: true },
    ],
    categories: ['loras', 'vae'],
    filterMenuOpen: true,
  });

  assert.match(html, /mr-node-popover-filter-badge">2</);
  assert.doesNotMatch(html, /mr-node-popover-filter-panel[^>]*hidden/);
  assert.match(html, /aria-expanded="true"/);
});

test('renderNodeModelPopoverHtml shows Clear filters button when query filters out every model', () => {
  const html = renderNodeModelPopoverHtml({
    models: [{ original_path: 'alpha.safetensors', category: 'loras', exists: true }],
    query: 'zzzz',
  });

  assert.match(html, /No models match your filter/);
  assert.match(html, /data-action="clear-filters"/);
  assert.match(html, /aria-label="0 of 1 models"/);
});

test('NodeModelPopover toggle static management safely handles headless state', () => {
  assert.equal(NodeModelPopover.activeInstance, null);
  NodeModelPopover.closeActive();
  assert.equal(NodeModelPopover.activeInstance, null);

  const instance = new NodeModelPopover({
    node: { id: 1 },
    models: [],
  });
  assert.equal(instance.models.length, 0);
  instance.close();
});

test('NodeModelPopover bindEvents stops propagation on pointerdown, mousedown, and contextmenu for text selection and copying', () => {
  const listeners = {};
  const mockElement = {
    addEventListener(name, handler) {
      listeners[name] = handler;
    },
    contains() {
      return false;
    },
  };

  const popover = new NodeModelPopover();
  popover.element = mockElement;
  popover.bindEvents();

  ['pointerdown', 'mousedown', 'contextmenu'].forEach((type) => {
    assert.equal(typeof listeners[type], 'function', `${type} listener must be registered`);
    let stopped = false;
    listeners[type]({
      stopPropagation() {
        stopped = true;
      },
    });
    assert.equal(stopped, true, `${type} must stop propagation for text selection and copying`);
  });
});

test('NodeModelPopover live search, sorting, multi-select filter menu, Escape precedence, and row actions work end-to-end', () => {
  withHappyDom(() => {
    const models = [
      { original_path: 'z_lora_10.safetensors', category: 'loras', exists: true },
      { original_path: 'a_lora_2.safetensors', category: 'loras', exists: true },
      { original_path: 'm_ckpt.safetensors', category: 'checkpoints', exists: false },
      { original_path: 'b_vae.safetensors', category: 'vae', exists: true },
    ];
    const shownInResolver = [];
    const tooltipEvents = { hidden: 0, bound: 0 };
    const popover = NodeModelPopover.toggle({
      node: { id: 42, title: 'Ignored Node Name' },
      models,
      handlers: {
        showInResolver: model => shownInResolver.push(model),
      },
      owner: {
        dialog: {
          hideTooltip() {
            tooltipEvents.hidden += 1;
          },
          bindTooltips() {
            tooltipEvents.bound += 1;
          },
        },
      },
    });

    assert.ok(popover?.element);
    assert.equal(popover.element.querySelector('.mr-node-popover-title'), null);

    const searchInput = popover.element.querySelector('.mr-node-popover-search-input');
    const sortBtn = popover.element.querySelector('.mr-node-popover-sort-btn');
    const clearBtn = popover.element.querySelector('.mr-node-popover-search-clear');
    const filterBtn = popover.element.querySelector('[data-action="toggle-filter-menu"]');
    const filterPanel = popover.element.querySelector('.mr-node-popover-filter-panel');
    const countEl = popover.element.querySelector('.mr-node-popover-count');
    const getVisibleNames = () => Array.from(
      popover.element.querySelectorAll('.mr-node-popover-model-name'),
    ).map(el => el.textContent);

    assert.equal(globalThis.document.activeElement, searchInput);
    assert.equal(clearBtn.hidden, true);
    assert.equal(filterPanel.hidden, true);
    assert.deepEqual(getVisibleNames(), [
      'z_lora_10.safetensors',
      'a_lora_2.safetensors',
      'm_ckpt.safetensors',
      'b_vae.safetensors',
    ]);

    // Keystrokes inside search input do not bubble out to LiteGraph shortcuts
    let bubbledKeydown = false;
    popover.element.addEventListener('keydown', () => {
      bubbledKeydown = true;
    });
    searchInput.dispatchEvent(new globalThis.KeyboardEvent('keydown', { key: 'Delete', bubbles: true }));
    assert.equal(bubbledKeydown, false);

    // Cycle sort: default -> name-asc -> name-desc -> default
    sortBtn.click();
    assert.equal(sortBtn.dataset.sort, 'name-asc');
    assert.equal(sortBtn.classList.contains('is-active'), true);
    assert.deepEqual(getVisibleNames(), [
      'a_lora_2.safetensors',
      'b_vae.safetensors',
      'm_ckpt.safetensors',
      'z_lora_10.safetensors',
    ]);

    sortBtn.click();
    assert.equal(sortBtn.dataset.sort, 'name-desc');

    // Live filter keeps sort order and updates count badge + clear button
    searchInput.value = 'lora';
    searchInput.dispatchEvent(new globalThis.Event('input', { bubbles: true }));
    assert.equal(clearBtn.hidden, false);
    assert.equal(countEl.textContent, '2/4');
    assert.deepEqual(getVisibleNames(), ['z_lora_10.safetensors', 'a_lora_2.safetensors']);

    // Open collapsible filter panel -> first Escape closes filter panel before clearing search
    filterBtn.click();
    assert.equal(filterPanel.hidden, false);
    assert.equal(filterBtn.getAttribute('aria-expanded'), 'true');
    searchInput.dispatchEvent(new globalThis.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    assert.equal(filterPanel.hidden, true);
    assert.equal(searchInput.value, 'lora');
    assert.equal(NodeModelPopover.activeInstance, popover);

    // Second Escape clears the search query
    searchInput.dispatchEvent(new globalThis.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    assert.equal(NodeModelPopover.activeInstance, popover);
    assert.equal(searchInput.value, '');
    assert.equal(countEl.textContent, '4');

    // Multi-select category filtering inside the opened filter menu
    filterBtn.click();
    const lorasOption = popover.element.querySelector('[data-action="toggle-category"][data-category="loras"]');
    const vaeOption = popover.element.querySelector('[data-action="toggle-category"][data-category="vae"]');
    const ckptOption = popover.element.querySelector('[data-action="toggle-category"][data-category="checkpoints"]');
    const allOption = popover.element.querySelector('[data-action="clear-categories"].mr-node-popover-filter-option');

    lorasOption.click();
    assert.equal(countEl.textContent, '2/4');
    assert.equal(lorasOption.getAttribute('aria-checked'), 'true');
    assert.equal(allOption.getAttribute('aria-checked'), 'false');
    assert.equal(filterBtn.querySelector('.mr-node-popover-filter-badge')?.textContent, '1');

    vaeOption.click();
    assert.equal(countEl.textContent, '3/4');
    assert.equal(filterBtn.querySelector('.mr-node-popover-filter-badge')?.textContent, '2');

    // Selecting the final remaining category normalizes back to "All"
    ckptOption.click();
    assert.equal(countEl.textContent, '4');
    assert.equal(allOption.getAttribute('aria-checked'), 'true');
    assert.equal(filterBtn.querySelector('.mr-node-popover-filter-badge'), null);

    // Status filter narrows to missing only
    const missingChip = popover.element.querySelector('[data-action="filter-status"][data-status="missing"]');
    missingChip.click();
    assert.equal(countEl.textContent, '1/4');
    assert.deepEqual(getVisibleNames(), ['m_ckpt.safetensors']);
    missingChip.click();
    assert.equal(countEl.textContent, '4');

    // Clicking action button on sorted row resolves to the original model reference
    sortBtn.click(); // name-desc -> default
    sortBtn.click(); // default -> name-asc
    const firstRowSearchBtn = popover.element.querySelector('.mr-node-popover-row .mr-action-search');
    firstRowSearchBtn.click();
    assert.equal(shownInResolver.length, 1);
    assert.equal(shownInResolver[0], models[1]);
    assert.equal(NodeModelPopover.activeInstance, null);
    assert.ok(tooltipEvents.hidden > 0);
    assert.ok(tooltipEvents.bound > 1);
  });
});

test('NodeModelPopover expands to full viewport height, persists state, and auto-collapses when filtered list fits', () => {
  withHappyDom(() => {
    const models = Array.from({ length: 20 }, (_, i) => ({
      original_path: `lora_${String(i + 1).padStart(2, '0')}.safetensors`,
      category: 'loras',
      exists: true,
    }));

    const popover = NodeModelPopover.toggle({
      node: { id: 100 },
      models,
      point: { x: 120, y: 380 },
    });

    const expandBtn = popover.element.querySelector('.mr-node-popover-expand-btn');
    const bodyEl = popover.element.querySelector('.mr-node-popover-body');
    const searchInput = popover.element.querySelector('.mr-node-popover-search-input');

    assert.equal(expandBtn.hidden, false);
    assert.equal(popover.isExpanded, false);
    assert.equal(expandBtn.querySelector('.mr-node-popover-expand-label').textContent, 'Show All (20)');
    const initialTop = popover.originalTop;

    // Expand to fill visible viewport, shifting top upward so bottom stays inside margin
    expandBtn.click();
    assert.equal(popover.isExpanded, true);
    assert.equal(expandBtn.querySelector('.mr-node-popover-expand-label').textContent, 'Show Less');
    assert.equal(safeStorage.getItem(NODE_POPOVER_EXPANDED_STORAGE_KEY), '1');
    assert.ok(parseInt(bodyEl.style.maxHeight, 10) > 600);
    assert.ok(parseInt(popover.element.style.top, 10) < initialTop);

    // Filtering down to 2 models auto-hides the expand bar and collapses cleanly
    searchInput.value = 'lora_01';
    searchInput.dispatchEvent(new globalThis.Event('input', { bubbles: true }));
    assert.equal(expandBtn.hidden, true);
    assert.equal(popover.isExpanded, false);

    // Clearing search restores expansion because user preference is still expanded
    searchInput.value = '';
    searchInput.dispatchEvent(new globalThis.Event('input', { bubbles: true }));
    assert.equal(expandBtn.hidden, false);
    assert.equal(popover.isExpanded, true);

    // Opening another long node honors persisted Show All preference
    const secondPopover = NodeModelPopover.toggle({
      node: { id: 101 },
      models,
      point: { x: 120, y: 380 },
    });
    assert.equal(secondPopover.isExpanded, true);

    // Show Less collapses and persists collapsed preference
    secondPopover.element.querySelector('.mr-node-popover-expand-btn').click();
    assert.equal(secondPopover.isExpanded, false);
    assert.equal(safeStorage.getItem(NODE_POPOVER_EXPANDED_STORAGE_KEY), '0');
    assert.equal(parseInt(secondPopover.element.style.top, 10), secondPopover.originalTop);
  }, { innerHeight: 900 });
});

test('NodeModelPopover header logo button opens Model Resolver and closes popover', () => {
  withHappyDom(() => {
    let openCalls = 0;
    const popover = NodeModelPopover.toggle({
      node: { id: 12 },
      models: [{ original_path: 'one.safetensors', category: 'loras', exists: true }],
      handlers: {
        openResolver: () => {
          openCalls += 1;
        },
      },
    });

    assert.equal(popover.element.querySelector('.mr-node-popover-footer'), null);
    const logoBtn = popover.element.querySelector('.mr-node-popover-logo-btn');
    assert.ok(logoBtn);
    assert.equal(logoBtn.dataset.action, 'open-resolver');
    assert.equal(logoBtn.getAttribute('aria-label'), 'Open Model Resolver');

    logoBtn.click();
    assert.equal(openCalls, 1);
    assert.equal(NodeModelPopover.activeInstance, null);
  });
});

test('NodeModelPopover Escape closes immediately when search query is empty', () => {
  withHappyDom(() => {
    const popover = NodeModelPopover.toggle({
      node: { id: 7 },
      models: [{ original_path: 'one.safetensors', category: 'loras', exists: true }],
    });
    assert.equal(NodeModelPopover.activeInstance, popover);
    globalThis.document.dispatchEvent(new globalThis.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    assert.equal(NodeModelPopover.activeInstance, null);
  });
});
