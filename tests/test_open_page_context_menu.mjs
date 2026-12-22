import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import { Window } from 'happy-dom';
import { bindEventOnce } from '../web/resolver/utils/dom_patch_utils.js';
import { copyTextToClipboard, copyTextWithFeedback, escapeHtml } from '../web/resolver/utils/html_utils.js';
import { getModelCardUrl, getSourceKeyFromUrl } from '../web/resolver/utils/url_utils.js';

const projectRoot = path.resolve(import.meta.dirname, '..');
const resolverDialogSource = fs.readFileSync(
  path.join(projectRoot, 'web/resolver/resolver_dialog.js'),
  'utf8'
);
const modelInfoMethodsSource = fs.readFileSync(
  path.join(projectRoot, 'web/resolver/views/model_info_methods.js'),
  'utf8'
);
const resolveDownloadMethodsSource = fs.readFileSync(
  path.join(projectRoot, 'web/resolver/actions/resolve_download_methods.js'),
  'utf8'
);

function extractMethod(source, methodName, paramsPattern = '[^)]*') {
  const signatureRegex = new RegExp(`\\n\\s+(?:async\\s+)?${methodName}\\s*\\(${paramsPattern}\\)\\s*\\{`);
  const match = signatureRegex.exec(source);
  assert.ok(match, `Could not find ${methodName}`);
  const isAsync = /\n\s+async\s+/.test(match[0]);
  const parenStart = source.indexOf('(', match.index);
  const parenEnd = source.indexOf(')', parenStart);
  const braceStart = source.indexOf('{', parenEnd);
  let depth = 0;
  for (let index = braceStart; index < source.length; index += 1) {
    const char = source[index];
    if (char === '{') depth += 1;
    if (char === '}') depth -= 1;
    if (depth === 0) {
      const params = source.slice(parenStart + 1, parenEnd);
      const prefix = isAsync ? 'async function' : 'function';
      return `${prefix} ${methodName}(${params}) ${source.slice(braceStart, index + 1)}`;
    }
  }
  throw new Error(`Could not parse ${methodName}`);
}

const wireSearchDownloadButtons = new Function(
  'bindEventOnce',
  `return (${extractMethod(resolveDownloadMethodsSource, 'wireSearchDownloadButtons')});`
)(bindEventOnce);
const showContextMenu = new Function(
  `return (${extractMethod(modelInfoMethodsSource, 'showContextMenu')});`
)();
const handleContextMenuAction = new Function(
  `return (${extractMethod(modelInfoMethodsSource, 'handleContextMenuAction')});`
)();
const getContextMenuSourceLink = new Function(
  'getModelCardUrl',
  'getSourceKeyFromUrl',
  `return (${extractMethod(modelInfoMethodsSource, 'getContextMenuSourceLink')});`
)(getModelCardUrl, getSourceKeyFromUrl);
const updateContextMenuSourceItem = new Function(
  'getSvgIcon',
  `return (${extractMethod(modelInfoMethodsSource, 'updateContextMenuSourceItem')});`
)(getSvgIcon);
const copyModelSourceLink = new Function(
  'copyTextToClipboard',
  `return (${extractMethod(modelInfoMethodsSource, 'copyModelSourceLink')});`
)(copyTextToClipboard);
const bindInfoDialogInteractions = new Function(
  'copyTextWithFeedback',
  'getSvgIcon',
  `return (${extractMethod(modelInfoMethodsSource, 'bindInfoDialogInteractions')});`
)(copyTextWithFeedback, getSvgIcon);
const updateInfoDialogWithData = new Function(
  'getSvgIcon',
  `return (${extractMethod(modelInfoMethodsSource, 'updateInfoDialogWithData')});`
)(getSvgIcon);

function getSvgIcon(name) {
  return `<svg data-icon="${name}"></svg>`;
}

test('right-clicking Open model page opens context menu instead of opening the page directly', () => {
  const window = new Window();
  const previousWindow = globalThis.window;
  globalThis.window = window;

  try {
    const openedUrls = [];
    window.open = (url) => {
      openedUrls.push(url);
      return { opener: {} };
    };

    const container = window.document.createElement('div');
    const btn = window.document.createElement('button');
    btn.className = 'search-open-page-btn mr-search-result-action-btn';
    btn.dataset.url = 'https://civitai.com/models/12345?modelVersionId=67890';
    container.appendChild(btn);

    const contextMenuCalls = [];
    const dialog = {
      showContextMenu(x, y, model) {
        contextMenuCalls.push({ x, y, model });
      },
    };

    wireSearchDownloadButtons.call(dialog, container, {});

    const rightClick = new window.MouseEvent('contextmenu', {
      bubbles: true,
      cancelable: true,
      clientX: 120,
      clientY: 240,
    });
    const notCancelled = btn.dispatchEvent(rightClick);

    assert.equal(notCancelled, false);
    assert.equal(openedUrls.length, 0);
    assert.deepEqual(contextMenuCalls, [{
      x: 120,
      y: 240,
      model: {
        context_scope: 'open_page_button',
        openUrl: 'https://civitai.com/models/12345?modelVersionId=67890',
        url: 'https://civitai.com/models/12345?modelVersionId=67890',
      },
    }]);

    btn.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
    assert.deepEqual(openedUrls, ['https://civitai.com/models/12345?modelVersionId=67890']);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
  }
});

