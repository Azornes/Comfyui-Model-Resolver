import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Window } from 'happy-dom';
import { getSvgIcon } from '../web/utils/icon_utils.js';
import { escapeHtml } from '../web/resolver/utils/html_utils.js';
import { tabsLoadedMethods } from '../web/resolver/views/tabs_loaded_methods.js';
import { missingBrowserMethods } from '../web/resolver/views/missing_browser_methods.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '..');

const renderFormatMethodsSource = fs.readFileSync(
    path.join(projectRoot, 'web/resolver/utils/render_format_methods.js'),
    'utf8'
);
const queueMethodsSource = fs.readFileSync(
    path.join(projectRoot, 'web/resolver/actions/queue_methods.js'),
    'utf8'
);

function extractMethod(source, methodName) {
    const signatureRegex = new RegExp(`\\n\\s+(?:async\\s+)?${methodName}\\s*\\(`);
    const match = signatureRegex.exec(source);
    assert.ok(match, `Could not find ${methodName}`);
    const parenStart = source.indexOf('(', match.index);
    let parenDepth = 0;
    let parenEnd = -1;
    for (let index = parenStart; index < source.length; index += 1) {
        if (source[index] === '(') parenDepth += 1;
        if (source[index] === ')') parenDepth -= 1;
        if (parenDepth === 0) {
            parenEnd = index;
            break;
        }
    }
    const braceStart = source.indexOf('{', parenEnd);
    let depth = 0;
    for (let index = braceStart; index < source.length; index += 1) {
        const char = source[index];
        if (char === '{') depth += 1;
        if (char === '}') depth -= 1;
        if (depth === 0) {
            const params = source.slice(parenStart + 1, parenEnd);
            const body = source.slice(braceStart, index + 1);
            return `function (${params}) ${body}`;
        }
    }
    throw new Error(`Unterminated method ${methodName}`);
}

const renderEmptyState = new Function(
    'getSvgIcon',
    'escapeHtml',
    `return (${extractMethod(renderFormatMethodsSource, 'renderEmptyState')});`
)(getSvgIcon, escapeHtml);

const queueEmptyMethods = {
    renderQueueEmptyState: new Function(
        'getSvgIcon',
        `return (${extractMethod(queueMethodsSource, 'renderQueueEmptyState')});`
    )(getSvgIcon),
    renderQueuedSelections: new Function(
        `return (${extractMethod(queueMethodsSource, 'renderQueuedSelections')});`
    )(),
    renderQueueDownloadsHtml: new Function(
        `return (${extractMethod(queueMethodsSource, 'renderQueueDownloadsHtml')});`
    )(),
    renderDownloadHistoryHtml: new Function(
        `return (${extractMethod(queueMethodsSource, 'renderDownloadHistoryHtml')});`
    )(),
};

function setupDom() {
    const window = new Window();
    globalThis.window = window;
    globalThis.document = window.document;
    return window;
}

test('renderEmptyState renders centered card, escapes text, and applies tone/compact/loading options', () => {
    const html = renderEmptyState.call({ escapeHtml }, {
        icon: 'box',
        title: 'No <models> found',
        description: 'Check "workflow" & nodes.',
        tone: 'success',
        compact: true,
        extraClass: 'mr-custom-empty',
        actionsHtml: '<button type="button">Retry</button>',
    });

    assert.match(html, /class="mr-empty-state mr-empty-state--success is-compact mr-custom-empty"/);
    assert.match(html, /class="mr-empty-state-card"/);
    assert.match(html, /<h3 class="mr-empty-state-title">No &lt;models&gt; found<\/h3>/);
    assert.match(html, /<p class="mr-empty-state-description">Check &quot;workflow&quot; &amp; nodes\.<\/p>/);
    assert.match(html, /<div class="mr-empty-state-actions"><button type="button">Retry<\/button><\/div>/);
    assert.match(html, /<svg /);

    const loadingHtml = renderEmptyState.call({ escapeHtml }, {
        loading: true,
        title: 'Scanning...',
    });
    assert.match(loadingHtml, /mr-empty-state--loading/);
    assert.match(loadingHtml, /mr-empty-state-spinner/);

    const errorHtml = renderEmptyState.call({ escapeHtml }, {
        tone: 'error',
        title: 'Failed',
        description: 'Boom',
    });
    assert.match(errorHtml, /mr-empty-state--error/);
    assert.match(errorHtml, /role="alert"/);
});

test('displayLoadedModels uses full centered empty state on main tab and compact inside sub-container', () => {
    setupDom();
    const contentEl = document.createElement('div');
    const subContainer = document.createElement('div');
    const calls = [];
    const ctx = {
        escapeHtml,
        ...tabsLoadedMethods,
        contentElement: contentEl,
        renderEmptyState(opts) {
            calls.push(opts);
            return renderEmptyState.call(this, opts);
        },
    };

    ctx.displayLoadedModels(contentEl, { loaded_models: [], total: 0 });
    assert.equal(calls[0].compact, false);
    assert.match(contentEl.innerHTML, /mr-empty-state-card/);
    assert.match(contentEl.innerHTML, /No models found in workflow/);

    ctx.displayLoadedModels(subContainer, { loaded_models: [], total: 0 });
    assert.equal(calls[1].compact, true);
    assert.match(subContainer.innerHTML, /is-compact/);
});

test('renderMissingDetailEmptyState renders centered empty state for selection and resolved-hidden states', () => {
    const ctx = {
        escapeHtml,
        renderEmptyState,
        ...missingBrowserMethods,
    };

    const selectHtml = ctx.renderMissingDetailEmptyState(3, 0);
    assert.match(selectHtml, /mr-empty-state--muted/);
    assert.match(selectHtml, /No missing model selected/);

    const resolvedHtml = ctx.renderMissingDetailEmptyState(0, 2);
    assert.match(resolvedHtml, /mr-empty-state--success/);
    assert.match(resolvedHtml, /All missing models are resolved/);
});

test('queueMethods renders centered empty states with icon, title, and subtitle', () => {
    setupDom();
    const queueList = document.createElement('div');
    const ctx = {
        escapeHtml,
        ...queueEmptyMethods,
        queueList,
    };

    ctx.renderQueuedSelections([]);
    assert.match(queueList.innerHTML, /mr-queue-empty/);
    assert.match(queueList.innerHTML, /mr-queue-empty-icon/);
    assert.match(queueList.innerHTML, /No selections queued/);

    const activeHtml = ctx.renderQueueDownloadsHtml([]);
    assert.match(activeHtml, /No active downloads/);
    assert.match(activeHtml, /mr-queue-empty-subtitle/);

    const historyHtml = ctx.renderDownloadHistoryHtml([]);
    assert.match(historyHtml, /No download history yet/);
});

test('CSS defines centered empty state and queue empty rules', () => {
    const mainCss = fs.readFileSync(path.join(projectRoot, 'web/css/resolver-main.css'), 'utf8');
    const shellCss = fs.readFileSync(path.join(projectRoot, 'web/css/resolver-shell.css'), 'utf8');

    assert.match(mainCss, /\.mr-empty-state\s*\{[^}]*justify-content:\s*center;/s);
    assert.match(mainCss, /\.mr-empty-state-card\s*\{/);
    assert.match(mainCss, /\.mr-empty-state\.is-compact\s*\{/);
    assert.match(shellCss, /\.mr-queue-empty\s*\{[^}]*justify-content:\s*center;/s);
});
