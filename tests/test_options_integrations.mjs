import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { Window } from 'happy-dom';

import { optionsMethods } from '../web/resolver/views/options_methods.js';
import { escapeHtml } from '../web/resolver/utils/html_utils.js';

test('Options Integrations section renders adapter cards with GitHub links, support list, and limitations', async () => {
  const window = new Window();
  const previousDocument = globalThis.document;
  const previousWindow = globalThis.window;
  globalThis.document = window.document;
  globalThis.window = window;

  try {
    const contentElement = window.document.createElement('div');
    const dialog = {
      ...optionsMethods,
      contentElement,
      escapeHtml,
      _activeOptionsSectionId: 'mr-options-section-integrations',
      capabilities: {
        sources: {},
        custom_node_integrations: [
          {
            adapter_id: 'h3-lora-stack',
            display_name: 'H3 Video / Image LoRA Loader',
            package_name: 'H3-Video-LoRA-Loader-for-Image',
            repo_url: 'https://github.com/DeepNeuralNerd/H3-Video-LoRA-Loader-for-Image',
            summary: 'Parses JSON loras stack widget.',
            node_types: ['H3VideoLoraStackForImage', 'H3VideoLoraForImage'],
            installed: true,
            installed_node_types: ['H3VideoLoraStackForImage'],
            detection_available: true,
            supports: ['Missing Models detection'],
            limitations: ['Row right-click opens H3 row menu.'],
          },
          {
            adapter_id: 'unsafe-url-test',
            display_name: 'Unsafe Link Check',
            package_name: 'pkg',
            repo_url: 'javascript:alert(1)',
            summary: 'Check XSS guard',
            node_types: ['FakeNode'],
            installed: false,
            installed_node_types: [],
            detection_available: true,
            supports: [],
            limitations: [],
          },
        ],
      },
      getStoredTokens: () => ({
        download_backend: 'python',
        download_path_mode: 'suggested',
        download_path_templates: {},
        search_source_enabled: {},
      }),
      getDownloadPathTemplateCategoryDefinitions: () => [],
      getDefaultRootCategoryDefinitions: () => [],
      getDownloadPathTemplatePresetDefinitions: () => [],
      getDefaultDownloadPathTemplates: () => ({}),
      calculateDownloadPathTemplateSubfolder: () => '',
      normalizeDownloadPathMode: value => value || 'suggested',
      normalizeDownloadPathValue: value => String(value || ''),
      normalizeDownloadCategory: value => String(value || ''),
      getSearchSourceDefinitions: () => [],
      isSourceAvailable: () => false,
      getSearchSourceIconName: () => 'search',
      getSearchSourceLabel: s => s,
      ensureDownloadDirectoriesLoaded: async () => ({}),
      ensureDownloadRootDirectoriesLoaded: async () => ({}),
      startRefreshButtonAnimation: () => null,
      stopRefreshButtonAnimation: () => {},
      getBaseModelPathMappings: () => ({}),
      getDefaultBaseModelPathMappings: () => ({}),
      fetchJson: async () => ({}),
      bindTooltips: () => {},
      setTooltip: () => {},
      enableWheelScrollChaining: () => {},
      bindDropdownOutsideDismiss: () => () => {},
      showDropdownList: () => {},
      hideDropdownList: () => {},
    };

    dialog.displayOptions();

    const navBtn = contentElement.querySelector('[data-target="mr-options-section-integrations"]');
    assert.ok(navBtn, 'Integrations nav button should exist');
    assert.ok(navBtn.classList.contains('is-active'));

    const section = contentElement.querySelector('#mr-options-section-integrations');
    assert.ok(section && !section.classList.contains('is-hidden'));

    const html = section.innerHTML;
    assert.match(html, /H3 Video \/ Image LoRA Loader/);
    assert.match(html, /https:\/\/github\.com\/DeepNeuralNerd\/H3-Video-LoRA-Loader-for-Image/);
    assert.match(html, /Installed/);
    assert.match(html, /Missing Models detection/);
    assert.match(html, /Row right-click opens H3 row menu\./);
    assert.doesNotMatch(html, /javascript:alert/);

    const countEl = contentElement.querySelector('#mr-options-integrations-count');
    assert.equal(countEl?.textContent, '(1/2 installed)');

    const items = Array.from(contentElement.querySelectorAll('.mr-options-integration-item'));
    assert.equal(items.length, 2);
    const firstToggle = items[0].querySelector('.mr-options-integration-toggle');
    const firstBody = items[0].querySelector('.mr-options-integration-body');
    const firstRowActions = items[0].querySelector('.mr-options-integration-row-actions');
    assert.equal(firstToggle.querySelector('.mr-options-integration-meta'), null);
    assert.ok(firstRowActions?.querySelector('.mr-options-integration-status'));
    assert.ok(firstRowActions?.querySelector('.mr-options-integration-repo-link'));
    assert.equal(firstBody.hidden, true);
    assert.equal(firstToggle.getAttribute('aria-expanded'), 'false');

    firstToggle.click();
    assert.equal(firstBody.hidden, false);
    assert.equal(firstToggle.getAttribute('aria-expanded'), 'true');

    const expandAllBtn = contentElement.querySelector('#mr-options-integrations-expand-all');
    const filterInstalledBtn = contentElement.querySelector('#mr-options-integrations-filter-installed');
    expandAllBtn.click();
    assert.equal(items[1].querySelector('.mr-options-integration-body').hidden, false);
    assert.equal(expandAllBtn.textContent, 'Collapse all');

    expandAllBtn.click();
    assert.equal(firstBody.hidden, true);
    assert.equal(expandAllBtn.textContent, 'Expand all');

    filterInstalledBtn.click();
    assert.equal(items[0].hidden, false);
    assert.equal(items[1].hidden, true);
    assert.equal(filterInstalledBtn.getAttribute('aria-pressed'), 'true');

    // Regression guard: opening Request node support must not bind duplicate click
    // listeners onto Installed only / Expand all buttons (which caused double-toggles).
    const requestToggleBtn = contentElement.querySelector('#mr-options-request-node-toggle');
    requestToggleBtn.click();
    await new Promise(resolve => setTimeout(resolve, 10));

    filterInstalledBtn.click();
    assert.equal(filterInstalledBtn.getAttribute('aria-pressed'), 'false');
    assert.equal(items[1].hidden, false);

    expandAllBtn.click();
    assert.equal(expandAllBtn.textContent, 'Collapse all');
    assert.equal(items[0].querySelector('.mr-options-integration-body').hidden, false);
    assert.equal(items[1].querySelector('.mr-options-integration-body').hidden, false);

    const cssText = fs.readFileSync(
      path.resolve('web/css/resolver-main.css'),
      'utf8'
    );
    assert.match(cssText, /\.mr-options-integration-body\[hidden\]\s*\{\s*display:\s*none;/);

    await new Promise(resolve => setTimeout(resolve, 10));
  } finally {
    globalThis.document = previousDocument;
    globalThis.window = previousWindow;
  }
});

test('Options Integrations Request Node Support inspector loads installed nodes, inspects workflow node, opens GitHub issue, and copies agent report', async () => {
  const window = new Window();
  const previousDocument = globalThis.document;
  const previousWindow = globalThis.window;
  const previousNavigator = globalThis.navigator;
  globalThis.document = window.document;
  globalThis.window = window;

  const copiedTexts = [];
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      clipboard: {
        writeText: async (text) => {
          copiedTexts.push(text);
        },
      },
    },
  });

  const openedUrls = [];
  window.open = (url, target, features) => {
    openedUrls.push({ url, target, features });
    return null;
  };
  window.ModelResolver = {
    getSelectedNode: () => null,
  };

  const fetchCalls = [];
  const sampleReport = {
    node_type: 'MyCustomLoraLoader',
    display_name: 'My Custom LoRA Loader',
    package_name: 'my-lora-pack',
    repo_url: 'https://github.com/Example/my-lora-pack',
    api_style: 'legacy_input_types',
    integration_status: { level: 'generic_or_unintegrated', adapter_id: null },
    js_files: ['web/lora_ui.js'],
    js_indicators: {
      uses_dom_widget: true,
      uses_on_configure: true,
      uses_set_dirty_canvas: false,
      uses_widget_callback: true,
    },
    sample_node: {
      id: 12,
      type: 'MyCustomLoraLoader',
      widgets_values: [['foo.safetensors']],
    },
    agent_prompt: 'Please add Model Resolver support for `MyCustomLoraLoader`.',
    issue_fields: {
      title: '[Node Support]: My Custom LoRA Loader (MyCustomLoraLoader)',
      node_type: 'MyCustomLoraLoader / My Custom LoRA Loader',
      package_repo: 'https://github.com/Example/my-lora-pack',
      node_details: '```json\n{"node_type":"MyCustomLoraLoader"}\n```',
      sample_json: '```json\n{"id":12}\n```',
    },
  };

  try {
    const contentElement = window.document.createElement('div');
    const notifications = [];
    const dialog = {
      ...optionsMethods,
      contentElement,
      escapeHtml,
      _activeOptionsSectionId: 'mr-options-section-integrations',
      capabilities: {
        sources: {},
        custom_node_integrations: [],
      },
      showNotification: (msg, type) => notifications.push({ msg, type }),
      getCurrentWorkflow: () => ({
        nodes: [
          {
            id: 12,
            type: 'MyCustomLoraLoader',
            title: 'Custom LoRA Stack',
            widgets_values: [['foo.safetensors']],
          },
        ],
      }),
      getStoredTokens: () => ({
        download_backend: 'python',
        download_path_mode: 'suggested',
        download_path_templates: {},
        search_source_enabled: {},
      }),
      getDownloadPathTemplateCategoryDefinitions: () => [],
      getDefaultRootCategoryDefinitions: () => [],
      getDownloadPathTemplatePresetDefinitions: () => [],
      getDefaultDownloadPathTemplates: () => ({}),
      calculateDownloadPathTemplateSubfolder: () => '',
      normalizeDownloadPathMode: value => value || 'suggested',
      normalizeDownloadPathValue: value => String(value || ''),
      normalizeDownloadCategory: value => String(value || ''),
      getSearchSourceDefinitions: () => [],
      isSourceAvailable: () => false,
      getSearchSourceIconName: () => 'search',
      getSearchSourceLabel: s => s,
      ensureDownloadDirectoriesLoaded: async () => ({}),
      ensureDownloadRootDirectoriesLoaded: async () => ({}),
      startRefreshButtonAnimation: () => null,
      stopRefreshButtonAnimation: () => {},
      getBaseModelPathMappings: () => ({}),
      getDefaultBaseModelPathMappings: () => ({}),
      fetchJson: async (url, options = {}) => {
        fetchCalls.push({ url, options });
        if (url === '/model_resolver/custom-nodes/installed') {
          return {
            nodes: [
              {
                node_type: 'MyCustomLoraLoader',
                display_name: 'My Custom LoRA Loader',
                package_name: 'my-lora-pack',
                integration_level: 'generic_or_unintegrated',
              },
              {
                node_type: 'OtherNode',
                display_name: 'Other Node',
                package_name: 'other-pack',
                integration_level: 'adapter',
              },
            ],
          };
        }
        if (url === '/model_resolver/custom-nodes/inspect') {
          return sampleReport;
        }
        return {};
      },
      bindTooltips: () => {},
      setTooltip: () => {},
      enableWheelScrollChaining: () => {},
      bindDropdownOutsideDismiss: () => () => {},
      showDropdownList: () => {},
      hideDropdownList: () => {},
    };

    dialog.displayOptions();

    const toggleBtn = contentElement.querySelector('#mr-options-request-node-toggle');
    const panel = contentElement.querySelector('#mr-options-node-request-panel');
    const workflowSelect = contentElement.querySelector('#mr-options-request-workflow-node');
    const searchInput = contentElement.querySelector('#mr-options-request-node-search');
    const installedSelect = contentElement.querySelector('#mr-options-request-installed-node');
    const previewEl = contentElement.querySelector('#mr-options-request-preview');
    const notesInput = contentElement.querySelector('#mr-options-request-notes');
    const openIssueBtn = contentElement.querySelector('#mr-options-request-open-issue');
    const copyAgentBtn = contentElement.querySelector('#mr-options-request-copy-agent');

    assert.equal(panel.hidden, true);
    assert.equal(openIssueBtn.disabled, true);
    assert.equal(copyAgentBtn.disabled, true);

    toggleBtn.click();
    await new Promise(resolve => setTimeout(resolve, 10));

    assert.equal(panel.hidden, false);
    assert.equal(toggleBtn.getAttribute('aria-expanded'), 'true');
    assert.equal(toggleBtn.classList.contains('is-active'), true);
    const cssText = fs.readFileSync(
      path.resolve('web/css/resolver-main.css'),
      'utf8'
    );
    assert.match(cssText, /\.mr-options-node-request-panel\[hidden\]\s*\{\s*display:\s*none;/);
    assert.match(cssText, /#model-resolver-modal input\.mr-options-input/);
    assert.match(cssText, /#model-resolver-modal \.mr-options-node-request-panel input\.mr-options-input/);
    assert.match(cssText, /#model-resolver-modal \.mr-options-node-request-panel select\.mr-options-input/);
    assert.match(cssText, /#model-resolver-modal \.mr-options-node-request-panel textarea\.mr-options-input/);
    assert.match(cssText, /#model-resolver-modal \.mr-options-node-request-inline \.mr-btn/);
    assert.ok(fetchCalls.some(c => c.url === '/model_resolver/custom-nodes/installed'));
    assert.match(workflowSelect.innerHTML, /MyCustomLoraLoader/);

    searchInput.value = 'other';
    searchInput.dispatchEvent(new window.Event('input'));
    assert.doesNotMatch(installedSelect.innerHTML, /MyCustomLoraLoader/);
    assert.match(installedSelect.innerHTML, /OtherNode/);

    workflowSelect.value = 'top:12';
    workflowSelect.dispatchEvent(new window.Event('change'));
    await new Promise(resolve => setTimeout(resolve, 10));

    const inspectCall = fetchCalls.find(c => c.url === '/model_resolver/custom-nodes/inspect');
    assert.ok(inspectCall);
    assert.deepEqual(JSON.parse(inspectCall.options.body), {
      node_type: 'MyCustomLoraLoader',
      sample_node: {
        id: 12,
        type: 'MyCustomLoraLoader',
        title: 'Custom LoRA Stack',
        widgets_values: [['foo.safetensors']],
      },
    });
    assert.equal(openIssueBtn.disabled, false);
    assert.equal(copyAgentBtn.disabled, false);
    assert.match(previewEl.innerHTML, /DOM widget/);
    assert.match(previewEl.innerHTML, /https:\/\/github\.com\/Example\/my-lora-pack/);

    notesInput.value = 'Need write-back to row JSON.';
    openIssueBtn.click();
    assert.equal(openedUrls.length, 1);
    const parsedUrl = new URL(openedUrls[0].url);
    assert.equal(parsedUrl.origin + parsedUrl.pathname, 'https://github.com/Azornes/Comfyui-Model-Resolver/issues/new');
    assert.equal(parsedUrl.searchParams.get('template'), 'custom-node-support.yml');
    assert.equal(parsedUrl.searchParams.get('node_type'), 'MyCustomLoraLoader / My Custom LoRA Loader');
    assert.equal(parsedUrl.searchParams.get('notes'), 'Need write-back to row JSON.');

    copyAgentBtn.click();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.equal(copiedTexts.length, 1);
    assert.match(copiedTexts[0], /Please add Model Resolver support/);
    assert.match(copiedTexts[0], /### User Notes\nNeed write-back to row JSON\./);
    assert.ok(notifications.some(n => n.type === 'success'));
  } finally {
    globalThis.document = previousDocument;
    globalThis.window = previousWindow;
    if (previousNavigator === undefined) {
      delete globalThis.navigator;
    } else {
      Object.defineProperty(globalThis, 'navigator', {
        configurable: true,
        value: previousNavigator,
      });
    }
  }
});