test('open_page_button context menu shows only Open and Copy Link and preserves exact URL', () => {
  const window = new Window();
  const previousWindow = globalThis.window;
  globalThis.window = { innerWidth: 1000, innerHeight: 1000 };

  try {
    const sourceItem = window.document.createElement('div');
    const iconEl = window.document.createElement('span');
    iconEl.className = 'mr-context-menu-item-icon';
    const labelEl = window.document.createElement('span');
    sourceItem.append(iconEl, labelEl);

    const contextMenu = {
      style: { display: 'none', left: '', top: '' },
      querySelector(selector) {
        if (selector.includes('mr-context-menu-action-source')) return sourceItem;
        return null;
      },
      getBoundingClientRect() {
        return { right: 0, bottom: 0 };
      },
    };

    const visibility = {};
    const dividers = {};
    const dialog = {
      contextMenu,
      hideTooltip() {},
      canShowSourceDetails: () => false,
      canUseModelOnCanvas: () => false,
      canSuggestDownloadSubfolderFromContextMenu: () => false,
      getContextMenuSourceLookupModel: value => value,
      getContextMenuSourceConfig(key) {
        return key === 'civitai'
          ? { key: 'civitai', icon: 'civitai', label: 'CivitAI' }
          : { key: 'source', icon: 'externalLink', label: 'Source' };
      },
      getContextMenuSourceLink,
      updateContextMenuSourceItem,
      setContextMenuItemVisible(action, visible) {
        visibility[action] = visible;
      },
      setContextMenuDividerVisible(name, visible) {
        dividers[name] = visible;
      },
      refreshContextMenuSourceLink() {},
    };

    showContextMenu.call(dialog, 15, 25, {
      context_scope: 'open_page_button',
      openUrl: 'https://civitai.com/models/12345?modelVersionId=67890',
      url: 'https://civitai.com/models/12345?modelVersionId=67890',
    });

    assert.equal(visibility.source, true);
    assert.equal(visibility.copyLink, true);
    assert.equal(visibility.showInfo, false);
    assert.equal(visibility.showMore, false);
    assert.equal(visibility.useOnCanvas, false);
    assert.equal(visibility.suggestSubfolder, false);
    assert.equal(visibility.locateNode, false);
    assert.equal(visibility.swapModel, false);
    assert.equal(visibility.switchWorkflow, false);
    assert.equal(visibility.compareHashes, false);
    assert.equal(visibility.openFolder, false);
    assert.equal(dividers.source, false);
    assert.equal(dividers.workflow, false);
    assert.equal(dividers.folder, false);
    assert.equal(labelEl.textContent, 'Open in CivitAI');

    const genericLink = getContextMenuSourceLink.call(dialog, {
      context_scope: 'open_page_button',
      openUrl: 'https://example.com/custom-model',
      url: 'https://example.com/custom-model',
    });
    assert.equal(genericLink.menuLabel, 'Open model page');
    assert.equal(genericLink.url, 'https://example.com/custom-model');
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
  }
});

test('copyLink context menu action copies exact URL and notifies user', async () => {
  const copiedValues = [];
  const notifications = [];
  const previousNavigator = globalThis.navigator;
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      clipboard: {
        async writeText(text) {
          copiedValues.push(text);
        },
      },
    },
  });

  try {
    const model = {
      context_scope: 'open_page_button',
      openUrl: 'https://civitai.com/models/12345?modelVersionId=67890',
      url: 'https://civitai.com/models/12345?modelVersionId=67890',
    };
    const dialog = {
      _contextMenuModel: model,
      hideContextMenu() {
        this._contextMenuModel = null;
      },
      getContextMenuSourceLookupModel: value => value,
      getContextMenuSourceConfig: () => ({ key: 'civitai', icon: 'civitai', label: 'CivitAI' }),
      getContextMenuSourceLink,
      copyModelSourceLink,
      showNotification(message, type) {
        notifications.push({ message, type });
      },
    };

    handleContextMenuAction.call(dialog, 'copyLink');
    await new Promise(resolve => setTimeout(resolve, 0));

    assert.deepEqual(copiedValues, ['https://civitai.com/models/12345?modelVersionId=67890']);
    assert.deepEqual(notifications, [{
      message: 'Model page link copied to clipboard.',
      type: 'success',
    }]);
    assert.match(resolverDialogSource, /"data-menu-action": "copyLink"/);
    assert.match(resolverDialogSource, /textContent: "Copy Link"/);
  } finally {
    if (previousNavigator === undefined) delete globalThis.navigator;
    else Object.defineProperty(globalThis, 'navigator', { configurable: true, value: previousNavigator });
  }
});

