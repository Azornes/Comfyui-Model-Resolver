import test from 'node:test';
import assert from 'node:assert/strict';
import { missingModelStateMethods } from '../web/resolver/views/missing_model_state_methods.js';

const methods = missingModelStateMethods;

function createDialog() {
  return {
    ...methods,
    searchResultCache: new Map(),
    getMissingSearchKey: missing => missing.key || 'missing-key',
    hasSearchResults: results => Boolean(results?.popular || results?.civitai),
  };
}

test('best local match and summary stats use confidence thresholds', () => {
  const dialog = createDialog();
  const missingModels = [
    { matches: [{ confidence: 72 }, { confidence: 100 }] },
    { matches: [{ confidence: 85 }] },
    { matches: [{ confidence: 40 }] },
  ];

  assert.equal(dialog.getBestLocalMatch(missingModels[0], 70).confidence, 100);
  assert.equal(dialog.getBestLocalMatch(missingModels[2], 70), null);
  assert.deepEqual(dialog.getMissingModelSummaryStats(missingModels), {
    exact: 1,
    partial: 1,
    none: 1,
  });
});

test('source statuses distinguish exact, partial, found, and idle results', () => {
  const dialog = createDialog();
  const missing = { key: 'missing-key' };
  dialog.searchResultCache.set('missing-key', {
    explicitSearchSources: ['civitai'],
    sourceProgress: { civitai: { status: 'found' } },
    results: {
      civitai: { confidence: 100 },
      huggingface: { url: 'https://example.test/hf' },
    },
  });

  assert.equal(dialog.getMissingSourceStatus(missing, 'civitai'), 'exact');
  assert.equal(dialog.getMissingSourceStatus(missing, 'huggingface'), 'found');
  assert.equal(dialog.getMissingSourceStatus(missing, 'civarchive'), 'idle');
  assert.equal(dialog.hasMissingSourceSearchAttempt(missing, 'civitai'), true);
  assert.equal(dialog.hasMissingSourceSearchAttempt(missing, 'huggingface'), false);
});

test('provider failures expose unavailable and rate-limited source statuses', () => {
  const dialog = createDialog();
  const missing = { key: 'missing-key' };
  dialog.searchResultCache.set('missing-key', {
    sourceProgress: {
      civarchive: {
        status: 'error',
        providerState: 'unavailable',
        providerMessage: 'CivArchive may be overloaded or temporarily unavailable.'
      },
      civitai: {
        status: 'error',
        providerState: 'rate_limited',
        providerMessage: 'Rate limit reached.'
      }
    },
    results: {}
  });

  assert.equal(dialog.getMissingSourceStatus(missing, 'civarchive'), 'unavailable');
  assert.equal(dialog.getMissingSourceStatus(missing, 'civitai'), 'rate_limited');
});

test('known local download sources are hidden until local search was attempted', () => {
  const dialog = createDialog();
  const source = { source: 'model_list', url: 'https://example.test/model' };
  const state = { explicitSearchSources: [] };

  assert.equal(dialog.isLocalDatabaseDownloadSource(source), true);
  assert.equal(dialog.isLocalDatabaseDownloadSource({ source: 'POPULAR' }), true);
  assert.equal(dialog.isLocalDatabaseDownloadSource({ source: 'model-list' }), true);
  assert.equal(dialog.shouldDisplayKnownDownloadSource({}, source, state), false);
  assert.equal(
    dialog.shouldDisplayKnownDownloadSource({}, source, { explicitSearchSources: ['local'] }),
    true
  );
  assert.equal(
    dialog.shouldDisplayKnownDownloadSource({}, { source: 'civitai', url: source.url }, state),
    true
  );
});

test('custom provider results use normalized source identities', () => {
  const dialog = createDialog();
  const missing = { download_source: null };
  const state = {
    results: {
      custom: [{ source: 'CivArchive', url: 'https://example.test/archive' }],
    },
  };

  assert.equal(dialog.getMissingSourceResultStatus(missing, 'civarchive', state), 'found');
});

test('search result status and missing model counters expose stable state', () => {
  const dialog = createDialog();

  assert.equal(dialog.getSearchResultStatusLevel([{ confidence: 100 }]), 'exact');
  assert.equal(dialog.getSearchResultStatusLevel([{ match_type: 'similar' }]), 'partial');
  assert.equal(dialog.getSearchResultStatusLevel([{ url: 'https://example.test/model' }]), 'found');
  assert.equal(dialog.getSearchResultStatusLevel([]), '');
  assert.equal(dialog.hasRenderableSearchState({ results: { popular: { url: 'x' } } }), true);
  assert.equal(dialog.hasRenderableSearchState({}), false);

  const resolved = { __isExistingResolved: true };
  assert.equal(dialog.isMissingModelResolved(resolved), true);
  assert.equal(dialog.isAutoDownloadModel({ auto_download_candidate: true }), true);
  assert.equal(dialog.getResolvedMissingCount([resolved, {}, { __isExistingResolved: true }]), 2);
});

test('category mismatch handling in getBestLocalMatch and summary stats', () => {
  const dialog = createDialog();
  const missingModel = {
    matches: [
      { confidence: 100, category_mismatch: true, path: '/loras/model.safetensors' },
      { confidence: 90, category_mismatch: false, path: '/checkpoints/model.safetensors' },
    ]
  };

  // Non-mismatch is prioritized over category mismatch
  const best = dialog.getBestLocalMatch(missingModel, 70);
  assert.equal(best.category_mismatch, false);
  assert.equal(best.confidence, 90);

  // When only mismatch exists, it returns the mismatch
  const mismatchOnly = {
    matches: [
      { confidence: 100, category_mismatch: true, path: '/loras/model.safetensors' },
    ]
  };
  assert.equal(dialog.getBestLocalMatch(mismatchOnly, 70).category_mismatch, true);

  // When excludeMismatch: true is specified, mismatch is completely excluded
  assert.equal(dialog.getBestLocalMatch(mismatchOnly, 70, { excludeMismatch: true }), null);

  // An exact 100% match with category_mismatch is counted as partial, not exact, in summary stats
  const missingModels = [
    { matches: [{ confidence: 100, category_mismatch: true }] },
    { matches: [{ confidence: 100, category_mismatch: false }] },
  ];
  const stats = dialog.getMissingModelSummaryStats(missingModels);
  assert.equal(stats.exact, 1);
  assert.equal(stats.partial, 1);
  assert.equal(stats.none, 0);
});

test('Bad type and Bad folder warnings count as partial instead of exact in summary stats', () => {
  const dialog = {
    ...createDialog(),
    getLocalMatchBadTypeWarning: (missing) => (missing.badType ? { tooltip: 'Bad type' } : null),
    getLocalMatchBadFolderWarning: (missing) => (missing.badFolder ? { tooltip: 'Bad folder' } : null),
  };
  const missingModels = [
    { badType: false, badFolder: false, matches: [{ confidence: 100 }] },
    { badType: true, badFolder: false, matches: [{ confidence: 100 }] },
    { badType: false, badFolder: true, matches: [{ confidence: 100 }] },
  ];
  assert.deepEqual(dialog.getMissingModelSummaryStats(missingModels), {
    exact: 1,
    partial: 2,
    none: 0,
  });
});

