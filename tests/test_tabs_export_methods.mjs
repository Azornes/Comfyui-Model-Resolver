import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Window } from 'happy-dom';
import { copyTextToClipboard, escapeHtml, safeStorage } from '../web/resolver/utils/html_utils.js';
import { getSvgIcon } from '../web/utils/icon_utils.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const exportMethodsFile = path.resolve(__dirname, '../web/resolver/views/tabs_export_methods.js');
const workflowStateMethodsFile = path.resolve(__dirname, '../web/resolver/shell/workflow_state_methods.js');

// Load tabsExportMethods with mocked app and api
globalThis.__mockApp = globalThis.__mockApp || {};
const exportSource = fs.readFileSync(exportMethodsFile, 'utf8')
    .replace(/import\s+\{\s*copyTextToClipboard,\s*escapeHtml,\s*safeStorage\s*\}\s+from\s+["'][^"']+["'];?/, '')
    .replace(/import\s+\{\s*getSvgIcon\s*\}\s+from\s+["'][^"']+["'];?/, '')
    .replace(/import\s+\{\s*app\s*\}\s+from\s+["'][^"']+["'];?/, 'const app = globalThis.__mockApp;')
    .replace(/import\s+\{\s*api\s*\}\s+from\s+["'][^"']+["'];?/, 'const api = globalThis.__mockApi || {};')
    .replace(/export\s+const\s+tabsExportMethods\s*=/, 'const tabsExportMethods =');

const moduleFn = new Function('copyTextToClipboard', 'escapeHtml', 'safeStorage', 'getSvgIcon', `${exportSource}; return tabsExportMethods;`);
const tabsExportMethods = moduleFn(copyTextToClipboard, escapeHtml, safeStorage, getSvgIcon);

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

test('loadExportTab groups models by category, splits subpath, and filters missing links', async () => {
    setupDom();
    const content = document.createElement('div');
    document.body.appendChild(content);
    const workflow = { nodes: [{ id: 4 }] };

    const dialog = {
        ...tabsExportMethods,
        ...workflowStateMethods,
        contentElement: content,
        activeTab: 'export',
        activeWorkflowRouteKey: 'main-route',
        activeWorkflowSignature: 'sig-grouped',
        getCurrentWorkflow: () => workflow,
        getWorkflowSignature: () => 'sig-grouped',
        getActiveWorkflowRouteKey: () => 'main-route',
        missingModels: [
            { original_path: 'MINIMAXH3/concept/HMNSFW-AIO-V2.5.safetensors', category: 'loras' }
        ],
        workflowLoadedModelCaches: new Map([
            ['main-route\nsig-grouped', {
                signature: 'sig-grouped',
                data: {
                    loaded_models: [
                        {
                            original_path: 'MINIMAXH3/minimax_vae.safetensors',
                            category: 'vae',
                            resolved_path: 'E:/models/vae/MINIMAXH3/minimax_vae.safetensors'
                        }
                    ],
                    total: 1
                }
            }]
        ]),
        fetchJson: async (endpoint) => {
            if (endpoint === '/model_resolver/export/lookup') {
                return {
                    links: [
                        null,
                        { url: 'https://huggingface.co/Comfy-Org/MiniMax/resolve/main/minimax_vae.safetensors', source: 'workflow' }
                    ]
                };
            }
            return {};
        },
    };

    await dialog.loadExportTab(workflow);

    const groups = Array.from(content.querySelectorAll('[data-export-group]')).map(el => el.dataset.exportGroup);
    assert.deepEqual(groups, ['loras', 'vae']);

    const names = Array.from(content.querySelectorAll('.mr-export-name')).map(el => el.textContent);
    assert.deepEqual(names, ['HMNSFW-AIO-V2.5.safetensors', 'minimax_vae.safetensors']);

    const subpaths = Array.from(content.querySelectorAll('.mr-export-subpath')).map(el => el.textContent);
    assert.deepEqual(subpaths, ['MINIMAXH3/concept/', 'MINIMAXH3/']);

    assert.equal(content.querySelector('[data-export-count-all]')?.textContent, '2');
    assert.equal(content.querySelector('[data-export-count-missing]')?.textContent, '1');
    assert.equal(content.querySelector('[data-export-open="0"]')?.disabled, true);
    assert.equal(content.querySelector('[data-export-open="1"]')?.disabled, false);

    // Filter to missing links only
    content.querySelector('[data-export-filter="missing"]')?.click();
    assert.equal(content.querySelector('[data-export-row="0"]')?.style.display, '');
    assert.equal(content.querySelector('[data-export-row="1"]')?.style.display, 'none');
    assert.equal(content.querySelector('[data-export-group="vae"]')?.style.display, 'none');
});