test('copyTextToClipboard falls back to execCommand when navigator.clipboard is unavailable', async () => {
  const window = new Window();
  const previousNavigator = globalThis.navigator;
  const previousDocument = globalThis.document;
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: {} });
  globalThis.document = window.document;

  const execCalls = [];
  window.document.execCommand = (cmd) => {
    execCalls.push(cmd);
    return true;
  };

  try {
    const ok = await copyTextToClipboard('https://huggingface.co/owner/repo');
    assert.equal(ok, true);
    assert.deepEqual(execCalls, ['copy']);
    assert.equal(window.document.querySelector('textarea'), null);
  } finally {
    if (previousNavigator === undefined) delete globalThis.navigator;
    else Object.defineProperty(globalThis, 'navigator', { configurable: true, value: previousNavigator });
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
  }
});

test('updateInfoDialogWithData renders copy link icon button before View on link and omits it when missing', () => {
  const window = new Window();
  const cases = [
    {
      data: {
        filename: 'abs.safetensors',
        resolved_path: 'E:/models/loras/abs.safetensors',
        url: 'https://civitai.com/models/12345?modelVersionId=67890',
        source: 'civitai',
      },
      label: 'CivitAI',
      expectedUrl: 'https://civitai.com/models/12345',
    },
    {
      data: {
        filename: 'weights.safetensors',
        resolved_path: 'E:/models/loras/weights.safetensors',
        url: 'https://huggingface.co/owner/repo',
        source: 'huggingface',
      },
      label: 'HuggingFace',
      expectedUrl: 'https://huggingface.co/owner/repo',
    },
  ];

  for (const testCase of cases) {
    const dialogEl = window.document.createElement('div');
    const linkContainer = window.document.createElement('span');
    linkContainer.className = 'mr-info-civitai-link';
    dialogEl.appendChild(linkContainer);

    const tooltipContainers = [];
    const dialog = {
      escapeHtml,
      bindInfoDialogInteractions() {},
      rememberContextMenuSourceMetadata() {},
      updateInfoDialogHashDisplay() {},
      getInfoDialogModelFilePath: value => value.resolved_path || '',
      getContextMenuSourceConfig(key) {
        if (key === 'civitai') return { key: 'civitai', icon: 'civitai', label: 'CivitAI' };
        if (key === 'huggingface') return { key: 'huggingface', icon: 'huggingface', label: 'HuggingFace' };
        return { key: 'source', icon: 'externalLink', label: 'metadata source' };
      },
      getContextMenuSourceKey: value => value.source || '',
      getContextMenuSourceUrlCandidates: value => (value.url ? [value.url] : []),
      normalizeContextMenuSourceUrl: value => value,
      buildContextMenuSourceUrlFromIds: () => '',
      getContextMenuSourceLink,
      getInfoMetadataSourceLabel: () => testCase.label,
      getInfoMetadataSourceIcon: () => '<svg data-icon="source"></svg>',
      hasInfoMetadataBeenChecked: () => true,
      bindTooltips(el) {
        tooltipContainers.push(el);
      },
      formatComponentType: value => value,
      updateInfoDialogDescriptionSection() {},
      updateInfoDialogImages() {},
      getInfoDialogMedia: () => [],
    };

    updateInfoDialogWithData.call(dialog, dialogEl, testCase.data);

    const copyBtn = linkContainer.querySelector('.mr-info-copy-link');
    const viewLink = linkContainer.querySelector('a.mr-info-link');
    assert.ok(copyBtn, `Expected copy link button for ${testCase.label}`);
    assert.ok(viewLink, `Expected View on link for ${testCase.label}`);
    assert.equal(copyBtn.nextElementSibling, viewLink);
    assert.equal(copyBtn.dataset.url, testCase.expectedUrl);
    assert.equal(viewLink.getAttribute('href'), testCase.expectedUrl);
    assert.equal(copyBtn.dataset.tooltip, `Copy ${testCase.label} link`);
    assert.equal(copyBtn.getAttribute('aria-label'), `Copy ${testCase.label} link`);
    assert.match(copyBtn.innerHTML, /data-icon="copy"/);
    assert.deepEqual(tooltipContainers, [linkContainer]);
  }

  const missingDialogEl = window.document.createElement('div');
  const missingLinkContainer = window.document.createElement('span');
  missingLinkContainer.className = 'mr-info-civitai-link';
  missingDialogEl.appendChild(missingLinkContainer);

  const missingDialog = {
    escapeHtml,
    bindInfoDialogInteractions() {},
    rememberContextMenuSourceMetadata() {},
    updateInfoDialogHashDisplay() {},
    getInfoDialogModelFilePath: () => 'E:/models/loras/local.safetensors',
    getContextMenuSourceLink: () => null,
    hasInfoMetadataBeenChecked: () => true,
    bindTooltips() {},
    updateInfoDialogDescriptionSection() {},
    updateInfoDialogImages() {},
    getInfoDialogMedia: () => [],
  };

  updateInfoDialogWithData.call(missingDialog, missingDialogEl, { filename: 'local.safetensors' });
  assert.equal(missingLinkContainer.querySelector('.mr-info-copy-link'), null);
});

