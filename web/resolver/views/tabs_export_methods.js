import { copyTextToClipboard, escapeHtml, safeStorage } from "../utils/html_utils.js";
import { getSvgIcon } from "../../utils/icon_utils.js";
import { app } from "../../../../../scripts/app.js";
import { api } from "../../../../../scripts/api.js";

const EXPORT_CATEGORY_LABELS = {
    diffusion_models: 'Diffusion Models',
    unet: 'UNet',
    checkpoints: 'Checkpoints',
    loras: 'LoRAs',
    text_encoders: 'Text Encoders',
    clip: 'CLIP',
    clip_vision: 'CLIP Vision',
    vae: 'VAE',
    controlnet: 'ControlNet',
    upscale_models: 'Upscale Models',
    embeddings: 'Embeddings',
    ipadapter: 'IP-Adapter',
    style_models: 'Style Models',
    unknown: 'Other'
};

const EXPORT_SOURCE_LABELS = {
    workflow: 'from workflow',
    hf_index: 'HuggingFace',
    huggingface: 'HuggingFace',
    civitai: 'CivitAI',
    model_list: 'ComfyUI-Manager list',
    popular: 'curated list',
    civarchive: 'CivArchive',
    civitai_hash: 'CivitAI · hash',
    hf_hash: 'HuggingFace · hash',
    civitai_metadata: 'CivitAI · saved metadata',
    huggingface_metadata: 'HuggingFace · saved metadata',
    civarchive_metadata: 'CivArchive · saved metadata',
    model_list_metadata: 'ComfyUI-Manager · saved metadata',
    popular_metadata: 'curated list · saved metadata',
    saved_metadata: 'saved metadata',
    manual: 'entered by you'
};