test('loadExportTab extracts full_path from exact missing matches and deduplicates stale missing entries', async () => {
    setupDom();
    const content = document.createElement('div');
    document.body.appendChild(content);
    const workflow = { nodes: [{ id: 10 }, { id: 11 }] };

    const dialog = {
        ...tabsExportMethods,
        ...workflowStateMethods,
        contentElement: content,
        activeTab: 'export',
        activeWorkflowRouteKey: 'main-route',
        activeWorkflowSignature: 'sig-dedup',
        getCurrentWorkflow: () => workflow,
        getWorkflowSignature: () => 'sig-dedup',
        getActiveWorkflowRouteKey: () => 'main-route',
        missingModels: [
            {
                original_path: 'minimax_h3_image_vae_fp16.safetensors',
                category: 'vae',
                node_id: 10,
                widget_index: 0,
                matches: [
                    {
                        confidence: 100,
                        match_type: 'exact',
                        model: { path: 'E:/models/vae/MINIMAXH3/minimax_h3_image_vae_fp16.safetensors' }
                    }
                ]
            },
            {
                original_path: 'installed_via_match.safetensors',
                category: 'loras',
                node_id: 11,
                widget_index: 0,
                matches: [
                    {
                        confidence: 100,
                        match_type: 'exact',
                        model: { path: 'E:/models/loras/installed_via_match.safetensors' }
                    }
                ]
            }
        ],
        workflowLoadedModelCaches: new Map([
            ['main-route\nsig-dedup', {
                signature: 'sig-dedup',
                data: {
                    loaded_models: [
                        {
                            original_path: 'MINIMAXH3/minimax_h3_image_vae_fp16.safetensors',
                            category: 'vae',
                            node_id: 10,
                            widget_index: 0,
                            resolved_path: 'E:/models/vae/MINIMAXH3/minimax_h3_image_vae_fp16.safetensors'
                        }
                    ],
                    total: 1
                }
            }]
        ]),
        fetchJson: async () => ({ links: [] }),
    };

    await dialog.loadExportTab(workflow);

    const names = Array.from(content.querySelectorAll('.mr-export-name')).map(el => el.textContent);
    assert.deepEqual(names, ['installed_via_match.safetensors', 'minimax_h3_image_vae_fp16.safetensors']);
    assert.equal(content.querySelectorAll('[data-export-hash]').length, 2, 'Both models have resolved disk paths for Find by hash');
    assert.equal(content.querySelectorAll('.mr-export-meta-pill').length, 0, 'Neither entry should show Not on disk or duplicate 2 nodes');
});

test('loadExportTab merges duplicate files sharing full_path and offers selectable alternative source chips', async () => {
    setupDom();
    const content = document.createElement('div');
    document.body.appendChild(content);
    const workflow = { nodes: [{ id: 20 }, { id: 21 }] };

    const dialog = {
        ...tabsExportMethods,
        ...workflowStateMethods,
        contentElement: content,
        activeTab: 'export',
        activeWorkflowRouteKey: 'main-route',
        activeWorkflowSignature: 'sig-alts',
        getCurrentWorkflow: () => workflow,
        getWorkflowSignature: () => 'sig-alts',
        getActiveWorkflowRouteKey: () => 'main-route',
        missingModels: [],
        workflowLoadedModelCaches: new Map([
            ['main-route\nsig-alts', {
                signature: 'sig-alts',
                data: {
                    loaded_models: [
                        {
                            original_path: 'minimax_h3_image_pruned_int8_convrot.safetensors',
                            category: 'diffusion_models',
                            node_id: 20,
                            resolved_path: 'E:/models/diffusion_models/MINIMAXH3/minimax_h3_image_pruned_int8_convrot.safetensors',
                            download_url: 'https://huggingface.co/wangpj/H3-image-comfy/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors',
                            source: 'civarchive',
                            url_source: 'civarchive_metadata'
                        },
                        {
                            original_path: 'MINIMAXH3/minimax_h3_image_pruned_int8_convrot.safetensors',
                            category: 'diffusion_models',
                            node_id: 21,
                            resolved_path: 'E:/models/diffusion_models/MINIMAXH3/minimax_h3_image_pruned_int8_convrot.safetensors',
                            workflow_url: 'https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors'
                        }
                    ],
                    total: 2
                }
            }]
        ]),
        fetchJson: async (endpoint) => {
            if (endpoint === '/model_resolver/export/lookup') {
                return {
                    links: [
                        {
                            url: 'https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors',
                            source: 'workflow',
                            url_source: 'workflow',
                            match_type: 'exact',
                            alternatives: [
                                {
                                    url: 'https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors',
                                    source: 'workflow',
                                    url_source: 'workflow',
                                    match_type: 'exact'
                                },
                                {
                                    url: 'https://huggingface.co/wangpj/H3-image-comfy/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors',
                                    source: 'civarchive',
                                    url_source: 'civarchive_metadata',
                                    match_type: 'metadata'
                                }
                            ]
                        }
                    ]
                };
            }
            return {};
        },
    };

    await dialog.loadExportTab(workflow);

    // Merged into a single card preferring the subfolder path
    assert.equal(content.querySelectorAll('[data-export-row]').length, 1);
    assert.equal(content.querySelector('.mr-export-subpath')?.textContent, 'MINIMAXH3/');

    const altChips = content.querySelectorAll('[data-export-alt-select="0"]');
    assert.equal(altChips.length, 2, 'Renders both candidate source chips');

    // Switch primary link to the second source chip
    altChips[1].click();
    assert.equal(
        content.querySelector('[data-export-url="0"]')?.value,
        'https://huggingface.co/wangpj/H3-image-comfy/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors'
    );
    assert.equal(content.querySelector('[data-export-source="0"]')?.textContent, 'CivArchive · saved metadata');

    // Remove the first alternative chip -> single remaining link hides the alternative strip
    content.querySelectorAll('[data-export-alt-remove="0"]')[0].click();
    assert.equal(content.querySelector('[data-export-alts="0"]')?.style.display, 'none');
});

test('collectExportModels omits alternative_urls when user clears the URL input', () => {
    const entry = { category: 'loras', original_path: 'SDXL/cleared_lora.safetensors' };
    const ctx = {
        ...tabsExportMethods,
        exportLinks: {
            'loras|SDXL/cleared_lora.safetensors': {
                url: '',
                alternatives: [{ url: 'https://example.com/old-url', source: 'workflow', url_source: 'workflow' }],
            },
        },
    };
    const collected = ctx.collectExportModels([entry], () => ({ value: '' }));
    assert.equal(collected[0].url, '');
    assert.deepEqual(collected[0].alternative_urls, []);
});

