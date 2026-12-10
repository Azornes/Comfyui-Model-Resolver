import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import { Window } from 'happy-dom';
import { bindEventOnce } from '../web/resolver/utils/dom_patch_utils.js';
import { copyTextToClipboard } from '../web/resolver/utils/html_utils.js';
import { getSourceKeyFromUrl } from '../web/resolver/utils/url_utils.js';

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
  'getSourceKeyFromUrl',
  `return (${extractMethod(modelInfoMethodsSource, 'getContextMenuSourceLink')});`
)(getSourceKeyFromUrl);
const updateContextMenuSourceItem = new Function(
  'getSvgIcon',
  `return (${extractMethod(modelInfoMethodsSource, 'updateContextMenuSourceItem')});`
)(getSvgIcon);
const copyModelSourceLink = new Function(
  'copyTextToClipboard',
  `return (${extractMethod(modelInfoMethodsSource, 'copyModelSourceLink')});`
)(copyTextToClipboard);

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
