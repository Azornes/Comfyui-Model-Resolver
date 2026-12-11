import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  getCustomNodeModelAdapter,
  getCustomNodeModelCategory,
  getCustomNodeModelEntries,
  getCustomNodeModelListSignature,
  getCustomNodeModelStrengthSignature,
  isCustomNodeModelWidget,
} from '../web/resolver/custom_nodes/registry.js';
import { getMissingModelsForNode } from '../web/resolver/node_context_menu.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoRoot = path.resolve(__dirname, '..');

function extractMethod(source, methodName, paramsPattern = '[^)]*') {
  const signatureRegex = new RegExp(`\\n\\s+(async\\s+)?${methodName}\\s*\\(${paramsPattern}\\)\\s*\\{`);
  const match = signatureRegex.exec(source);
  assert.ok(match, `Could not find ${methodName}`);
  const isAsync = Boolean(match[1]);

  const parenStart = source.indexOf('(', match.index);
  const parenEnd = source.indexOf(')', parenStart);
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

test('custom node registry exposes normalized H3 Image LoRA Stack entries', () => {
  const node = {
    comfyClass: 'H3VideoLoraStackForImage',
    widgets: [
      {
        name: 'loras',
        value: JSON.stringify([
          { enabled: true, name: 'H3/style.safetensors', strength: 0.8 },
          { enabled: false, name: 'H3/off.safetensors', strength: 1.0 },
          { enabled: true, name: 'H3/zero.safetensors', strength: 0 },
          { enabled: true, name: 'None', strength: 1.0 },
          { enabled: 0, name: 'H3/num_off.safetensors', strength: 0.9 },
          { enabled: 'false', name: 'H3/str_off.safetensors', strength: 0.7 },
        ]),
      },
      { name: 'h3_lora_rows', value: null },
    ],
  };

  const adapter = getCustomNodeModelAdapter(node);
  assert.equal(adapter?.id, 'h3-lora-stack');
  assert.equal(getCustomNodeModelCategory('H3VideoLoraStackForImage'), 'loras');
  assert.equal(isCustomNodeModelWidget(node, 'loras'), true);
  assert.equal(isCustomNodeModelWidget(node, 'h3_lora_rows'), false);

  assert.deepEqual(getCustomNodeModelEntries(node), [
    { identity: 'H3/style.safetensors', active: true, strength: 0.8 },
    { identity: 'H3/off.safetensors', active: false, strength: 1.0 },
    { identity: 'H3/zero.safetensors', active: false, strength: 0 },
    { identity: 'H3/num_off.safetensors', active: false, strength: 0.9 },
    { identity: 'H3/str_off.safetensors', active: false, strength: 0.7 },
  ]);
});

test('H3 Image LoRA Stack adapter observes setDirtyCanvas mutations for list vs strength changes', async () => {
  const calls = [];
  const lorasWidget = {
    name: 'loras',
    value: JSON.stringify([{ enabled: true, name: 'H3/a.safetensors', strength: 1.0 }]),
  };
  const node = {
    comfyClass: 'H3VideoLoraStackForImage',
    widgets: [lorasWidget],
    setDirtyCanvas(foreground, background) {
      calls.push(['dirty', foreground, background]);
    },
  };

  let sig = getCustomNodeModelListSignature(node);
  let strengthSig = getCustomNodeModelStrengthSignature(node);

  const adapter = getCustomNodeModelAdapter(node);
  adapter.observe(node, () => {
    const nextSig = getCustomNodeModelListSignature(node);
    const nextStrengthSig = getCustomNodeModelStrengthSignature(node);
    if (nextSig !== sig) {
      calls.push(['refresh']);
    } else if (nextStrengthSig !== strengthSig) {
      calls.push(['strength-only']);
    }
    sig = nextSig;
    strengthSig = nextStrengthSig;
  });

  // Strength change only
  lorasWidget.value = JSON.stringify([{ enabled: true, name: 'H3/a.safetensors', strength: 0.5 }]);
  node.setDirtyCanvas(true, true);
  await Promise.resolve();
  assert.deepEqual(calls, [['dirty', true, true], ['strength-only']]);

  // Adding a LoRA triggers full refresh
  lorasWidget.value = JSON.stringify([
    { enabled: true, name: 'H3/a.safetensors', strength: 0.5 },
    { enabled: true, name: 'H3/b.safetensors', strength: 1.0 },
  ]);
  node.setDirtyCanvas(true, true);
  await Promise.resolve();
  assert.deepEqual(calls, [
    ['dirty', true, true],
    ['strength-only'],
    ['dirty', true, true],
    ['refresh'],
  ]);
});

test('updateWorkflowInComfyUI falls back to graph.configure for H3VideoLoraStackForImage', async () => {
  const workflowUpdateMethodsSource = fs.readFileSync(
    path.join(repoRoot, 'web', 'resolver', 'shell', 'workflow_update_methods.js'),
    'utf8'
  );
  const cloneWorkflowWidgetValue = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'cloneWorkflowWidgetValue')})`
  );
  const findWorkflowNodeForResolution = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'findWorkflowNodeForResolution')})`
  );
  const applyWorkflowResolutionValuesToGraph = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'applyWorkflowResolutionValuesToGraph')})`
  );
  const isWorkflowRefreshSuppressed = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'isWorkflowRefreshSuppressed')})`
  );
  const runWithWorkflowRefreshSuppressed = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'runWithWorkflowRefreshSuppressed')})`
  );
  const updateWorkflowInComfyUI = eval(
    `(${extractMethod(workflowUpdateMethodsSource, 'updateWorkflowInComfyUI')})`
  );

  const previousApp = globalThis.app;
  const calls = [];
  const graphNode = {
    id: 29,
    type: 'H3VideoLoraStackForImage',
    widgets: [{ name: 'loras', value: '[{"enabled":true,"name":"old.safetensors","strength":1}]' }],
    widgets_values: ['[{"enabled":true,"name":"old.safetensors","strength":1}]'],
  };
  globalThis.app = {
    graph: {
      nodes: [graphNode],
      getNodeById: id => (String(id) === '29' ? graphNode : null),
      configure: wf => calls.push(['configure', wf.nodes[0].widgets_values[0]]),
    },
  };
  const dialog = {
    cloneWorkflowWidgetValue,
    findWorkflowNodeForResolution,
    applyWorkflowResolutionValuesToGraph,
    isWorkflowRefreshSuppressed,
    runWithWorkflowRefreshSuppressed,
  };
  const workflow = {
    nodes: [{
      id: 29,
      type: 'H3VideoLoraStackForImage',
      widgets_values: ['[{"enabled":true,"name":"new.safetensors","strength":1}]'],
    }],
  };
  const resolutions = [{
    node_id: 29,
    widget_index: 0,
    is_top_level: true,
    custom_node_adapter: 'h3-lora-stack',
  }];

  try {
    const updated = await updateWorkflowInComfyUI.call(dialog, workflow, resolutions);
    assert.equal(updated, true);
    assert.deepEqual(calls, [
      ['configure', '[{"enabled":true,"name":"new.safetensors","strength":1}]'],
    ]);
  } finally {
    if (previousApp === undefined) {
      delete globalThis.app;
    } else {
      globalThis.app = previousApp;
    }
  }
});

test('getMissingModelsForNode finds missing LoRA references on H3VideoLoraStackForImage', () => {
  const data = {
    missing_models: [
      {
        node_id: 29,
        node_type: 'H3VideoLoraStackForImage',
        widget_index: 0,
        widget_name: 'loras',
        category: 'loras',
        original_path: 'MysticXXX_MMH3-V5-ref2va.safetensors',
        is_top_level: true,
        all_node_refs: [
          {
            node_id: 29,
            node_type: 'H3VideoLoraStackForImage',
            widget_index: 0,
            widget_name: 'loras',
            category: 'loras',
            original_path: 'MysticXXX_MMH3-V5-ref2va.safetensors',
            is_top_level: true,
          },
        ],
      },
    ],
  };

  const missing = getMissingModelsForNode(data, 29, { is_top_level: true });
  assert.equal(missing.length, 1);
  assert.equal(missing[0].original_path, 'MysticXXX_MMH3-V5-ref2va.safetensors');
  assert.equal(missing[0].resolution_pending, true);
});
