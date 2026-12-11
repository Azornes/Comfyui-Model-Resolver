import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoRoot = path.resolve(__dirname, '..');

function extractMethod(source, methodName) {
  const marker = `\n    ${methodName}(`;
  const startIdx = source.indexOf(marker);
  assert.notEqual(startIdx, -1, `Could not find ${methodName} in source`);
  const start = startIdx + 5;
  const sigEnd = source.indexOf(') {', start);
  assert.notEqual(sigEnd, -1, `Could not find signature end for ${methodName}`);
  const braceStart = sigEnd + 2;
  let depth = 0;
  for (let i = braceStart; i < source.length; i += 1) {
    if (source[i] === '{') depth += 1;
    else if (source[i] === '}') {
      depth -= 1;
      if (depth === 0) {
        return `function ${source.slice(start, i + 1)}`;
      }
    }
  }
  throw new Error(`Unclosed method body for ${methodName}`);
}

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
const findGraphWidgetForResolution = eval(
  `(${extractMethod(workflowUpdateMethodsSource, 'findGraphWidgetForResolution')})`
);
const applyWorkflowResolutionValuesToGraph = eval(
  `(${extractMethod(workflowUpdateMethodsSource, 'applyWorkflowResolutionValuesToGraph')})`
);

test('applyWorkflowResolutionValuesToGraph updates ALL duplicate missing slots on a TripleCLIPLoader node', () => {
  const previousApp = globalThis.app;
  const graphNode = {
    id: 2,
    type: 'TripleCLIPLoader',
    widgets: [
      { name: 'clip_name1', value: 't5xxl_fp8_e4m3fn.safetensors' },
      { name: 'clip_name2', value: 'OldFolder/shared_clip.safetensors' },
      { name: 'clip_name3', value: 'OldFolder/shared_clip.safetensors' },
    ],
    widgets_values: [
      't5xxl_fp8_e4m3fn.safetensors',
      'OldFolder/shared_clip.safetensors',
      'OldFolder/shared_clip.safetensors',
    ],
  };

  globalThis.app = {
    graph: {
      nodes: [graphNode],
      getNodeById: (id) => (String(id) === '2' ? graphNode : null),
    },
  };

  const dialog = {
    cloneWorkflowWidgetValue,
    findWorkflowNodeForResolution,
    findGraphWidgetForResolution,
    applyWorkflowResolutionValuesToGraph,
  };

  const workflow = {
    nodes: [
      {
        id: 2,
        type: 'TripleCLIPLoader',
        widgets_values: [
          't5xxl_fp8_e4m3fn.safetensors',
          'shared_clip.safetensors',
          'shared_clip.safetensors',
        ],
      },
    ],
  };

  const resolutions = [
    {
      node_id: 2,
      widget_index: 1,
      is_top_level: true,
      original_path: 'OldFolder/shared_clip.safetensors',
    },
    {
      node_id: 2,
      widget_index: 2,
      is_top_level: true,
      original_path: 'OldFolder/shared_clip.safetensors',
    },
  ];

  try {
    const applied = dialog.applyWorkflowResolutionValuesToGraph(workflow, resolutions);
    assert.equal(applied, true);
    assert.equal(graphNode.widgets[0].value, 't5xxl_fp8_e4m3fn.safetensors');
    assert.equal(graphNode.widgets[1].value, 'shared_clip.safetensors');
    assert.equal(graphNode.widgets[2].value, 'shared_clip.safetensors');
  } finally {
    globalThis.app = previousApp;
  }
});

test('applyWorkflowResolutionValuesToGraph updates duplicate rgthree dictionary slots even with non-serialized header widgets', () => {
  const previousApp = globalThis.app;
  const graphNode = {
    id: 7,
    type: 'Power Lora Loader (rgthree)',
    widgets: [
      { name: 'header', type: 'button', options: { serialize: false }, value: null },
      { name: 'lora_1', value: { on: true, lora: 'Missing/dup.safetensors', strength: 0.7 } },
      { name: 'lora_2', value: { on: true, lora: 'Missing/dup.safetensors', strength: 0.5 } },
    ],
    widgets_values: [
      {},
      { on: true, lora: 'Missing/dup.safetensors', strength: 0.7 },
      { on: true, lora: 'Missing/dup.safetensors', strength: 0.5 },
    ],
  };

  globalThis.app = {
    graph: {
      nodes: [graphNode],
      getNodeById: (id) => (String(id) === '7' ? graphNode : null),
    },
  };

  const dialog = {
    cloneWorkflowWidgetValue,
    findWorkflowNodeForResolution,
    findGraphWidgetForResolution,
    applyWorkflowResolutionValuesToGraph,
  };

  const workflow = {
    nodes: [
      {
        id: 7,
        type: 'Power Lora Loader (rgthree)',
        widgets_values: [
          {},
          { on: true, lora: 'Resolved/dup.safetensors', strength: 0.7 },
          { on: true, lora: 'Resolved/dup.safetensors', strength: 0.5 },
        ],
      },
    ],
  };

  const resolutions = [
    {
      node_id: 7,
      widget_index: 1,
      is_top_level: true,
      nested_key: 'lora',
      original_path: 'Missing/dup.safetensors',
    },
    {
      node_id: 7,
      widget_index: 2,
      is_top_level: true,
      nested_key: 'lora',
      original_path: 'Missing/dup.safetensors',
    },
  ];

  try {
    const applied = dialog.applyWorkflowResolutionValuesToGraph(workflow, resolutions);
    assert.equal(applied, true);
    assert.equal(graphNode.widgets[1].value.lora, 'Resolved/dup.safetensors');
    assert.equal(graphNode.widgets[2].value.lora, 'Resolved/dup.safetensors');
  } finally {
    globalThis.app = previousApp;
  }
});
