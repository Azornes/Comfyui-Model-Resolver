import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const resolveDownloadMethodsSource = fs.readFileSync(
  path.join(__dirname, '..', 'web', 'resolver', 'actions', 'resolve_download_methods.js'),
  'utf8',
);

function extractGetBestDownloadSource() {
  const start = resolveDownloadMethodsSource.indexOf('getBestDownloadSourceForMissing(missing) {');
  const end = resolveDownloadMethodsSource.indexOf('\n    getBatchSearchTargets(mode)', start);
  assert.ok(start !== -1 && end > start, 'Expected to locate getBestDownloadSourceForMissing');
  const body = resolveDownloadMethodsSource
    .slice(start, end)
    .trim()
    .replace(/,\s*$/, '')
    .replace('getBestDownloadSourceForMissing(missing)', 'function getBestDownloadSourceForMissing(missing)');
  return eval(`(function(missing) {
    const getModelCardUrl = (u) => u;
    return (${body}).call(this, missing);
  })`);
}

test('getBestDownloadSourceForMissing skips removed workflow-url download_source and falls back to remaining search results', () => {
  const getBestDownloadSourceForMissing = extractGetBestDownloadSource();
  const brokenWorkflowUrl = 'https://huggingface.co/broken/repo/resolve/main/broken.safetensors';
  const fallbackHfUrl = 'https://huggingface.co/valid/repo/resolve/main/fallback.safetensors';

  const missing = {
    original_path: 'broken.safetensors',
    category: 'checkpoints',
    download_source: {
      source: 'huggingface',
      url_source: 'workflow',
      url: brokenWorkflowUrl,
      filename: 'broken.safetensors',
      directory: 'checkpoints',
    },
  };

  const searchResultCache = new Map([
    [
      'missing:broken.safetensors',
      {
        removedSearchResultKeys: [`workflow-url:${brokenWorkflowUrl}`],
        results: {
          huggingface: {
            name: 'Valid Fallback',
            filename: 'fallback.safetensors',
            download_url: fallbackHfUrl,
            url: 'https://huggingface.co/valid/repo',
            match_type: 'exact',
            confidence: 95,
          },
        },
      },
    ],
  ]);

  const dialog = {
    searchResultCache,
    getMissingSearchKey: () => 'missing:broken.safetensors',
    getFilenameFromPath: (p) => String(p).split(/[\\/]/).pop(),
  };

  const best = getBestDownloadSourceForMissing.call(dialog, missing);
  assert.equal(best?.url, fallbackHfUrl);
  assert.equal(best?.filename, 'fallback.safetensors');

  searchResultCache.set('missing:broken.safetensors', {
    removedSearchResultKeys: [`workflow-url:${brokenWorkflowUrl}`],
    results: {},
  });
  assert.equal(getBestDownloadSourceForMissing.call(dialog, missing), null);
});

test('getBestDownloadSourceForMissing skips removed lora-archive and model-list download_source entries', () => {
  const getBestDownloadSourceForMissing = extractGetBestDownloadSource();
  const archiveUrl = 'https://civitai.com/api/download/models/4242';
  const modelListUrl = 'https://huggingface.co/org/repo/resolve/main/ml.safetensors';

  const searchResultCache = new Map();
  const dialog = {
    searchResultCache,
    getMissingSearchKey: (m) => `missing:${m.original_path}`,
    getFilenameFromPath: (p) => String(p).split(/[\\/]/).pop(),
  };

  const archiveMissing = {
    original_path: 'archive_only.safetensors',
    category: 'loras',
    download_source: {
      source: 'lora_manager_archive',
      url: archiveUrl,
      filename: 'archive_only.safetensors',
      directory: 'loras',
    },
  };
  searchResultCache.set('missing:archive_only.safetensors', {
    removedSearchResultKeys: [`lora-archive:${archiveUrl}`],
    results: {},
  });
  assert.equal(getBestDownloadSourceForMissing.call(dialog, archiveMissing), null);

  const modelListMissing = {
    original_path: 'modellist_only.safetensors',
    category: 'checkpoints',
    download_source: {
      source: 'model_list',
      url: modelListUrl,
      filename: 'modellist_only.safetensors',
      directory: 'checkpoints',
    },
  };
  searchResultCache.set('missing:modellist_only.safetensors', {
    removedSearchResultKeys: [`model-list:${modelListUrl}`],
    results: {},
  });
  assert.equal(getBestDownloadSourceForMissing.call(dialog, modelListMissing), null);
});
