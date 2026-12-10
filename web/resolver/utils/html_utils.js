/**
 * HTML Utilities for Model Resolver
 */

/**
 * Escapes special characters for HTML to prevent XSS.
 * @param {any} value 
 * @returns {string} Escaped string
 */
export function escapeHtml(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

/**
 * Tagged template literal for auto-escaping interpolation values in HTML strings.
 * @param {TemplateStringsArray} strings
 * @param {...any} values
 * @returns {string}
 */
export function html(strings, ...values) {
    return strings.reduce((result, string, i) => {
        const value = values[i - 1];
        let valStr = '';
        if (value !== undefined && value !== null) {
            valStr = Array.isArray(value)
                ? value.map(item => escapeHtml(item)).join('')
                : escapeHtml(value);
        }
        return result + valStr + string;
    });
}

/**
 * Escapes a value to be safely embedded inside inline JavaScript.
 * @param {any} value 
 * @returns {string} Escaped string
 */
export function escapeJsString(value) {
    return escapeHtml(JSON.stringify(String(value ?? '')));
}

/**
 * Sanitizes HTML content for display, permitting only safe tags and attributes.
 * @param {string} html 
 * @returns {string} Sanitized HTML
 */
export function sanitizeDescriptionHtml(html) {
    const raw = String(html ?? '').trim();
    if (!raw) return '';

    const parser = new DOMParser();
    const doc = parser.parseFromString(`<div>${raw}</div>`, 'text/html');
    const root = doc.body.firstElementChild;
    if (!root) return escapeHtml(raw);

    const allowedTags = new Set([
        'p', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'code', 'pre',
        'blockquote', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
        'a', 'span'
    ]);
    const dropSubtreeTags = new Set([
        'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math',
        'template', 'noscript', 'form', 'input', 'button', 'textarea', 'select',
        'meta', 'link', 'base'
    ]);
    const allowedStyles = new Set(['color']);
    const safeColorValueRe = /^(?:#[0-9a-f]{3,8}|[a-z]{3,20}|(?:rgb|rgba|hsl|hsla)\(\s*[\d.%\s,/]+\))$/i;

    const sanitizeNode = (node) => {
        if (node.nodeType === Node.TEXT_NODE) {
            return;
        }

        if (node.nodeType !== Node.ELEMENT_NODE) {
            node.remove();
            return;
        }

        const tag = node.tagName.toLowerCase();
        if (dropSubtreeTags.has(tag)) {
            node.remove();
            return;
        }

        if (!allowedTags.has(tag)) {
            const parent = node.parentNode;
            if (!parent) {
                node.remove();
                return;
            }

            const promotedChildren = Array.from(node.childNodes);
            while (node.firstChild) {
                parent.insertBefore(node.firstChild, node);
            }
            parent.removeChild(node);
            for (const promoted of promotedChildren) {
                if (promoted.parentNode) {
                    sanitizeNode(promoted);
                }
            }
            return;
        }

        const attrs = Array.from(node.attributes);
        for (const attr of attrs) {
            const name = attr.name.toLowerCase();
            if (name.startsWith('on') || name === 'id' || name === 'class' || name.startsWith('data-')) {
                node.removeAttribute(attr.name);
                continue;
            }

            if (name === 'href' && tag === 'a') {
                const href = (node.getAttribute('href') || '').trim();
                if (!/^https?:\/\//i.test(href)) {
                    node.removeAttribute('href');
                } else {
                    node.setAttribute('href', href);
                    node.setAttribute('target', '_blank');
                    node.setAttribute('rel', 'noopener noreferrer');
                }
                continue;
            }

            if (name === 'style') {
                const safeStyles = [];
                const styleValue = node.getAttribute('style') || '';
                for (const part of styleValue.split(';')) {
                    const colonIdx = part.indexOf(':');
                    if (colonIdx === -1) continue;
                    const prop = part.slice(0, colonIdx).trim();
                    const value = part.slice(colonIdx + 1).trim();
                    if (!prop || !value) continue;
                    if (allowedStyles.has(prop.toLowerCase()) && safeColorValueRe.test(value)) {
                        safeStyles.push(`${prop.toLowerCase()}: ${value}`);
                    }
                }
                if (safeStyles.length) {
                    node.setAttribute('style', safeStyles.join('; '));
                } else {
                    node.removeAttribute('style');
                }
                continue;
            }

            if (!(tag === 'a' && (name === 'target' || name === 'rel')) ) {
                node.removeAttribute(attr.name);
            }
        }

        Array.from(node.childNodes).forEach(child => sanitizeNode(child));
    };

    Array.from(root.childNodes).forEach(child => sanitizeNode(child));
    return root.innerHTML;
}

/**
 * Generic background task progress poller with token cancellation checks.
 */
export async function pollBackgroundTask({
    endpoint,
    tokenCheck,
    onProgress,
    isTerminal,
    onTerminal,
    onError,
    intervalMs = 250,
    fetchJson,
    filterIgnoredStatus
}) {
    while (tokenCheck()) {
        try {
            const data = await fetchJson(endpoint, { silent: true }, 'Poll background task');
            
            if (filterIgnoredStatus && filterIgnoredStatus(data)) {
                await new Promise(resolve => setTimeout(resolve, intervalMs));
                continue;
            }
            
            if (tokenCheck()) {
                onProgress(data);
                if (isTerminal(data)) {
                    onTerminal(data);
                    return;
                }
            }
        } catch (error) {
            if (tokenCheck()) {
                onError(error);
                return;
            }
        }
        await new Promise(resolve => setTimeout(resolve, intervalMs));
    }
}

const memoryStorage = new Map();
let isLocalStorageAvailable = null;

function checkLocalStorage() {
    if (isLocalStorageAvailable !== null) return isLocalStorageAvailable;
    try {
        localStorage.setItem('__test_storage__', '1');
        localStorage.removeItem('__test_storage__');
        isLocalStorageAvailable = true;
    } catch (e) {
        isLocalStorageAvailable = false;
        console.warn('LocalStorage is not available, falling back to memory storage.', e);
    }
    return isLocalStorageAvailable;
}

export const safeStorage = {
    getItem(key, defaultValue = null) {
        if (checkLocalStorage()) {
            try {
                const val = localStorage.getItem(key);
                return val !== null ? val : defaultValue;
            } catch (e) {
                console.warn(`safeStorage.getItem failed for key ${key}:`, e);
            }
        }
        return memoryStorage.has(key) ? memoryStorage.get(key) : defaultValue;
    },
    setItem(key, value) {
        const valStr = String(value);
        if (checkLocalStorage()) {
            try {
                localStorage.setItem(key, valStr);
                return true;
            } catch (e) {
                console.warn(`safeStorage.setItem failed for key ${key}:`, e);
            }
        }
        memoryStorage.set(key, valStr);
        return true;
    },
    removeItem(key) {
        if (checkLocalStorage()) {
            try {
                localStorage.removeItem(key);
                return true;
            } catch (e) {
                console.warn(`safeStorage.removeItem failed for key ${key}:`, e);
            }
        }
        memoryStorage.delete(key);
        return true;
    }
};

export function normalizePathIdentity(value = '') {
    return String(value || '')
        .trim()
        .replace(/[\\/]+/g, '/')
        .replace(/\/+$/g, '')
        .toLowerCase();
}

/**
 * Copies text to the system clipboard with an execCommand fallback for non-secure contexts.
 * @param {string} text - The text content to copy.
 * @returns {Promise<boolean>} Whether the copy succeeded.
 */
export async function copyTextToClipboard(text) {
    const value = String(text ?? '');
    if (!value) return false;

    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        try {
            await navigator.clipboard.writeText(value);
            return true;
        } catch (err) {
            console.warn('Model Resolver: navigator.clipboard.writeText failed, trying fallback:', err);
        }
    }

    if (typeof document === 'undefined' || !document.body) {
        return false;
    }

    const textarea = document.createElement('textarea');
    textarea.value = value;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-9999px';
    textarea.style.left = '-9999px';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);

    try {
        textarea.focus();
        textarea.select();
        textarea.setSelectionRange?.(0, value.length);
        return Boolean(document.execCommand?.('copy'));
    } catch (err) {
        console.error('Model Resolver: Clipboard fallback failed:', err);
        return false;
    } finally {
        textarea.remove();
    }
}

