import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import { Window } from 'happy-dom';
import { copyTextToClipboard } from '../web/resolver/utils/html_utils.js';

const projectRoot = path.resolve(import.meta.dirname, '..');
const resolverDialogSource = fs.readFileSync(
  path.join(projectRoot, 'web/resolver/resolver_dialog.js'),
  'utf8'
);
const modelInfoMethodsSource = fs.readFileSync(
  path.join(projectRoot, 'web/resolver/views/model_info_methods.js'),
  'utf8'
);
const globalsSource = fs.readFileSync(
  path.join(projectRoot, 'web/resolver/globals.js'),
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

const getContextMenuSelectedText = new Function(
  `return (${extractMethod(modelInfoMethodsSource, 'getContextMenuSelectedText')});`
)();
const showContextMenu = new Function(
  `return (${extractMethod(modelInfoMethodsSource, 'showContextMenu')});`
)();
const hideContextMenu = new Function(
  `return (${extractMethod(modelInfoMethodsSource, 'hideContextMenu')});`
)();
const handleContextMenuAction = new Function(
  `return (${extractMethod(modelInfoMethodsSource, 'handleContextMenuAction')});`
)();
const copySelectedContextMenuText = new Function(
  'copyTextToClipboard',
  `return (${extractMethod(modelInfoMethodsSource, 'copySelectedContextMenuText')});`
)(copyTextToClipboard);

function createDialogHarness(window) {
  const visibility = {};
  const dividers = {};
  const notifications = [];
  const contextMenu = window.document.createElement('div');
  contextMenu.style.display = 'none';

  return {
    visibility,
    dividers,
    notifications,
    dialog: {
      contextMenu,
      _contextMenuModel: null,
      _contextMenuSelectedText: '',
      hideTooltip() {},
      canShowSourceDetails: () => false,
      canUseModelOnCanvas: () => false,
      canSuggestDownloadSubfolderFromContextMenu: () => false,
      getContextMenuSourceLookupModel: value => value,
      getContextMenuSourceLink: () => null,
      updateContextMenuSourceItem() {},
      refreshContextMenuSourceLink() {},
      getContextMenuSelectedText,
      setContextMenuItemVisible(action, visible) {
        visibility[action] = visible;
      },
      setContextMenuDividerVisible(name, visible) {
        dividers[name] = visible;
      },
      hideContextMenu,
      copySelectedContextMenuText,
      showNotification(message, type) {
        notifications.push({ message, type });
      },
    },
  };
}

test('right-clicking selected text inside context-menu element shows Copy and copies selection', async () => {
  const window = new Window();
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  const previousNavigator = globalThis.navigator;
  const copiedValues = [];

  globalThis.window = window;
  globalThis.document = window.document;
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
    const container = window.document.createElement('div');
    const promptPre = window.document.createElement('pre');
    promptPre.textContent = 'cinematic lighting, red fox in forest';
    container.appendChild(promptPre);
    window.document.body.appendChild(container);

    const range = window.document.createRange();
    range.setStart(promptPre.firstChild, 20);
    range.setEnd(promptPre.firstChild, 27);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);

    const event = new window.MouseEvent('contextmenu', {
      bubbles: true,
      cancelable: true,
      clientX: 40,
      clientY: 60,
    });
    Object.defineProperty(event, 'target', { value: promptPre });

    const { dialog, visibility, dividers, notifications } = createDialogHarness(window);
    showContextMenu.call(dialog, 40, 60, { name: 'flux_dev.safetensors' }, { event, element: container });

    assert.equal(visibility.copyText, true);
    assert.equal(dividers.copy, true);
    assert.equal(dialog._contextMenuSelectedText, 'red fox');

    // Simulate selection clearing when menu item is clicked
    selection.removeAllRanges();
    handleContextMenuAction.call(dialog, 'copyText');
    await new Promise(resolve => setTimeout(resolve, 0));

    assert.deepEqual(copiedValues, ['red fox']);
    assert.equal(dialog._contextMenuSelectedText, '');
    assert.deepEqual(notifications, [{
      message: 'Selected text copied to clipboard.',
      type: 'success',
    }]);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousNavigator === undefined) delete globalThis.navigator;
    else Object.defineProperty(globalThis, 'navigator', { configurable: true, value: previousNavigator });
  }
});

