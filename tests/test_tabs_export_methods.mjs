import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Window } from 'happy-dom';
import { escapeHtml, safeStorage } from '../web/resolver/utils/html_utils.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const exportMethodsFile = path.resolve(__dirname, '../web/resolver/views/tabs_export_methods.js');
const workflowStateMethodsFile = path.resolve(__dirname, '../web/resolver/shell/workflow_state_methods.js');

// Load tabsExportMethods with mocked app and api
globalThis.__mockApp = globalThis.__mockApp || {};
const exportSource = fs.readFileSync(exportMethodsFile, 'utf8')
    .replace(/import\s+\{\s*escapeHtml,\s*safeStorage\s*\}\s+from\s+["'][^"']+["'];?/, '')
    .replace(/import\s+\{\s*app\s*\}\s+from\s+["'][^"']+["'];?/, 'const app = globalThis.__mockApp;')
    .replace(/import\s+\{\s*api\s*\}\s+from\s+["'][^"']+["'];?/, 'const api = globalThis.__mockApi || {};')
    .replace(/export\s+const\s+tabsExportMethods\s*=/, 'const tabsExportMethods =');

const moduleFn = new Function('escapeHtml', 'safeStorage', `${exportSource}; return tabsExportMethods;`);
const tabsExportMethods = moduleFn(escapeHtml, safeStorage);

// Load workflowStateMethods with mocked app and log
const workflowStateSource = fs.readFileSync(workflowStateMethodsFile, 'utf8')
    .replace(/import\s+\{\s*app\s*\}\s+from\s+["'][^"']+["'];?/, 'const app = globalThis.__mockApp || {};')
    .replace(/import\s+\{\s*createModuleLogger\s*\}\s+from\s+["'][^"']+["'];?/, 'const createModuleLogger = () => ({ debug: () => {}, info: () => {}, warn: () => {}, error: () => {} });')
    .replace(/export\s+const\s+workflowStateMethods\s*=/, 'const workflowStateMethods =');

const wfModuleFn = new Function(`${workflowStateSource}; return workflowStateMethods;`);
const workflowStateMethods = wfModuleFn();

function setupDom() {
    const window = new Window();
    globalThis.window = window;
    globalThis.document = window.document;
    return window;
}

test('formatExportFilename handles short and long filenames', () => {
    const short = tabsExportMethods.formatExportFilename('sub/folder/model.safetensors');
    assert.equal(short.display, 'sub/folder/model.safetensors');
    assert.equal(short.full, 'sub/folder/model.safetensors');

    const long = tabsExportMethods.formatExportFilename('very/deeply/nested/path/to/some/excessively_long_model_name_that_exceeds_sixty_characters_in_total.safetensors', 40);
    assert.ok(long.display.startsWith('...') || long.display.endsWith('...'));
    assert.equal(long.full, 'very/deeply/nested/path/to/some/excessively_long_model_name_that_exceeds_sixty_characters_in_total.safetensors');
});

test('workflowStateMethods.getWorkflowKey generates a key for a workflow', () => {
    const ctx = {
        ...workflowStateMethods,
        activeWorkflowRouteKey: 'route-1',
        activeWorkflowSignature: 'sig-default',
        getActiveWorkflowRouteKey() {
            return 'route-1';
        },
        getWorkflowSignature(wf) {
            return JSON.stringify(wf);
        }
    };

    const key = ctx.getWorkflowKey({ test: 123 });
    assert.equal(key, 'route-1\n{"test":123}');

    const fallbackKey = ctx.getWorkflowKey(null);
    assert.equal(fallbackKey, 'route-1\nsig-default');
});

test('loadExportTab handles missing workflow gracefully', async () => {
    setupDom();
    const content = document.createElement('div');
    const dialog = {
        ...tabsExportMethods,
        contentElement: content,
        getCurrentWorkflow: () => null,
    };

    await dialog.loadExportTab(null);
    assert.ok(content.innerHTML.includes('No workflow loaded'));
});

test('loadExportTab loads from cached loaded models without getWorkflowKey error', async () => {
    setupDom();
    const content = document.createElement('div');
    const workflow = { nodes: [{ id: 1 }] };

    const dialog = {
        ...tabsExportMethods,
        ...workflowStateMethods,
        contentElement: content,
        activeTab: 'export',
        activeWorkflowRouteKey: 'main-route',
        activeWorkflowSignature: 'sig-test',
        getCurrentWorkflow: () => workflow,
        getWorkflowSignature: () => 'sig-test',
        getActiveWorkflowRouteKey: () => 'main-route',
        missingModels: [
            { original_path: 'missing_model.safetensors', category: 'checkpoints' }
        ],
        workflowLoadedModelCaches: new Map([
            ['main-route\nsig-test', {
                signature: 'sig-test',
                data: {
                    loaded_models: [
                        {
                            name: 'loaded_lora.safetensors',
                            original_path: 'loaded_lora.safetensors',
                            category: 'loras',
                            resolved_path: 'E:/models/loras/loaded_lora.safetensors'
                        }
                    ],
                    total: 1
                }
            }]
        ]),
        fetchJson: async () => ({ links: [] }),
    };

    await dialog.loadExportTab(workflow);

    assert.ok(content.querySelector('.mr-export-list'), 'Should render export list');
    const names = Array.from(content.querySelectorAll('.mr-export-name')).map(el => el.textContent);
    assert.ok(names.includes('missing_model.safetensors'), 'Includes missing model');
    assert.ok(names.includes('loaded_lora.safetensors'), 'Includes loaded model from cache');

    const hashButtons = content.querySelectorAll('[data-export-hash]');
    assert.equal(hashButtons.length, 1, 'Only model with resolved/full path gets Find by hash button');
});

