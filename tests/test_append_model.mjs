import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { Window } from 'happy-dom';

import { canCustomNodeAppendCategory } from '../web/resolver/custom_nodes/registry.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoRoot = path.resolve(__dirname, '..');

const queueMethodsSource = fs.readFileSync(
  path.join(repoRoot, 'web', 'resolver', 'actions', 'queue_methods.js'),
  'utf8'
);
const workflowUpdateMethodsSource = fs.readFileSync(
  path.join(repoRoot, 'web', 'resolver', 'shell', 'workflow_update_methods.js'),
  'utf8'
);

function extractMethod(source, methodName) {
  const signatureRegex = new RegExp(`\\n\\s+(async\\s+)?${methodName}\\s*\\(`);
  const match = signatureRegex.exec(source);
  assert.ok(match, `Could not find ${methodName}`);
  const isAsync = Boolean(match[1]);

  const parenStart = source.indexOf('(', match.index);
  let parenDepth = 0;
  let parenEnd = -1;
  for (let i = parenStart; i < source.length; i += 1) {
    const ch = source[i];
    if (ch === '(') parenDepth += 1;
    else if (ch === ')') {
      parenDepth -= 1;
      if (parenDepth === 0) {
        parenEnd = i;
        break;
      }
    }
  }
  assert.ok(parenEnd > parenStart, `Unbalanced parens in ${methodName}`);
  const params = source.slice(parenStart + 1, parenEnd);
  const braceStart = source.indexOf('{', parenEnd);
  let depth = 0;
  for (let i = braceStart; i < source.length; i += 1) {
    const ch = source[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') depth -= 1;
    if (depth === 0) {
      const body = source.slice(braceStart, i + 1);
      return `${isAsync ? 'async ' : ''}function ${methodName}(${params}) ${body}`;
    }
  }
  throw new Error(`Unbalanced braces in ${methodName}`);
}

test('canCustomNodeAppendCategory reports appendable multi-LoRA node types', () => {
  for (const nodeType of [
    'Lora Loader (LoraManager)',
    'LoraLoaderV2',
    'Lora Stacker (LoraManager)',
    'Power Lora Loader (rgthree)',
    'H3VideoLoraStackForImage',
  ]) {
    assert.equal(canCustomNodeAppendCategory(nodeType, 'loras'), true);
    assert.equal(canCustomNodeAppendCategory(nodeType, 'lora'), true);
    assert.equal(canCustomNodeAppendCategory(nodeType, ''), true);
    assert.equal(canCustomNodeAppendCategory(nodeType, 'checkpoints'), false);
  }
  assert.equal(canCustomNodeAppendCategory('LoraLoader', 'loras'), false);
  assert.equal(canCustomNodeAppendCategory('CheckpointLoaderSimple', 'checkpoints'), false);
  assert.equal(canCustomNodeAppendCategory('', 'loras'), false);
});

test('updateSelectedBarForMissing renders Add left of Apply only for appendable nodes', async () => {
  const canAddSelectionToWorkflow = eval(
    `(${extractMethod(queueMethodsSource, 'canAddSelectionToWorkflow')})`
  );
  const updateSelectedBarForMissing = eval(
    `(${extractMethod(queueMethodsSource, 'updateSelectedBarForMissing')})`
  );
  const window = new Window();
  const prevDocument = globalThis.document;
  globalThis.document = window.document;
  const getSvgIcon = () => '<svg></svg>';
  void getSvgIcon;

  try {
    const bar = window.document.createElement('div');
    bar.id = 'selected-bar-dom-1';
    window.document.body.append(bar);

    const calls = [];
    const dialog = {
      pendingIndex: new Map([['key-1', 0]]),
      pendingResolutions: [
        {
          missing_key: 'key-1',
          node_id: 262,
          node_type: 'Lora Loader (LoraManager)',
          category: 'loras',
          resolved_model: { filename: 'added.safetensors', relative_path: 'added.safetensors' },
          node_refs: [
            { node_id: 262, node_type: 'Lora Loader (LoraManager)', category: 'loras' },
          ],
        },
      ],
      getMissingModelKey: () => 'key-1',
      getMissingModelDomKey: () => 'dom-1',
      setContextMenuElement() {},
      getContextMenuAttrs: () => '',
      escapeHtml: v => String(v ?? ''),
      canAddSelectionToWorkflow,
      applyQueuedByKey(key, button, options) {
        calls.push({ key, id: button?.id, options });
      },
    };

    const loraManagerMissing = {
      node_id: 262,
      node_type: 'Lora Loader (LoraManager)',
      category: 'loras',
    };
    updateSelectedBarForMissing.call(dialog, loraManagerMissing);
    const buttons = Array.from(bar.querySelectorAll('.mr-selected-actions button'));
    assert.deepEqual(buttons.map(btn => btn.textContent), ['Add', 'Apply', 'Remove']);
    buttons[0].click();
    assert.deepEqual(calls, [{ key: 'key-1', id: 'selected-add-dom-1', options: { operation: 'add' } }]);

    // Legacy selection without node_refs falls back to missing metadata
    dialog.pendingResolutions = [
      {
        missing_key: 'key-1',
        resolved_model: { filename: 'added.safetensors' },
      },
    ];
    updateSelectedBarForMissing.call(dialog, loraManagerMissing);
    assert.deepEqual(
      Array.from(bar.querySelectorAll('.mr-selected-actions button')).map(btn => btn.textContent),
      ['Add', 'Apply', 'Remove']
    );

    // Non-appendable node omits Add button
    dialog.pendingResolutions = [
      {
        missing_key: 'key-1',
        node_id: 7,
        node_type: 'LoraLoader',
        category: 'loras',
        resolved_model: { filename: 'added.safetensors' },
        node_refs: [{ node_id: 7, node_type: 'LoraLoader', category: 'loras' }],
      },
    ];
    updateSelectedBarForMissing.call(dialog, {
      node_id: 7,
      node_type: 'LoraLoader',
      category: 'loras',
    });
    assert.deepEqual(
      Array.from(bar.querySelectorAll('.mr-selected-actions button')).map(btn => btn.textContent),
      ['Apply', 'Remove']
    );
  } finally {
    globalThis.document = prevDocument;
    await window.happyDOM.close();
  }
});

test('applyQueuedByKey handles add busy state and restores Add on failure', async () => {
  const applyQueuedByKey = eval(`(${extractMethod(queueMethodsSource, 'applyQueuedByKey')})`);
  const window = new Window();
  const button = window.document.createElement('button');
  button.textContent = 'Add';
  window.document.body.append(button);

  const calls = [];
  let finishAdd;
  const dialog = {
    pendingIndex: new Map([['model', 0]]),
    pendingResolutions: [{}],
    async applyPendingResolutionList(list, options) {
      calls.push({ list, options });
      await new Promise(resolve => { finishAdd = resolve; });
      return null;
    },
  };

  try {
    const pending = applyQueuedByKey.call(dialog, 'model', button, { operation: 'add' });
    assert.equal(button.textContent, 'Adding...');
    assert.equal(button.disabled, true);
    assert.equal(button.getAttribute('aria-busy'), 'true');
    finishAdd();
    await pending;
    assert.equal(button.textContent, 'Add');
    assert.equal(button.disabled, false);
    assert.equal(button.hasAttribute('aria-busy'), false);
    assert.deepEqual(calls[0].options, { clearAll: false, operation: 'add' });
  } finally {
    await window.happyDOM.close();
  }
});

test('applyPendingResolutionList add deduplicates node refs, skips unsupported nodes, and preserves missing alias', async () => {
  const expandPendingResolutionsForApply = eval(
    `(${extractMethod(queueMethodsSource, 'expandPendingResolutionsForApply')})`
  );
  const applyPendingResolutionList = eval(
    `(${extractMethod(queueMethodsSource, 'applyPendingResolutionList')})`
  );
  const safeStorage = { getItem: () => 'true' };
  void safeStorage;

  const fetchCalls = [];
  const notifications = [];
  let rememberedCount = 0;
  const dialog = {
    pendingResolutions: [
      {
        missing_key: 'k1',
        node_id: 262,
        widget_index: 2,
        node_type: 'Lora Loader (LoraManager)',
        category: 'loras',
        resolved_path: 'added.safetensors',
        node_refs: [
          {
            node_id: 262,
            widget_index: 2,
            node_type: 'Lora Loader (LoraManager)',
            category: 'loras',
            original_path: 'missing_a',
          },
          {
            node_id: 262,
            widget_index: 2,
            node_type: 'Lora Loader (LoraManager)',
            category: 'loras',
            original_path: 'missing_b',
          },
          {
            node_id: 9,
            widget_index: 0,
            node_type: 'LoraLoader',
            category: 'loras',
            original_path: 'missing_a.safetensors',
          },
        ],
      },
    ],
    expandPendingResolutionsForApply,
    getResolutionQueueKey: item => item.missing_key,
    getMissingModelKey: item => item.missing_key,
    getCurrentWorkflow: () => ({ nodes: [] }),
    async fetchJson(url, init) {
      const body = JSON.parse(init.body);
      fetchCalls.push({ url, body });
      return {
        success: true,
        workflow: { nodes: [] },
        added_count: 1,
        skipped_count: 0,
      };
    },
    async updateWorkflowInComfyUI() {},
    rememberAppliedResolvedSelections() {
      rememberedCount += 1;
    },
    rebuildPendingIndex() {},
    savePendingQueueForActiveWorkflow() {},
    updateApplyPendingButton() {},
    updateQueuePanel() {},
    updateSelectedBarForMissing() {},
    showNotification(message, type) {
      notifications.push({ message, type });
    },
  };

  await applyPendingResolutionList.call(dialog, dialog.pendingResolutions, {
    clearAll: false,
    operation: 'add',
  });

  assert.equal(fetchCalls.length, 1);
  assert.equal(fetchCalls[0].url, '/model_resolver/resolve');
  assert.equal(fetchCalls[0].body.resolutions.length, 1);
  assert.equal(fetchCalls[0].body.resolutions[0].node_id, 262);
  assert.equal(fetchCalls[0].body.resolutions[0].operation, 'add');
  assert.equal(rememberedCount, 0);
  assert.equal(notifications[0].type, 'success');
  assert.match(notifications[0].message, /Added to 1 node \(skipped 1\)/);

  // Returns null with warning when no refs support adding
  fetchCalls.length = 0;
  notifications.length = 0;
  const unsupportedResult = await applyPendingResolutionList.call(
    dialog,
    [
      {
        missing_key: 'k2',
        node_id: 9,
        widget_index: 0,
        node_type: 'LoraLoader',
        category: 'loras',
        resolved_path: 'added.safetensors',
      },
    ],
    { clearAll: false, operation: 'add' }
  );
  assert.equal(unsupportedResult, null);
  assert.equal(fetchCalls.length, 0);
  assert.equal(notifications[0].type, 'warning');
});

test('applyWorkflowResolutionValuesToGraph returns false for add operation so ComfyUI reloads graph', () => {
  const applyWorkflowResolutionValuesToGraph = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'applyWorkflowResolutionValuesToGraph')})`
  );
  const app = { graph: { nodes: [{ id: 262, type: 'Lora Loader (LoraManager)', widgets: [] }] } };
  void app;

  const result = applyWorkflowResolutionValuesToGraph.call(
    {},
    { nodes: [{ id: 262, type: 'Lora Loader (LoraManager)', widgets_values: [null, '', []] }] },
    [{ node_id: 262, widget_index: 2, is_top_level: true, operation: 'add' }]
  );
  assert.equal(result, false);
});