test('Copy action is hidden when selection is outside the right-clicked element or empty', () => {
  const window = new Window();
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  globalThis.window = window;
  globalThis.document = window.document;

  try {
    const firstEl = window.document.createElement('div');
    firstEl.textContent = 'first model text';
    const secondEl = window.document.createElement('div');
    secondEl.textContent = 'second model text';
    window.document.body.append(firstEl, secondEl);

    // Selection in firstEl, right-click on secondEl
    const range = window.document.createRange();
    range.setStart(firstEl.firstChild, 0);
    range.setEnd(firstEl.firstChild, 5);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);

    const otherEvent = new window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
    Object.defineProperty(otherEvent, 'target', { value: secondEl });

    const { dialog, visibility, dividers } = createDialogHarness(window);
    showContextMenu.call(dialog, 10, 20, { name: 'model.safetensors' }, { event: otherEvent, element: secondEl });

    assert.equal(visibility.copyText, false);
    assert.equal(dividers.copy, false);

    // Non-contextmenu event (e.g., clicking "More" button) ignores selection in firstEl
    const clickEvent = new window.MouseEvent('click', { bubbles: true, cancelable: true });
    Object.defineProperty(clickEvent, 'target', { value: firstEl });
    showContextMenu.call(dialog, 10, 20, { name: 'model.safetensors' }, { event: clickEvent, element: firstEl });

    assert.equal(visibility.copyText, false);
    assert.equal(dividers.copy, false);

    // Whitespace-only selection is ignored
    const wsEl = window.document.createElement('div');
    wsEl.textContent = '   \n  text';
    window.document.body.appendChild(wsEl);
    const wsRange = window.document.createRange();
    wsRange.setStart(wsEl.firstChild, 0);
    wsRange.setEnd(wsEl.firstChild, 5);
    selection.removeAllRanges();
    selection.addRange(wsRange);

    const wsEvent = new window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
    Object.defineProperty(wsEvent, 'target', { value: wsEl });
    showContextMenu.call(dialog, 10, 20, { name: 'model.safetensors' }, { event: wsEvent, element: wsEl });

    assert.equal(visibility.copyText, false);
    assert.equal(dividers.copy, false);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
  }
});

test('right-clicking selected text inside an input or textarea copies its selected substring', async () => {
  const window = new Window();
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  const previousNavigator = globalThis.navigator;
  const copiedValues = [];

  globalThis.window = window;
  globalThis.document = window.document;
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
    const wrapper = window.document.createElement('div');
    const input = window.document.createElement('input');
    input.type = 'text';
    input.value = 'models/loras/my_lora.safetensors';
    input.selectionStart = 13;
    input.selectionEnd = 20;

    const passwordInput = window.document.createElement('input');
    passwordInput.type = 'password';
    passwordInput.value = 'super-secret';
    passwordInput.selectionStart = 0;
    passwordInput.selectionEnd = 5;

    wrapper.append(input, passwordInput);
    window.document.body.appendChild(wrapper);

    const inputEvent = new window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
    Object.defineProperty(inputEvent, 'target', { value: input });

    const { dialog, visibility } = createDialogHarness(window);
    showContextMenu.call(dialog, 15, 25, { name: 'my_lora' }, { event: inputEvent, element: wrapper });

    assert.equal(visibility.copyText, true);
    handleContextMenuAction.call(dialog, 'copyText');
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.deepEqual(copiedValues, ['my_lora']);

    const passwordEvent = new window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
    Object.defineProperty(passwordEvent, 'target', { value: passwordInput });
    showContextMenu.call(dialog, 15, 25, { name: 'my_lora' }, { event: passwordEvent, element: wrapper });
    assert.equal(visibility.copyText, false);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousNavigator === undefined) delete globalThis.navigator;
    else Object.defineProperty(globalThis, 'navigator', { configurable: true, value: previousNavigator });
  }
});

test('context menu wiring defines Copy item and passes event/element from MLOpenContextMenu', () => {
  assert.match(resolverDialogSource, /"data-menu-action": "copyText"/);
  assert.match(resolverDialogSource, /textContent: "Copy"/);
  assert.match(resolverDialogSource, /"data-menu-divider": "copy"/);
  assert.match(globalsSource, /dialog\.showContextMenu\(event\.clientX, event\.clientY, model, \{ event, element \}\)/);
});
