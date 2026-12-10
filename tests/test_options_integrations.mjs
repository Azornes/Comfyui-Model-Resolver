import assert from 'node:assert/strict';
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
    await new Promise(resolve => setTimeout(resolve, 10));
  } finally {
    globalThis.document = previousDocument;
    globalThis.window = previousWindow;
  }
});
