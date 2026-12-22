import assert from 'node:assert/strict';
import test from 'node:test';
import { Window } from 'happy-dom';

import {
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

function withHappyDom(run) {
  const dom = new Window({ url: 'http://localhost/' });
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
    return run(dom);
  } finally {
    NodeModelPopover.closeActive();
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

test('filterAndSortPopoverModels supports multi-token search, natural sorting, category/status filters, and preserves original index', () => {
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

  const byMissing = filterAndSortPopoverModels(models, { status: 'missing' });
  assert.deepEqual(byMissing.map(item => item.index), [1]);

  const byLocalLoras = filterAndSortPopoverModels(models, { category: 'loras', status: 'local' });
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
  assert.match(html, /aria-label="0 models"/);
  assert.match(html, /No models detected on this node/);
  assert.match(html, /Open Model Resolver/);
});

test('renderNodeModelPopoverHtml hides filter strip for homogeneous local nodes and shows it for mixed nodes', () => {
  const singleCatHtml = renderNodeModelPopoverHtml({
    node: { title: 'Lora Loader (LoraManager)', type: 'LoraLoader' },
    models: [
      { original_path: 'a.safetensors', category: 'loras', exists: true },
      { original_path: 'b.safetensors', category: 'loras', exists: true },
    ],
  });

  assert.doesNotMatch(singleCatHtml, /Lora Loader \(LoraManager\)/);
  assert.doesNotMatch(singleCatHtml, /mr-node-popover-filters/);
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
  assert.match(mixedHtml, /mr-node-popover-filters/);
  assert.match(mixedHtml, /data-action="filter-category" data-category="checkpoints"/);
  assert.match(mixedHtml, /data-action="filter-category" data-category="loras"/);
  assert.match(mixedHtml, /data-action="filter-category" data-category="vae"/);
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
  assert.match(mixedHtml, /data-action="open-resolver"/);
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

test('NodeModelPopover live search, sorting, filtering, Escape handling, and row actions work end-to-end', () => {
  withHappyDom(() => {
    const models = [
      { original_path: 'z_lora_10.safetensors', category: 'loras', exists: true },
      { original_path: 'a_lora_2.safetensors', category: 'loras', exists: true },
      { original_path: 'm_ckpt.safetensors', category: 'checkpoints', exists: false },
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
    const countEl = popover.element.querySelector('.mr-node-popover-count');
    const getVisibleNames = () => Array.from(
      popover.element.querySelectorAll('.mr-node-popover-model-name'),
    ).map(el => el.textContent);

    assert.equal(globalThis.document.activeElement, searchInput);
    assert.equal(clearBtn.hidden, true);
    assert.deepEqual(getVisibleNames(), ['z_lora_10.safetensors', 'a_lora_2.safetensors', 'm_ckpt.safetensors']);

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
    assert.deepEqual(getVisibleNames(), ['a_lora_2.safetensors', 'm_ckpt.safetensors', 'z_lora_10.safetensors']);

    sortBtn.click();
    assert.equal(sortBtn.dataset.sort, 'name-desc');
    assert.deepEqual(getVisibleNames(), ['z_lora_10.safetensors', 'm_ckpt.safetensors', 'a_lora_2.safetensors']);

    // Live filter keeps sort order and updates count badge + clear button
    searchInput.value = 'lora';
    searchInput.dispatchEvent(new globalThis.Event('input', { bubbles: true }));
    assert.equal(clearBtn.hidden, false);
    assert.equal(countEl.textContent, '2/3');
    assert.deepEqual(getVisibleNames(), ['z_lora_10.safetensors', 'a_lora_2.safetensors']);

    // Empty search result shows Clear filters button
    searchInput.value = 'nonexistent';
    searchInput.dispatchEvent(new globalThis.Event('input', { bubbles: true }));
    assert.equal(countEl.textContent, '0/3');
    assert.ok(popover.element.querySelector('[data-action="clear-filters"]'));

    // First Escape while search has text clears the query instead of closing the popover
    searchInput.dispatchEvent(new globalThis.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    assert.equal(NodeModelPopover.activeInstance, popover);
    assert.equal(searchInput.value, '');
    assert.equal(countEl.textContent, '3');

    // Category filter toggles on and back off
    const lorasChip = popover.element.querySelector('[data-action="filter-category"][data-category="loras"]');
    lorasChip.click();
    assert.equal(countEl.textContent, '2/3');
    assert.equal(lorasChip.classList.contains('is-active'), true);
    lorasChip.click();
    assert.equal(countEl.textContent, '3');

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