test('loadExportTab fetches /model_resolver/loaded when cache is empty', async () => {
    setupDom();
    const content = document.createElement('div');
    const workflow = { nodes: [{ id: 2 }] };

    let fetchedEndpoint = null;
    const dialog = {
        ...tabsExportMethods,
        ...workflowStateMethods,
        contentElement: content,
        activeTab: 'export',
        activeWorkflowRouteKey: 'main-route',
        activeWorkflowSignature: 'sig-2',
        getCurrentWorkflow: () => workflow,
        getWorkflowSignature: () => 'sig-2',
        getActiveWorkflowRouteKey: () => 'main-route',
        missingModels: [],
        workflowLoadedModelCaches: new Map(),
        cachedLoadedModelsData: null,
        fetchJson: async (endpoint) => {
            fetchedEndpoint = endpoint;
            if (endpoint === '/model_resolver/loaded') {
                return {
                    loaded_models: [
                        {
                            original_path: 'auto_scanned.safetensors',
                            category: 'diffusion_models',
                            resolved_path: 'E:/models/diffusion_models/auto_scanned.safetensors'
                        }
                    ],
                    total: 1
                };
            }
            if (endpoint === '/model_resolver/export/lookup') {
                return {
                    links: [
                        { url: 'https://huggingface.co/example/model', source: 'huggingface' }
                    ]
                };
            }
            return {};
        },
    };

    await dialog.loadExportTab(workflow);

    assert.ok(fetchedEndpoint, 'Should have called fetchJson');
    assert.equal(dialog.cachedLoadedModelsData?.total, 1, 'Caches fetched loaded models');
    const names = Array.from(content.querySelectorAll('.mr-export-name')).map(el => el.textContent);
    assert.ok(names.includes('auto_scanned.safetensors'), 'Renders auto-scanned loaded model');
});

test('loadExportTab sends full_path and embedded workflow hash to /model_resolver/export/lookup', async () => {
    setupDom();
    const content = document.createElement('div');
    document.body.appendChild(content);
    const workflow = {
        nodes: [{ id: 3 }],
        extra: {
            model_resolver_hashes: {
                models: [
                    {
                        path: 'sub/model_a.safetensors',
                        filename: 'model_a.safetensors',
                        sha256: 'd'.repeat(64)
                    }
                ]
            }
        }
    };

    let lookupPayload = null;
    const dialog = {
        ...tabsExportMethods,
        ...workflowStateMethods,
        contentElement: content,
        activeTab: 'export',
        activeWorkflowRouteKey: 'main-route',
        activeWorkflowSignature: 'sig-3',
        getCurrentWorkflow: () => workflow,
        getWorkflowSignature: () => 'sig-3',
        getActiveWorkflowRouteKey: () => 'main-route',
        missingModels: [],
        workflowLoadedModelCaches: new Map([
            ['main-route\nsig-3', {
                signature: 'sig-3',
                data: {
                    loaded_models: [
                        {
                            original_path: 'sub/model_a.safetensors',
                            category: 'checkpoints',
                            resolved_path: 'E:/models/checkpoints/sub/model_a.safetensors'
                        }
                    ],
                    total: 1
                }
            }]
        ]),
        fetchJson: async (endpoint, options) => {
            if (endpoint === '/model_resolver/export/lookup') {
                lookupPayload = JSON.parse(options.body);
                return {
                    links: [
                        {
                            url: 'https://civitai.com/api/download/models/42',
                            source: 'civitai',
                            url_source: 'civitai_metadata',
                            match_type: 'metadata'
                        }
                    ]
                };
            }
            return {};
        },
    };

    await dialog.loadExportTab(workflow);

    assert.equal(lookupPayload?.models?.[0]?.full_path, 'E:/models/checkpoints/sub/model_a.safetensors');
    assert.equal(lookupPayload?.models?.[0]?.sha256, 'd'.repeat(64));
    assert.equal(content.querySelector('[data-export-source="0"]')?.textContent, 'CivitAI · saved metadata');
});

test('applyExport removes stale node.properties.models entries for active nodes', async () => {
    setupDom();
    const liveNode = {
        id: 11,
        properties: {
            models: [
                { name: 'stale_model.safetensors', url: 'https://example.com/stale', directory: 'checkpoints' },
                { name: 'active_model.safetensors', url: 'https://example.com/old', directory: 'checkpoints' }
            ]
        }
    };
    globalThis.__mockApp.graph = {
        _nodes: [liveNode],
        getNodeById: (id) => (id === 11 ? liveNode : null),
        beforeChange() {},
        afterChange() {},
        setDirtyCanvas() {}
    };

    const dialog = {
        ...tabsExportMethods,
        showNotification() {}
    };

    await dialog.applyExport(
        [
            {
                name: 'active_model.safetensors',
                directory: 'checkpoints',
                url: 'https://huggingface.co/org/repo/resolve/main/active_model.safetensors',
                entry: { all_node_refs: [{ node_id: 11, is_top_level: true }] }
            }
        ],
        { note: false, properties: true, node: false }
    );

    assert.deepEqual(liveNode.properties.models, [
        {
            name: 'active_model.safetensors',
            url: 'https://huggingface.co/org/repo/resolve/main/active_model.safetensors',
            directory: 'checkpoints'
        }
    ]);
    delete globalThis.__mockApp.graph;
});