test('info dialog copy link button copies exact URL, shows feedback, resets icon, and handles failure', async () => {
  const window = new Window();
  const previousNavigator = globalThis.navigator;
  const previousDocument = globalThis.document;
  const previousSetTimeout = globalThis.setTimeout;
  const previousClearTimeout = globalThis.clearTimeout;
  const copiedValues = [];
  const notifications = [];
  const timers = [];
  let shouldFailClipboard = false;

  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      clipboard: {
        async writeText(text) {
          if (shouldFailClipboard) throw new Error('denied');
          copiedValues.push(text);
        },
      },
    },
  });
  globalThis.document = window.document;
  globalThis.setTimeout = (fn, ms) => {
    const id = timers.length + 1;
    timers.push({ id, fn, ms, cleared: false });
    return id;
  };
  globalThis.clearTimeout = (id) => {
    const timer = timers.find(item => item.id === id);
    if (timer) timer.cleared = true;
  };

  try {
    const dialogEl = window.document.createElement('div');
    const copyBtn = window.document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'mr-info-link mr-info-copy-link';
    copyBtn.dataset.url = 'https://civitai.com/models/12345?modelVersionId=67890';
    copyBtn.innerHTML = getSvgIcon('copy');
    dialogEl.appendChild(copyBtn);
    window.document.body.appendChild(dialogEl);

    const dialog = {
      getContextMenuSourceLookupModel: value => value,
      getContextMenuSourceConfig(key) {
        return key === 'civitai'
          ? { key: 'civitai', icon: 'civitai', label: 'CivitAI' }
          : { key: 'source', icon: 'externalLink', label: 'Source' };
      },
      getContextMenuSourceLink,
      copyModelSourceLink,
      showNotification(message, type) {
        notifications.push({ message, type });
      },
    };

    bindInfoDialogInteractions.call(dialog, dialogEl);

    const innerSvg = copyBtn.querySelector('svg');
    innerSvg.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
    await new Promise(resolve => previousSetTimeout(resolve, 0));

    assert.deepEqual(copiedValues, ['https://civitai.com/models/12345?modelVersionId=67890']);
    assert.deepEqual(notifications, [{
      message: 'Model page link copied to clipboard.',
      type: 'success',
    }]);
    assert.equal(copyBtn.classList.contains('is-copied'), true);
    assert.match(copyBtn.innerHTML, /data-icon="circleCheckBig"/);
    assert.equal(timers.length, 1);
    assert.equal(timers[0].ms, 1200);

    // Run reset timer
    timers[0].fn();
    assert.equal(copyBtn.classList.contains('is-copied'), false);
    assert.match(copyBtn.innerHTML, /data-icon="copy"/);

    // Simulate clipboard failure (no execCommand fallback in happy-dom unless defined)
    shouldFailClipboard = true;
    notifications.length = 0;
    copyBtn.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
    await new Promise(resolve => previousSetTimeout(resolve, 0));

    assert.equal(copyBtn.classList.contains('is-copied'), false);
    assert.match(copyBtn.innerHTML, /data-icon="copy"/);
    assert.deepEqual(notifications, [{
      message: 'Failed to copy model page link to clipboard.',
      type: 'error',
    }]);
  } finally {
    globalThis.setTimeout = previousSetTimeout;
    globalThis.clearTimeout = previousClearTimeout;
    if (previousNavigator === undefined) delete globalThis.navigator;
    else Object.defineProperty(globalThis, 'navigator', { configurable: true, value: previousNavigator });
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
  }
});