/**
 * Copies text to clipboard and handles time-based button visual feedback.
 * @param {string} text - The text content to copy.
 * @param {HTMLElement} button - The button to apply feedback to.
 * @param {Object} options - Customization parameters.
 */
export async function copyTextWithFeedback(text, button, options = {}) {
    if (!button) return;
    const successText = options.successText || 'Copied';
    const errorText = options.errorText || 'Failed';
    const duration = options.duration || 1200;
    const successClass = options.successClass || 'is-copied';
    const successHtml = options.successHtml || null;

    const originalHtml = button.innerHTML;

    try {
        await navigator.clipboard.writeText(text);
        if (successClass) {
            button.classList.add(successClass);
        }
        if (successHtml) {
            button.innerHTML = successHtml;
        } else {
            button.textContent = successText;
        }
    } catch (err) {
        console.error('Model Resolver: Copy failed:', err);
        button.textContent = errorText;
    }

    setTimeout(() => {
        if (button.isConnected) {
            if (successClass) {
                button.classList.remove(successClass);
            }
            button.innerHTML = originalHtml;
        }
    }, duration);
}


/**
 * Extracts a filename from a path (handling both windows and unix slash styles).
 * @param {string} path 
 * @returns {string}
 */
export function getFilenameFromPath(path) {
    if (!path) return '';
    return path.split(/[/\\]/).pop() || path;
}