export const tabsExportMethods = {
    findLiveNodes(res) {
        if (!app?.graph) return [];
        const results = [];
        const resolveNode = (graph, id) => {
            if (!graph || id == null) return null;
            return graph.getNodeById?.(id)
                || (Number.isFinite(Number(id)) ? graph.getNodeById?.(Number(id)) : null);
        };

        if (res.is_top_level === false && res.subgraph_id) {
            const stack = [app.graph];
            const seen = new Set();
            while (stack.length) {
                const graph = stack.pop();
                if (!graph || seen.has(graph)) continue;
                seen.add(graph);

                if (graph.id === res.subgraph_id) {
                    const node = resolveNode(graph, res.node_id);
                    if (node) results.push(node);
                }

                for (const n of (graph.nodes || graph._nodes || [])) {
                    if (n?.subgraph) stack.push(n.subgraph);
                }
            }
        } else {
            const node = resolveNode(app.graph, res.node_id);
            if (node) results.push(node);
        }

        return results;
    },

    getExportEntrySha256(entry, workflow = null) {
        const direct = String(entry?.workflow_sha256 || entry?.sha256 || '').trim().toLowerCase();
        if (direct) return direct;

        const originalPath = String(entry?.original_path || entry?.name || entry?.filename || '').trim();
        const normalizedPath = originalPath.replace(/\\/g, '/');
        const basename = normalizedPath.split('/').pop() || normalizedPath;
        const candidates = [originalPath, normalizedPath, basename].filter(Boolean);

        const hashOwner = typeof window !== 'undefined' ? window.__ModelResolverWorkflowHashMetadataOwner : null;
        const cache = this.workflowHashMetadataCache || hashOwner?.workflowHashMetadataCache;
        if (cache && typeof cache === 'object') {
            for (const candidate of candidates) {
                const hit = cache.by_path?.[candidate];
                const sha = String(hit?.sha256 || '').trim().toLowerCase();
                if (sha) return sha;
            }
            if (Array.isArray(cache.models)) {
                const match = cache.models.find((m) => candidates.includes(String(m?.path || '').trim())
                    || candidates.includes(String(m?.filename || '').trim()));
                const sha = String(match?.sha256 || '').trim().toLowerCase();
                if (sha) return sha;
            }
        }

        const embedded = workflow?.extra?.model_resolver_hashes;
        if (embedded && typeof embedded === 'object') {
            for (const candidate of candidates) {
                const hit = embedded.by_path?.[candidate];
                const sha = String(hit?.sha256 || '').trim().toLowerCase();
                if (sha) return sha;
            }
            if (Array.isArray(embedded.models)) {
                const match = embedded.models.find((m) => candidates.includes(String(m?.path || '').trim())
                    || candidates.includes(String(m?.filename || '').trim()));
                const sha = String(match?.sha256 || '').trim().toLowerCase();
                if (sha) return sha;
            }
        }

        return '';
    },

    formatExportFilename(pathValue, maxLength = 60) {
        const full = String(pathValue || '').replace(/\\/g, '/');
        if (full.length <= maxLength) return { display: full, full };
        const parts = full.split('/');
        const filename = parts.pop() || '';
        if (filename.length >= maxLength) {
            return {
                display: filename.slice(0, maxLength - 3) + '...',
                full
            };
        }
        return {
            display: '.../' + filename,
            full
        };
    },

    splitExportPath(pathValue) {
        const full = String(pathValue || '').replace(/\\/g, '/');
        const parts = full.split('/');
        const filename = parts.pop() || full;
        const folder = parts.length ? parts.join('/') + '/' : '';
        return { filename, folder, full };
    },

    formatExportCategoryLabel(category) {
        const key = String(category || 'unknown').trim().toLowerCase();
        if (EXPORT_CATEGORY_LABELS[key]) {
            return EXPORT_CATEGORY_LABELS[key];
        }
        return key
            .replace(/[_-]+/g, ' ')
            .replace(/\b\w/g, (ch) => ch.toUpperCase()) || 'Other';
    },

    extractExportFullPath(item) {
        const direct = String(item?.full_path || item?.path || item?.resolved_path || '').trim();
        if (direct) return direct;

        const matches = Array.isArray(item?.matches) ? item.matches : [];
        for (const match of matches) {
            if (!match) continue;
            const isExact = Boolean(
                item?.__isExistingResolved
                || match.match_type === 'exact'
                || (typeof match.confidence === 'number' && match.confidence >= 100)
            );
            if (!isExact) continue;
            const matchPath = String(
                match.model?.path
                || match.model?.resolved_path
                || match.path
                || match.resolved_path
                || ''
            ).trim();
            if (matchPath) return matchPath;
        }
        return '';
    },

    getExportNodeRefIdentity(ref) {
        if (!ref || ref.node_id == null) return '';
        return `${ref.subgraph_id || ''}|${ref.node_id}|${ref.widget_index ?? ''}`;
    },

    mergeExportNodeRefs(existingRefs = [], newRefs = []) {
        const merged = [...existingRefs];
        const seen = new Set(merged.map((ref) => this.getExportNodeRefIdentity(ref)).filter(Boolean));
        for (const ref of newRefs) {
            const id = this.getExportNodeRefIdentity(ref);
            if (id && seen.has(id)) continue;
            if (id) seen.add(id);
            merged.push(ref);
        }
        return merged;
    },

    describeExportSource(link) {
        if (!link || !link.url) return '';
        const label = EXPORT_SOURCE_LABELS[link.url_source] || EXPORT_SOURCE_LABELS[link.source] || link.source || '';
        return `${label}${link.match_type === 'hash' && !label.includes('hash') ? ' · hash match' : ''}`;
    },

    formatExportUrlHostHint(url) {
        const raw = String(url || '').trim();
        if (!raw) return '';
        try {
            const parsed = new URL(raw);
            const parts = parsed.pathname.split('/').filter(Boolean);
            const host = parsed.hostname.replace(/^www\./, '');
            if (host.includes('huggingface.co') && parts.length >= 2) {
                return `${parts[0]}/${parts[1]}`;
            }
            if (host.includes('civitai.com')) {
                const fileId = parsed.searchParams.get('fileId');
                const modelId = parts[parts.length - 1];
                if (modelId) {
                    return fileId ? `civitai #${modelId} (${fileId})` : `civitai #${modelId}`;
                }
            }
            const tail = parts.slice(0, 2).join('/');
            return tail ? `${host}/${tail}` : host;
        } catch {
            return raw.length > 36 ? `${raw.slice(0, 33)}...` : raw;
        }
    },

    mergeExportLinkAlternatives(existingAlternatives = [], incomingLinks = []) {
        const merged = [];
        const seen = new Set();
        const addCandidate = (cand) => {
            if (!cand || !cand.url) return;
            const url = String(cand.url).trim();
            if (!url || seen.has(url)) return;
            seen.add(url);
            merged.push({
                url,
                source: cand.source || '',
                url_source: cand.url_source || '',
                match_type: cand.match_type || ''
            });
        };
        for (const item of [...existingAlternatives, ...incomingLinks]) {
            if (!item) continue;
            if (Array.isArray(item.alternatives)) {
                item.alternatives.forEach(addCandidate);
            }
            addCandidate(item);
        }
        return merged;
    },

    buildExportAlternativesHtml(index, link, activeUrl = '') {
        const alts = Array.isArray(link?.alternatives) ? link.alternatives : [];
        const normalizedActive = String(activeUrl || link?.url || '').trim();
        const hasMultiple = alts.length > 1 || (alts.length === 1 && normalizedActive && alts[0].url !== normalizedActive);
        if (!hasMultiple) return '';

        const chips = alts.map((alt, altIdx) => {
            const isActive = alt.url === normalizedActive;
            const label = this.describeExportSource(alt) || 'link';
            const hint = this.formatExportUrlHostHint(alt.url);
            return `
                <div class="mr-export-alt-chip ${isActive ? 'is-active' : ''}">
                    <button type="button" class="mr-export-alt-btn" data-export-alt-select="${index}" data-export-alt-idx="${altIdx}" title="${escapeHtml(alt.url)}">
                        <span class="mr-export-alt-source">${escapeHtml(label)}</span>
                        ${hint ? `<span class="mr-export-alt-host">${escapeHtml(hint)}</span>` : ''}
                    </button>
                    <button type="button" class="mr-export-alt-remove" data-export-alt-remove="${index}" data-export-alt-idx="${altIdx}" title="Remove this link option" aria-label="Remove alternative link">×</button>
                </div>
            `;
        }).join('');

        return `<span class="mr-export-alts-label">Sources (${alts.length}):</span>${chips}`;
    },

    getExportSourceBadgeTone(link, isPending = false) {
        if (isPending && !link?.url) return 'is-pending';
        if (!link?.url) return 'is-missing';
        const src = link.url_source || link.source || '';
        if (src === 'manual') return 'is-manual';
        if (src === 'workflow') return 'is-workflow';
        return 'is-found';
    },

    collectExportModels(entries, inputOf) {
        const keyOf = (entry) => `${entry.category}|${entry.original_path}`;
        return entries.map((entry, index) => {
            const url = (inputOf(index)?.value || '').trim();
            const link = this.exportLinks?.[keyOf(entry)];
            const alternatives = Array.isArray(link?.alternatives) ? link.alternatives : [];
            const alternative_urls = url
                ? alternatives
                    .filter((alt) => alt?.url && alt.url !== url)
                    .map((alt) => ({
                        url: alt.url,
                        label: this.describeExportSource(alt) || this.formatExportUrlHostHint(alt.url)
                    }))
                : [];
            return {
                entry,
                name: entry.original_path,
                directory: entry.category,
                url,
                alternative_urls
            };
        });
    },

    async buildExportMarkdown(models) {
        const payload = {
            models: models.map(({ name, url, directory, alternative_urls }) => ({
                name,
                url,
                directory,
                ...(Array.isArray(alternative_urls) && alternative_urls.length ? { alternative_urls } : {})
            }))
        };
        const data = this.fetchJson
            ? await this.fetchJson('/model_resolver/export/markdown', {
                method: 'POST',
                body: JSON.stringify(payload)
            }, 'Build export markdown')
            : await (await api.fetchApi('/model_resolver/export/markdown', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            })).json();
        return data?.markdown || '';
    },

    renderExportEmptyState(options = {}) {
        if (typeof this.renderEmptyState === 'function') {
            return this.renderEmptyState(options);
        }
        const title = escapeHtml(options.title || '');
        const description = escapeHtml(options.description || '');
        const tone = options.tone || (options.loading ? 'loading' : 'muted');
        const iconHtml = options.loading
            ? '<span class="mr-empty-state-spinner" aria-hidden="true"></span>'
            : `<span class="mr-empty-state-icon-glyph" aria-hidden="true">${getSvgIcon(options.icon || 'info', 'currentColor')}</span>`;
        return `
            <div class="mr-empty-state mr-empty-state--${escapeHtml(tone)}">
                <div class="mr-empty-state-card">
                    <div class="mr-empty-state-icon">${iconHtml}</div>
                    ${title ? `<h3 class="mr-empty-state-title">${title}</h3>` : ''}
                    ${description ? `<p class="mr-empty-state-description">${description}</p>` : ''}
                </div>
            </div>
        `;
    },

    async loadExportTab(workflow = null) {
        if (!this.contentElement) return;

        if (this.autoResolveButton) this.autoResolveButton.style.display = 'none';
        if (this.downloadAllButton) this.downloadAllButton.style.display = 'none';
        this.contentElement.style.overflowY = 'hidden';

        workflow = workflow || this.getCurrentWorkflow();
        if (!workflow) {
            this.contentElement.innerHTML = this.renderExportEmptyState({
                icon: 'workflow',
                title: 'No workflow loaded',
                description: 'Please load a workflow in ComfyUI first to inspect and export its model links.',
                tone: 'muted'
            });
            return;
        }

        // Collect all models: missing models and loaded models
        const missing = Array.isArray(this.missingModels) ? this.missingModels : [];

        const workflowSignature = this.getWorkflowSignature?.(workflow);
        let loadedModelsData = this.getCachedLoadedModelsForSignature?.(workflowSignature);
        if (!loadedModelsData && this.workflowLoadedModelCaches) {
            const queueKey = this.getWorkflowKey ? this.getWorkflowKey(workflow) : this.getWorkflowScopedQueueKey?.();
            const cached = queueKey ? this.workflowLoadedModelCaches.get(queueKey) : null;
            if (cached?.data?.loaded_models) {
                loadedModelsData = cached.data;
            } else if (Array.isArray(cached?.models)) {
                loadedModelsData = { loaded_models: cached.models };
            }
        }
        if (!loadedModelsData && Array.isArray(this.cachedLoadedModelsData?.loaded_models)) {
            loadedModelsData = this.cachedLoadedModelsData;
        }

        if (!loadedModelsData) {
            if (this.contentElement) {
                this.contentElement.innerHTML = this.renderExportEmptyState({
                    loading: true,
                    tone: 'loading',
                    title: 'Scanning workflow models...',
                    description: 'Collecting model references and saved download links.'
                });
            }
            try {
                loadedModelsData = this.fetchJson
                    ? await this.fetchJson(
                        '/model_resolver/loaded',
                        {
                            method: 'POST',
                            body: JSON.stringify({ workflow })
                        },
                        'Scan workflow models for export'
                    )
                    : await (await api.fetchApi('/model_resolver/loaded', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ workflow })
                    })).json();

                if (loadedModelsData && workflowSignature) {
                    this.cachedLoadedModelsSignature = workflowSignature;
                    this.cachedLoadedModelsData = loadedModelsData;
                    this.saveLoadedModelsCacheForActiveWorkflow?.();
                }
            } catch (error) {
                console.warn('Model Resolver: failed to fetch loaded models for export', error);
            }
        }

        if (this.activeTab !== 'export' || !this.contentElement) return;

        const loadedInventory = Array.isArray(loadedModelsData?.loaded_models)
            ? loadedModelsData.loaded_models
            : (Array.isArray(loadedModelsData?.models) ? loadedModelsData.models : []);

        const entries = [];
        const entriesByKey = new Map();

        const collectItemCandidateLinks = (item) => {
            const list = [];
            if (item?.workflow_url) {
                list.push({
                    url: item.workflow_url,
                    source: 'workflow',
                    url_source: 'workflow',
                    match_type: 'exact'
                });
            }
            if (item?.download_url) {
                list.push({
                    url: item.download_url,
                    source: item.source || 'metadata',
                    url_source: item.url_source || 'saved_metadata',
                    match_type: 'metadata'
                });
            }
            if (Array.isArray(item?.alternatives)) {
                list.push(...item.alternatives);
            }
            return list;
        };

        const toNodeRefs = (item, fallbackPath) => (item.all_node_refs || [item]).map((ref) => ({
            ...ref,
            original_path: ref.original_path || fallbackPath
        }));

        const mergeEntry = (existing, item, fullPath, originalPath) => {
            const existingRefs = existing.all_node_refs || [existing];
            const newRefs = toNodeRefs(item, originalPath);
            existing.all_node_refs = this.mergeExportNodeRefs(existingRefs, newRefs);
            if (!existing.full_path && fullPath) existing.full_path = fullPath;

            // Prefer path with subfolder (e.g. "MINIMAXH3/model.safetensors" over bare "model.safetensors")
            const existingHasFolder = existing.original_path.includes('/') || existing.original_path.includes('\\');
            const incomingHasFolder = originalPath.includes('/') || originalPath.includes('\\');
            if (!existingHasFolder && incomingHasFolder) {
                existing.original_path = originalPath;
                entriesByKey.set(`${existing.category}|${originalPath}`, existing);
            }

            if (!existing.workflow_url && item.workflow_url) existing.workflow_url = item.workflow_url;
            if (!existing.workflow_sha256 && item.workflow_sha256) existing.workflow_sha256 = item.workflow_sha256;
            if (!existing.sha256 && item.sha256) existing.sha256 = item.sha256;
            if (!existing.download_url && item.download_url) existing.download_url = item.download_url;
            if (!existing.source_url && item.source_url) existing.source_url = item.source_url;
            if (!existing.source && item.source) existing.source = item.source;
            if (!existing.url_source && item.url_source) existing.url_source = item.url_source;
            existing.candidate_links = this.mergeExportLinkAlternatives(
                existing.candidate_links,
                collectItemCandidateLinks(item)
            );
        };

        const addOrMergeItem = (item, { fromMissing = false } = {}) => {
            const originalPath = item.original_path || item.name || item.filename || '';
            const category = item.category || 'unknown';
            if (!originalPath) return;

            const key = `${category}|${originalPath}`;
            const fullPath = this.extractExportFullPath(item);
            const normalizedFullPath = fullPath ? fullPath.replace(/\\/g, '/').toLowerCase() : '';

            let existing = entriesByKey.get(key);
            if (!existing) {
                const itemBasename = this.splitExportPath(originalPath).filename.toLowerCase();
                const itemRefs = item.all_node_refs || [item];
                const itemRefIds = new Set(itemRefs.map((ref) => this.getExportNodeRefIdentity(ref)).filter(Boolean));

                existing = entries.find((entry) => {
                    if ((entry.category || 'unknown') !== category) return false;
                    // Same resolved physical file on disk in the same category
                    if (normalizedFullPath && entry.full_path
                        && entry.full_path.replace(/\\/g, '/').toLowerCase() === normalizedFullPath) {
                        return true;
                    }
                    if (!fromMissing) return false;
                    const entryBasename = this.splitExportPath(entry.original_path).filename.toLowerCase();
                    if (entryBasename !== itemBasename) return false;
                    if (itemRefIds.size === 0) return false;
                    return (entry.all_node_refs || [entry]).some((ref) => {
                        const id = this.getExportNodeRefIdentity(ref);
                        return id && itemRefIds.has(id);
                    });
                });
            }

            if (existing) {
                mergeEntry(existing, item, fullPath, originalPath);
                return;
            }

            const entry = {
                ...item,
                original_path: originalPath,
                category: category,
                full_path: fullPath,
                all_node_refs: this.mergeExportNodeRefs([], toNodeRefs(item, originalPath)),
                candidate_links: this.mergeExportLinkAlternatives([], collectItemCandidateLinks(item))
            };
            entriesByKey.set(key, entry);
            entries.push(entry);
        };

        for (const item of loadedInventory) {
            addOrMergeItem(item, { fromMissing: false });
        }
        for (const item of missing) {
            addOrMergeItem(item, { fromMissing: true });
        }

        entries.sort((a, b) => (a.category || '').localeCompare(b.category || '')
            || (a.original_path || '').localeCompare(b.original_path || ''));

        if (entries.length === 0) {
            this.contentElement.innerHTML = this.renderExportEmptyState({
                icon: 'box',
                title: 'No model references found',
                description: 'No model references were found in the current workflow.',
                tone: 'muted'
            });
            return;
        }

        const exportScopeKey = workflowSignature || '__default__';
        this.exportLinksByWorkflow = this.exportLinksByWorkflow || new Map();
        if (!this.exportLinksByWorkflow.has(exportScopeKey)) {
            if (this.exportLinksByWorkflow.size >= 32) {
                const oldestKey = this.exportLinksByWorkflow.keys().next().value;
                this.exportLinksByWorkflow.delete(oldestKey);
            }
            this.exportLinksByWorkflow.set(exportScopeKey, {});
        }
        this.exportLinks = this.exportLinksByWorkflow.get(exportScopeKey);
        const keyOf = (entry) => `${entry.category}|${entry.original_path}`;
        for (const entry of entries) {
            const key = keyOf(entry);
            const cached = this.exportLinks[key];
            if (entry.workflow_url && (!cached || (cached.source !== 'manual' && !cached.url))) {
                delete this.exportLinks[key];
            } else if (cached && Array.isArray(entry.candidate_links) && entry.candidate_links.length) {
                cached.alternatives = this.mergeExportLinkAlternatives(cached.alternatives, entry.candidate_links);
            }
        }

        const describe = (link) => this.describeExportSource(link);

        const loadOption = (name) => {
            try {
                const stored = safeStorage
                    ? safeStorage.getItem(`ModelResolver.export.${name}`)
                    : localStorage.getItem(`ModelResolver.export.${name}`);
                return stored !== 'false';
            } catch {
                return true;
            }
        };

        const grouped = new Map();
        entries.forEach((entry, index) => {
            const category = entry.category || 'unknown';
            if (!grouped.has(category)) grouped.set(category, []);
            grouped.get(category).push({ entry, index });
        });

        let html = `
            <div class="mr-export-shell">
                <div class="mr-export-toolbar">
                    <div class="mr-export-toolbar-left">
                        <div class="mr-export-title-row">
                            <span class="mr-export-title">Workflow model links</span>
                            <span class="mr-tooltip-badge" data-tooltip="Links are looked up automatically. Paste any missing URL, then apply to embed links into the open workflow." aria-label="Export help">?</span>
                        </div>
                        <div class="mr-export-filters" role="group" aria-label="Filter export models">
                            <button type="button" class="mr-btn-filter active" data-export-filter="all">
                                All <span class="mr-export-filter-count" data-export-count-all>${entries.length}</span>
                            </button>
                            <button type="button" class="mr-btn-filter" data-export-filter="missing">
                                Missing <span class="mr-export-filter-count" data-export-count-missing>0</span>
                            </button>
                        </div>
                    </div>
                    <div class="mr-export-toolbar-right">
                        <div class="mr-export-summary" data-export-summary></div>
                        <div class="mr-export-toolbar-actions">
                            <button type="button" class="mr-btn mr-btn-secondary mr-btn-sm" data-export-hash-all title="Hash local models that are missing a link and look them up">
                                ${getSvgIcon('hash', 'currentColor', 'mr-export-btn-icon')}
                                <span>Hash missing</span>
                            </button>
                            <button type="button" class="mr-btn mr-btn-secondary mr-btn-sm" data-export-copy-md title="Copy the Markdown model links list to clipboard">
                                ${getSvgIcon('copy', 'currentColor', 'mr-export-btn-icon')}
                                <span>Copy Markdown</span>
                            </button>
                        </div>
                    </div>
                </div>
                <div class="mr-export-scroll mr-scrollable">
                    <div class="mr-export-list">
        `;

        for (const [category, groupItems] of grouped.entries()) {
            const categoryLabel = this.formatExportCategoryLabel(category);
            html += `
                <section class="mr-export-group mr-model-section" data-export-group="${escapeHtml(category)}">
                    <div class="mr-export-group-header mr-model-section-header">
                        <div class="mr-model-section-heading">
                            <span class="mr-model-section-title">${escapeHtml(categoryLabel)}</span>
                            <span class="mr-model-count-pill" data-export-group-count>${groupItems.length}</span>
                        </div>
                    </div>
                    <div class="mr-export-group-rows">
            `;

            for (const { entry, index } of groupItems) {
                const key = keyOf(entry);
                const isCached = key in this.exportLinks;
                const link = this.exportLinks[key];
                const isPending = !isCached;
                const parts = this.splitExportPath(entry.original_path);
                const hasFullPath = Boolean(entry.full_path);
                const nodeCount = Array.isArray(entry.all_node_refs) ? entry.all_node_refs.length : 1;
                const sourceText = link?.url
                    ? describe(link)
                    : (isPending ? 'Looking up...' : 'no public link');
                const badgeTone = this.getExportSourceBadgeTone(link, isPending);
                const rowTone = link?.url ? 'is-linked' : (isPending ? 'is-pending' : 'is-missing');
                const hasValidHttpUrl = /^https?:\/\//i.test(link?.url || '');
                const hasUrl = Boolean((link?.url || '').trim());
                const altsHtml = this.buildExportAlternativesHtml(index, link, link?.url || '');

                html += `
                    <div class="mr-export-row ${rowTone}" data-export-row="${index}">
                        <div class="mr-export-row-head">
                            <div class="mr-export-identity">
                                <span class="mr-export-status-dot" aria-hidden="true"></span>
                                <div class="mr-export-name-wrap">
                                    <div class="mr-export-name" title="${escapeHtml(parts.full)}">${escapeHtml(parts.filename)}</div>
                                    ${(parts.folder || nodeCount > 1 || !hasFullPath) ? `
                                        <div class="mr-export-meta">
                                            ${parts.folder ? `<span class="mr-export-subpath" title="${escapeHtml(parts.full)}">${escapeHtml(parts.folder)}</span>` : ''}
                                            ${nodeCount > 1 ? `<span class="mr-export-meta-pill">${nodeCount} nodes</span>` : ''}
                                            ${!hasFullPath ? `<span class="mr-export-meta-pill is-muted" title="File is not available on disk at a resolved local path">Not on disk</span>` : ''}
                                        </div>
                                    ` : ''}
                                </div>
                            </div>
                            <span class="mr-export-source ${badgeTone}" data-export-source="${index}">${escapeHtml(sourceText)}</span>
                        </div>
                        <div class="mr-export-row-url">
                            <input class="mr-input mr-export-input" data-export-url="${index}" type="url" placeholder="${isPending ? 'Looking up...' : 'Paste a download URL'}" value="${escapeHtml(link?.url || '')}">
                            <div class="mr-export-col-actions">
                                ${hasFullPath ? `
                                    <button type="button" class="mr-btn mr-btn-secondary mr-btn-sm mr-export-hash-btn" data-export-hash="${index}" title="Hash the local file and look it up on HuggingFace, CivitAI and CivArchive">
                                        ${getSvgIcon('hash', 'currentColor', 'mr-export-btn-icon')}
                                        <span>Find by hash</span>
                                    </button>
                                ` : ''}
                                <button type="button" class="mr-btn mr-btn-secondary mr-btn-sm mr-export-icon-btn" data-export-copy="${index}" title="Copy link" aria-label="Copy link" ${hasUrl ? '' : 'disabled'}>
                                    ${getSvgIcon('copy', 'currentColor', 'mr-export-btn-icon')}
                                </button>
                                <button type="button" class="mr-btn mr-btn-secondary mr-btn-sm mr-export-icon-btn" data-export-open="${index}" title="Open link in a new tab" aria-label="Open link in a new tab" ${hasValidHttpUrl ? '' : 'disabled'}>
                                    ${getSvgIcon('externalLink', 'currentColor', 'mr-export-btn-icon')}
                                </button>
                            </div>
                        </div>
                        <div class="mr-export-alternatives" data-export-alts="${index}" ${altsHtml ? '' : 'style="display: none;"'}>${altsHtml}</div>
                    </div>
                `;
            }

            html += `
                    </div>
                </section>
            `;
        }

        html += `
                        <div class="mr-export-filter-empty mr-empty-state--success" data-export-filter-empty style="display: none;">
                            <div class="mr-empty-state-icon"><span class="mr-empty-state-icon-glyph" aria-hidden="true">${getSvgIcon('circleCheckBig', 'currentColor')}</span></div>
                            <p>All models in this workflow already have links.</p>
                            <button type="button" class="mr-btn mr-btn-secondary mr-btn-sm" data-export-show-all>Show all models</button>
                        </div>
                    </div>
                </div>
                <div class="mr-export-footer-bar">
                    <div class="mr-export-options">
                        <label class="mr-checkbox-label" title="Creates or updates a Markdown Note node listing all workflow model links">
                            <input type="checkbox" data-export-option="note" ${loadOption('note') ? 'checked' : ''}> Add &ldquo;Model links&rdquo; note
                        </label>
                        <label class="mr-checkbox-label" title="Saves model download URLs into each loader node's properties">
                            <input type="checkbox" data-export-option="properties" ${loadOption('properties') ? 'checked' : ''}> Write links into loader nodes
                        </label>
                        <label class="mr-checkbox-label" title="Adds a Model Resolver helper node so ComfyUI Manager recognizes the dependency">
                            <input type="checkbox" data-export-option="node" ${loadOption('node') ? 'checked' : ''}> Add Model Resolver node
                        </label>
                    </div>
                    <div class="mr-export-footer">
                        <button type="button" class="mr-btn mr-btn-primary" data-export-apply>Apply to workflow</button>
                    </div>
                </div>
            </div>
        `;

        this.contentElement.innerHTML = html;

        const rowOf = (index) => this.contentElement.querySelector(`[data-export-row="${index}"]`);
        const inputOf = (index) => this.contentElement.querySelector(`[data-export-url="${index}"]`);
        const sourceOf = (index) => this.contentElement.querySelector(`[data-export-source="${index}"]`);
        const altsOf = (index) => this.contentElement.querySelector(`[data-export-alts="${index}"]`);
        const openBtnOf = (index) => this.contentElement.querySelector(`[data-export-open="${index}"]`);
        const copyBtnOf = (index) => this.contentElement.querySelector(`[data-export-copy="${index}"]`);
        const summaryEl = this.contentElement.querySelector('[data-export-summary]');
        const countAllEl = this.contentElement.querySelector('[data-export-count-all]');
        const countMissingEl = this.contentElement.querySelector('[data-export-count-missing]');
        const hashAllBtn = this.contentElement.querySelector('[data-export-hash-all]');
        const filterEmptyEl = this.contentElement.querySelector('[data-export-filter-empty]');
        let activeFilter = 'all';

        const applyFilter = (nextFilter = activeFilter) => {
            activeFilter = nextFilter;
            this.contentElement.querySelectorAll('[data-export-filter]').forEach((btn) => {
                btn.classList.toggle('active', btn.dataset.exportFilter === activeFilter);
            });

            let visibleTotal = 0;
            this.contentElement.querySelectorAll('[data-export-group]').forEach((group) => {
                const rows = Array.from(group.querySelectorAll('[data-export-row]'));
                let visibleInGroup = 0;
                rows.forEach((row) => {
                    const idx = Number(row.dataset.exportRow);
                    const hasUrl = Boolean((inputOf(idx)?.value || '').trim());
                    const visible = activeFilter === 'all' || !hasUrl;
                    row.style.display = visible ? '' : 'none';
                    if (visible) visibleInGroup++;
                });
                group.style.display = visibleInGroup > 0 ? '' : 'none';
                const countPill = group.querySelector('[data-export-group-count]');
                if (countPill) {
                    countPill.textContent = activeFilter === 'all'
                        ? String(rows.length)
                        : `${visibleInGroup}/${rows.length}`;
                }
                visibleTotal += visibleInGroup;
            });

            if (filterEmptyEl) {
                filterEmptyEl.style.display = (activeFilter === 'missing' && visibleTotal === 0) ? 'flex' : 'none';
            }
        };

        const syncSummaryAndActions = () => {
            let linked = 0;
            let missingCount = 0;
            let pendingCount = 0;
            let hashableMissing = 0;

            entries.forEach((entry, index) => {
                const key = keyOf(entry);
                const url = (inputOf(index)?.value || '').trim();
                const isPending = !(key in this.exportLinks) && !url;
                if (url) {
                    linked++;
                } else if (isPending) {
                    pendingCount++;
                } else {
                    missingCount++;
                    if (entry.full_path) hashableMissing++;
                }
            });

            if (countAllEl) countAllEl.textContent = String(entries.length);
            if (countMissingEl) countMissingEl.textContent = String(missingCount + pendingCount);

            if (summaryEl) {
                const pills = [`<span class="mr-export-summary-pill">${entries.length} model${entries.length === 1 ? '' : 's'}</span>`];
                if (linked > 0) {
                    pills.push(`<span class="mr-export-summary-pill is-linked">${linked} linked</span>`);
                }
                if (missingCount > 0) {
                    pills.push(`<span class="mr-export-summary-pill is-missing">${missingCount} missing</span>`);
                } else if (pendingCount === 0) {
                    pills.push('<span class="mr-export-summary-pill is-linked">All ready</span>');
                }
                if (pendingCount > 0) {
                    pills.push(`<span class="mr-export-summary-pill is-pending">${pendingCount} looking up</span>`);
                }
                summaryEl.innerHTML = pills.join('');
            }

            if (hashAllBtn && !hashAllBtn.dataset.mrBatchRunning) {
                hashAllBtn.disabled = hashableMissing === 0;
            }
        };

        const syncRowState = (index, { isPending = false } = {}) => {
            const row = rowOf(index);
            const input = inputOf(index);
            const sourceEl = sourceOf(index);
            const altsEl = altsOf(index);
            const openBtn = openBtnOf(index);
            const copyBtn = copyBtnOf(index);
            const url = (input?.value || '').trim();
            const link = this.exportLinks[keyOf(entries[index])];
            const tone = this.getExportSourceBadgeTone(url ? (link || { url, source: 'manual' }) : null, isPending);

            if (row) {
                row.classList.remove('is-linked', 'is-missing', 'is-pending');
                row.classList.add(url ? 'is-linked' : (isPending ? 'is-pending' : 'is-missing'));
            }
            if (sourceEl) {
                sourceEl.classList.remove('is-found', 'is-workflow', 'is-manual', 'is-missing', 'is-pending');
                sourceEl.classList.add(tone);
            }
            if (altsEl) {
                const altsHtml = this.buildExportAlternativesHtml(index, link, url);
                altsEl.innerHTML = altsHtml;
                altsEl.style.display = altsHtml ? '' : 'none';
            }
            if (openBtn) {
                openBtn.disabled = !/^https?:\/\//i.test(url);
            }
            if (copyBtn) {
                copyBtn.disabled = !url;
            }
        };

        const setLink = (index, link, { preserveCurrentIfNonEmpty = false } = {}) => {
            const entry = entries[index];
            const key = keyOf(entry);
            const existing = this.exportLinks[key];
            const currentInputUrl = (inputOf(index)?.value || '').trim();
            const shouldKeepCurrent = preserveCurrentIfNonEmpty && Boolean(currentInputUrl);
            const hasExistingAlts = Array.isArray(existing?.alternatives) && existing.alternatives.length > 0;
            const baseAlts = hasExistingAlts ? existing.alternatives : (entry.candidate_links || []);
            const mergedAlts = (!hasExistingAlts && !shouldKeepCurrent && link)
                ? this.mergeExportLinkAlternatives([link], baseAlts)
                : this.mergeExportLinkAlternatives(baseAlts, link ? [link] : []);
            const nextPrimary = shouldKeepCurrent
                ? {
                    ...(existing || { url: currentInputUrl, source: 'manual', url_source: 'manual' }),
                    url: currentInputUrl,
                    alternatives: mergedAlts
                }
                : {
                    ...link,
                    alternatives: mergedAlts
                };

            this.exportLinks[key] = nextPrimary;
            const input = inputOf(index);
            if (input && nextPrimary?.url) input.value = nextPrimary.url;
            if (sourceOf(index)) sourceOf(index).textContent = describe(nextPrimary);
            syncRowState(index);
            syncSummaryAndActions();
        };

        syncSummaryAndActions();

        entries.forEach((entry, index) => {
            inputOf(index)?.addEventListener('input', (e) => {
                const url = e.target.value.trim();
                const existing = this.exportLinks[keyOf(entry)];
                const alternatives = this.mergeExportLinkAlternatives(
                    existing?.alternatives || entry.candidate_links || [],
                    []
                );
                const matchingAlt = alternatives.find((alt) => alt.url === url);
                this.exportLinks[keyOf(entry)] = url
                    ? {
                        ...(matchingAlt || { url, source: 'manual', url_source: 'manual' }),
                        alternatives
                    }
                    : (alternatives.length ? { url: '', source: '', url_source: '', alternatives } : null);
                if (sourceOf(index)) {
                    sourceOf(index).textContent = url ? describe(this.exportLinks[keyOf(entry)]) : 'no public link';
                }
                syncRowState(index);
                syncSummaryAndActions();
            });
        });

        this.contentElement.querySelector('.mr-export-list')?.addEventListener('click', (e) => {
            const selectBtn = e.target.closest?.('[data-export-alt-select]');
            if (selectBtn) {
                const idx = Number(selectBtn.dataset.exportAltSelect);
                const altIdx = Number(selectBtn.dataset.exportAltIdx);
                const entry = entries[idx];
                const link = entry ? this.exportLinks[keyOf(entry)] : null;
                const alt = link?.alternatives?.[altIdx];
                if (alt?.url) {
                    setLink(idx, alt);
                }
                return;
            }
            const removeBtn = e.target.closest?.('[data-export-alt-remove]');
            if (removeBtn) {
                const idx = Number(removeBtn.dataset.exportAltRemove);
                const altIdx = Number(removeBtn.dataset.exportAltIdx);
                const entry = entries[idx];
                const key = entry ? keyOf(entry) : '';
                const link = key ? this.exportLinks[key] : null;
                if (!link || !Array.isArray(link.alternatives)) return;
                const removed = link.alternatives[altIdx];
                const nextAlts = link.alternatives.filter((_, i) => i !== altIdx);
                const currentUrl = (inputOf(idx)?.value || '').trim();
                if (removed && removed.url === currentUrl) {
                    const fallback = nextAlts[0] || null;
                    this.exportLinks[key] = fallback
                        ? { ...fallback, alternatives: nextAlts }
                        : null;
                    if (inputOf(idx)) inputOf(idx).value = fallback?.url || '';
                    if (sourceOf(idx)) {
                        sourceOf(idx).textContent = fallback ? describe(fallback) : 'no public link';
                    }
                } else {
                    link.alternatives = nextAlts;
                }
                syncRowState(idx);
                syncSummaryAndActions();
            }
        });

        this.contentElement.querySelectorAll('[data-export-filter]').forEach((btn) => {
            btn.addEventListener('click', () => {
                applyFilter(btn.dataset.exportFilter || 'all');
            });
        });

        this.contentElement.querySelector('[data-export-show-all]')?.addEventListener('click', () => {
            applyFilter('all');
        });

        this.contentElement.querySelectorAll('[data-export-copy]').forEach((btn) => {
            btn.addEventListener('click', async () => {
                const url = inputOf(btn.dataset.exportCopy)?.value.trim();
                if (!url) return;
                const copied = await copyTextToClipboard(url);
                if (copied) {
                    this.showNotification?.('Link copied to clipboard', 'success');
                } else {
                    this.showNotification?.('Could not copy link', 'error');
                }
            });
        });

        this.contentElement.querySelectorAll('[data-export-open]').forEach((btn) => {
            btn.addEventListener('click', () => {
                const url = inputOf(btn.dataset.exportOpen)?.value.trim();
                if (/^https?:\/\//i.test(url || '')) {
                    window.open(url, '_blank', 'noopener');
                }
            });
        });

        this.contentElement.querySelectorAll('[data-export-hash]').forEach((btn) => {
            btn.addEventListener('click', () => {
                const idx = Number(btn.dataset.exportHash);
                this.exportFindByHash(entries[idx], btn, (link) => {
                    setLink(idx, link, { preserveCurrentIfNonEmpty: true });
                });
            });
        });

        hashAllBtn?.addEventListener('click', async () => {
            const targets = entries
                .map((entry, index) => ({ entry, index }))
                .filter(({ entry, index }) => entry.full_path && !(inputOf(index)?.value || '').trim());
            if (!targets.length) return;

            const originalHtml = hashAllBtn.innerHTML;
            hashAllBtn.dataset.mrBatchRunning = '1';
            hashAllBtn.disabled = true;
            let foundCount = 0;
            try {
                for (let i = 0; i < targets.length; i++) {
                    if (!hashAllBtn.isConnected) return;
                    const { entry, index } = targets[i];
                    const rowBtn = this.contentElement.querySelector(`[data-export-hash="${index}"]`);
                    hashAllBtn.textContent = `Hashing ${i + 1}/${targets.length}...`;
                    if (rowBtn && !rowBtn.disabled) {
                        const found = await this.exportFindByHash(entry, rowBtn, (link) => setLink(index, link));
                        if (found) foundCount++;
                    }
                }
                this.showNotification?.(
                    foundCount
                        ? `Found ${foundCount} link${foundCount === 1 ? '' : 's'} by hash`
                        : 'No additional links found by hash',
                    foundCount ? 'success' : 'info'
                );
            } finally {
                delete hashAllBtn.dataset.mrBatchRunning;
                if (hashAllBtn.isConnected) {
                    hashAllBtn.innerHTML = originalHtml;
                    syncSummaryAndActions();
                }
            }
        });

        const copyMdBtn = this.contentElement.querySelector('[data-export-copy-md]');
        copyMdBtn?.addEventListener('click', async () => {
            const models = this.collectExportModels(entries, inputOf);
            const originalHtml = copyMdBtn.innerHTML;
            copyMdBtn.disabled = true;
            try {
                const markdown = await this.buildExportMarkdown(models);
                if (!markdown) {
                    this.showNotification?.('Nothing to copy', 'info');
                    return;
                }
                const copied = await copyTextToClipboard(markdown);
                if (copied) {
                    this.showNotification?.('Markdown links copied to clipboard', 'success');
                } else {
                    this.showNotification?.('Could not copy Markdown links', 'error');
                }
            } catch (error) {
                this.showNotification?.('Could not build Markdown links: ' + error.message, 'error');
            } finally {
                if (copyMdBtn.isConnected) {
                    copyMdBtn.innerHTML = originalHtml;
                    copyMdBtn.disabled = false;
                }
            }
        });

        this.contentElement.querySelectorAll('[data-export-option]').forEach((box) => {
            box.addEventListener('change', () => {
                const val = box.checked ? 'true' : 'false';
                try {
                    if (safeStorage) {
                        safeStorage.setItem(`ModelResolver.export.${box.dataset.exportOption}`, val);
                    } else {
                        localStorage.setItem(`ModelResolver.export.${box.dataset.exportOption}`, val);
                    }
                } catch {
                    // Ignore localStorage issues
                }
            });
        });

        this.contentElement.querySelector('[data-export-apply]')?.addEventListener('click', async (e) => {
            const applyBtn = e.currentTarget;
            const options = {};
            this.contentElement.querySelectorAll('[data-export-option]').forEach((box) => {
                options[box.dataset.exportOption] = box.checked;
            });
            const models = this.collectExportModels(entries, inputOf);

            applyBtn.disabled = true;
            try {
                await this.applyExport(models, options);
            } finally {
                applyBtn.disabled = false;
            }
        });

        // Look up links for models that do not have one yet
        const pending = entries
            .map((entry, index) => ({ entry, index }))
            .filter(({ entry }) => !(keyOf(entry) in this.exportLinks));

        if (pending.length === 0) {
            entries.forEach((_, index) => {
                if (inputOf(index)) inputOf(index).placeholder = 'Paste a download URL';
            });
            return;
        }

        try {
            const lookupModels = pending.map(({ entry }) => ({
                filename: entry.original_path,
                category: entry.category,
                existing_url: entry.workflow_url || '',
                sha256: this.getExportEntrySha256(entry, workflow),
                full_path: entry.full_path || ''
            }));
            const result = this.fetchJson
                ? await this.fetchJson('/model_resolver/export/lookup', {
                    method: 'POST',
                    body: JSON.stringify({ models: lookupModels })
                }, 'Export link lookup')
                : await (await api.fetchApi('/model_resolver/export/lookup', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ models: lookupModels })
                })).json();

            if (this.activeTab !== 'export' || !this.contentElement?.isConnected) return;
            (result?.links || []).forEach((link, i) => {
                const target = pending[i];
                if (!target) return;
                const { entry, index } = target;
                const input = inputOf(index);
                if (input && input.value.trim()) {
                    if (link) {
                        setLink(index, link, { preserveCurrentIfNonEmpty: true });
                    }
                    return;
                }
                if (link) {
                    setLink(index, link);
                } else if (Array.isArray(entry.candidate_links) && entry.candidate_links.length) {
                    const fallback = entry.candidate_links[0];
                    setLink(index, { ...fallback, alternatives: entry.candidate_links });
                } else {
                    this.exportLinks[keyOf(entry)] = null;
                    if (sourceOf(index)) {
                        sourceOf(index).textContent = 'no public link';
                    }
                    syncRowState(index);
                }
            });
            syncSummaryAndActions();
        } catch (error) {
            console.error('Model Resolver: link lookup failed:', error);
            pending.forEach(({ index }) => {
                const input = inputOf(index);
                if (input && !input.value.trim()) {
                    if (sourceOf(index)) sourceOf(index).textContent = 'lookup failed';
                    syncRowState(index);
                }
            });
            syncSummaryAndActions();
        } finally {
            entries.forEach((_, index) => {
                if (inputOf(index)) inputOf(index).placeholder = 'Paste a download URL';
            });
        }
    },

    async exportFindByHash(entry, button, onFound) {
        const originalHtml = button.innerHTML;
        button.disabled = true;
        try {
            const data = this.fetchJson
                ? await this.fetchJson('/model_resolver/export/hash', {
                    method: 'POST',
                    body: JSON.stringify({ full_path: entry.full_path })
                }, 'Start export hash')
                : await (await api.fetchApi('/model_resolver/export/hash', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ full_path: entry.full_path })
                })).json();

            if (!data?.job_id) {
                throw new Error(data?.error || 'Could not start hash job');
            }

            while (true) {
                if (!button.isConnected) return false;
                await new Promise((resolve) => setTimeout(resolve, 800));
                if (!button.isConnected) return false;
                const job = this.fetchJson
                    ? await this.fetchJson(`/model_resolver/export/hash/${data.job_id}`, { silent: true }, 'Poll export hash')
                    : await (await api.fetchApi(`/model_resolver/export/hash/${data.job_id}`)).json();
                if (job.status === 'hashing') {
                    button.textContent = `Hashing ${Math.round((job.progress || 0) * 100)}%`;
                } else if (job.status === 'looking_up') {
                    button.textContent = 'Looking up...';
                } else if (job.status === 'done') {
                    if (job.result) {
                        onFound(job.result);
                        button.textContent = '✓ Found';
                        return true;
                    }
                    button.textContent = 'No match';
                    button.title = `SHA-256 ${job.sha256} is not on HuggingFace, CivitAI or CivArchive`;
                    return false;
                } else {
                    throw new Error(job.error || 'Hashing failed');
                }
            }
        } catch (error) {
            console.error('Model Resolver: find by hash failed:', error);
            this.showNotification('Find by hash failed: ' + error.message, 'error');
            button.innerHTML = originalHtml;
            button.disabled = false;
            return false;
        }
    },

    async applyExport(models, options) {
        if (!app?.graph) return;
        const LG = window.LiteGraph;

        let markdown = '';
        if (options.note) {
            try {
                markdown = await this.buildExportMarkdown(models);
            } catch (error) {
                this.showNotification('Could not build the model links note: ' + error.message, 'error');
                return;
            }
        }

        const graph = app.graph;
        const nodes = graph._nodes || graph.nodes || [];
        const minX = nodes.length ? Math.min(...nodes.map((n) => n.pos?.[0] || 0)) : 0;
        const minY = nodes.length ? Math.min(...nodes.map((n) => n.pos?.[1] || 0)) : 0;
        const done = [];

        let note = nodes.find((n) => n.properties?.model_resolver_note);
        graph.beforeChange?.();
        try {
            if (options.note && markdown) {
                if (!note) {
                    note = LG?.createNode('MarkdownNote') || LG?.createNode('Note');
                    if (note) {
                        note.properties = { ...(note.properties || {}), model_resolver_note: true };
                        note.title = 'Model links';
                        note.pos = [minX - 480, minY];
                        note.size = [440, 560];
                        graph.add(note);
                    }
                }
                if (note) {
                    note.color = '#222';
                    note.bgcolor = '#000';
                    if (note.widgets?.[0]) {
                        note.widgets[0].value = markdown;
                    }
                    note.widgets_values = [markdown];
                    done.push('note');
                }
            }

            if (options.properties) {
                let written = 0;
                const activeNamesByNode = new Map();
                for (const { entry, name } of models) {
                    for (const ref of (entry.all_node_refs || [entry])) {
                        const refName = ref.original_path || ref.name || name;
                        for (const node of this.findLiveNodes(ref)) {
                            if (!activeNamesByNode.has(node)) {
                                activeNamesByNode.set(node, new Set());
                            }
                            if (refName) activeNamesByNode.get(node).add(refName);
                        }
                    }
                }
                for (const [node, activeNames] of activeNamesByNode.entries()) {
                    if (!Array.isArray(node.properties?.models)) continue;
                    const cleaned = node.properties.models.filter((m) => m?.name && activeNames.has(m.name));
                    if (cleaned.length !== node.properties.models.length) {
                        if (cleaned.length > 0) {
                            node.properties.models = cleaned;
                        } else {
                            delete node.properties.models;
                        }
                        written++;
                    }
                }
                for (const { entry, name, directory, url } of models) {
                    for (const ref of (entry.all_node_refs || [entry])) {
                        const refName = ref.original_path || ref.name || name;
                        for (const node of this.findLiveNodes(ref)) {
                            if (!url) {
                                if (!Array.isArray(node.properties?.models)) continue;
                                const filtered = node.properties.models.filter((m) => m?.name !== refName);
                                if (filtered.length !== node.properties.models.length) {
                                    if (filtered.length > 0) {
                                        node.properties.models = filtered;
                                    } else {
                                        delete node.properties.models;
                                    }
                                    written++;
                                }
                                continue;
                            }
                            node.properties = node.properties || {};
                            const list = Array.isArray(node.properties.models) ? [...node.properties.models] : [];
                            const item = { name: refName, url, directory };
                            const existing = list.findIndex((m) => m?.name === refName);
                            if (existing >= 0) {
                                list[existing] = { ...list[existing], ...item };
                            } else {
                                list.push(item);
                            }
                            node.properties.models = list;
                            written++;
                        }
                    }
                }
                if (written) done.push('links');
            }

            if (options.node && !nodes.some((n) => n.type === 'ModelResolverDependency')) {
                const helperNode = LG?.createNode('ModelResolverDependency');
                if (helperNode) {
                    helperNode.properties = {
                        ...(helperNode.properties || {}),
                        cnr_id: 'comfyui-model-resolver',
                        aux_id: 'Azornes/Comfyui-Model-Resolver',
                        'Node name for S&R': 'ModelResolverDependency'
                    };
                    const titleHeight = LG?.NODE_TITLE_HEIGHT || 30;
                    const height = helperNode.size?.[1] || 80;
                    helperNode.pos = note
                        ? [note.pos[0], note.pos[1] - titleHeight - height - titleHeight - 20]
                        : [minX, minY - 140];
                    graph.add(helperNode);
                    done.push('node');
                }
            }
        } finally {
            graph.afterChange?.();
        }
        graph.setDirtyCanvas?.(true, true);

        if (done.length) {
            const missingLinks = models.filter((m) => !m.url).length;
            this.showNotification(
                `✓ Ready to share — save the workflow.${missingLinks ? ` ${missingLinks} model${missingLinks > 1 ? 's have' : ' has'} no public link.` : ''}`,
                'success'
            );
        } else {
            this.showNotification('Nothing to apply', 'info');
        }
    }
};
