---
name: integrate-custom-node
description: >-
  Use when adding or fixing Model Resolver support for a ComfyUI custom node
  (LoRA loaders, LoRA stacks, multi-model loaders, V3 io.ComfyNode classes, or
  nodes with custom JS DOM/JSON widgets).
---

# Integrating a Custom Node with Model Resolver

Follow this end-to-end checklist whenever integrating a ComfyUI custom node so
that Missing Models, Loaded Models, live canvas updates, the node selection
toolbox (`M`) popover, context menus, downloads, and workflow metadata transfer
all work together.

## Step 1: Inspect the Target Custom Node Source

Locate the node package under `ComfyUI/custom_nodes/<package>/` and read both
its Python definition and its frontend JS before editing anything:

1. **Node identity & schema**:
   - Record exact serialized `node["type"]` (`NODE_CLASS_MAPPINGS` key or V3
     `io.Schema(node_id=...)`) and `display_name`.
   - Note whether it uses `INPUT_TYPES` or ComfyUI V3 `define_schema`
     (`core/custom_nodes/ast_scanner.py` only parses `INPUT_TYPES`).
2. **Serialized widget layout**:
   - Inspect `widgets_values` and `widgets_values_named` indexes (remember
     connection-only inputs like `MODEL` or `CLIP` do not occupy widget slots).
   - Check how model values are stored: combo string, dict (`{lora, on, ...}`),
     list of dicts, or JSON-encoded string.
   - Check path format: ComfyUI `relative_path` with extension vs extensionless
     stem (e.g., LoraManager), and whether `/` or OS separators are used.
   - Check companion widgets (e.g., LoraManager `text` `<lora:...>`), embedded
     hashes (`sha256`), and row enable/strength keys (`enabled`/`active`/`on`,
     `strength`/`strength_model`).
3. **Frontend lifecycle & UI refresh**:
   - Check how the custom JS writes changes (`widget.callback`,
     `node.onWidgetChanged`, or direct assignment + `node.setDirtyCanvas`).
   - Check how the custom JS updates its UI when Model Resolver writes back a
     resolved path: does it react to `widget.value` / `onWidgetChanged` /
     `widget.setLora`, or does it store rows in a closure that **only**
     re-reads `storage.value` inside `node.onConfigure`?
4. **Execution validation**:
   - Check if disabled or zero-strength combo rows fail ComfyUI's
     `validate_inputs` when missing on disk.

## Step 2: Choose the Integration Pattern

- **Pattern A — Simple V3 / Standard Combo Node** (e.g. `H3VideoLoraForImage`):
  Standard `widgets_values` string slot(s), no custom JSON/list container.
- **Pattern B — Dict-Backed Dynamic Slot Widgets** (e.g. `Power Lora Loader (rgthree)`):
  Individual dynamic widgets whose values are dicts matching `NESTED_MODEL_KEYS`
  in `core/workflow/widgets.py`.
- **Pattern C — Container Widget (JSON String / List)** (e.g. `H3VideoLoraStackForImage`,
  `LoraManager`, `Smart Model Loader [SML2]`):
  One widget holds multiple model entries or multi-category config.

## Step 3: Backend Checklist (`core/`)

### For Pattern A (Simple V3 / Standard Combo)
1. `core/workflow/widgets.py`:
   - Add `<NodeType>: {<widget_index>: "<category>"}` to
     `NODE_TYPE_MODEL_WIDGET_CATEGORIES`.
   - Add any new widget/output names to `MODEL_WIDGET_NAME_TO_CATEGORY` /
     `MODEL_OUTPUT_TYPE_TO_CATEGORY`.
2. `core/workflow/dynamic_widgets.py`:
   - If it is a LoRA loader whose strength sits at `lora_widget_index + 1`
     without a standard strength widget name, add it to
     `LEGACY_LORA_STRENGTH_NEXT_WIDGET_TYPES`.
3. `core/workflow/references.py`:
   - Skip widget `0` (or the LoRA widget) when its strength is `0.0` if the
     node skips execution at zero strength.
4. `core/workflow_transfer.py`:
   - Add single-LoRA positional-strength nodes to `_LORA_MODEL_WIDGET_TYPES`.

### For Pattern B & C (Custom Node Adapter)
1. Create `core/custom_nodes/<adapter>.py` exporting `ADAPTER = CustomNodeModelAdapter(...)`
   and register it in `core/custom_nodes/registry.py` (`CUSTOM_NODE_MODEL_ADAPTERS`):
   - `adapter_id`, `node_types`, `category_hint` (if single-category),
     `widget_categories`.
   - `analyze_references(...)`:
     - Return `None` only when the widget shape is unrecognized/missing; return
       `[]` when valid but empty (e.g. `"[]"`) so generic scanning does not run.
     - Import `try_resolve_model_path` lazily inside `analyze_references` from
       `..workflow.references` (avoids circular imports) and pass
       `available_models=available_models` so tests never leak local disk files.
     - For disabled or zero-strength entries:
       - If `exists is True`: emit the `ModelReference` with `"active": False`
         so it appears in **Loaded Models -> Inactive**, the `M` popover, and
         the node context menu (never in Missing Models).
       - If `exists is False`: skip it so missing disabled rows do not clutter
         **Missing Models**.
     - Set `custom_node_adapter`, `custom_node_original_identity`, `strength`,
       `active`, `connected=bool(is_active)`, and `workflow_sha256` /
       `hash_lookup_source` when the node stores hashes.
   - `has_potential_reference(node)`: fast check without disk I/O.
   - `update_model_path(node, widget_index, resolved_model, metadata)`:
     - Match `metadata.original_identity` case-insensitively with normalized
       slashes (`\` -> `/`).
     - Resolve new value via `resolved_model.relative_path` or lazy
       `convert_to_relative_path(resolved_model.path, category, base_dir)` or
       `resolved_model.filename` (unless the node expects extensionless stems).
     - Preserve string vs parsed list/dict storage format, update companion
       widgets/hashes if applicable, and sync `widgets_values_named` if present.
   - `should_skip_existing` and `adapt_loaded_model`.
   - `integration_info=CustomNodeIntegrationInfo(...)` (from
     `core/custom_nodes/base.py`): populate `display_name`, `package_name`,
     `repo_url` (GitHub URL), `summary`, `extra_node_types` (e.g. companion V3
     nodes), `supports`, and `limitations` so the node automatically appears in
     **Options -> Integrations** (served via `/model_resolver/capabilities`).
2. **API Prompt & Subgraph Check**:
   - Check `core/workflow/formats.py` (`_build_api_workflow`) to verify how API
     prompt input ordering maps to `widgets_values` for this node.
   - Check `core/workflow/lora_stack_patch.py` if the node uses `COMBO` inputs
     for stack rows and ComfyUI blocks execution on disabled missing entries.
3. **Workflow Metadata Transfer (`core/workflow_transfer.py`)**:
   - Implement strength transfer (`_set_lora_strength`) and active-state transfer
     (`_set_lora_active`), passing a `fallback_identity` matching the node's
     stored name format (`str(source["path"])` for path-based nodes, stem for
     extensionless nodes).
   - For multi-LoRA stacks, implement `_append_<node>_models`, `merge`, and
     `replace-add` modes, and set `requires_full_reload = True` when the node
     needs full graph reconfiguration.

## Step 4: Frontend Checklist (`web/resolver/`)

1. **Custom Node Adapter (`web/resolver/custom_nodes/`)** (Patterns B & C):
   - Create `web/resolver/custom_nodes/<adapter>.js` and register it in
     `web/resolver/custom_nodes/registry.js` (`CUSTOM_NODE_MODEL_ADAPTERS`):
     - `id`, `nodeTypes`, `category`, `isModelWidget(widgetName)`.
     - `getModelEntries(node)` returning `{ identity, active, strength }` items
       (mark zero-strength rows `active: false` if skipped on execution so
       `0 <-> non-0` transitions trigger a list refresh).
     - `observe(node, notify)`: wrap `node.setDirtyCanvas` (with microtask
       coalescing, guarded by `__modelResolverCustomNodeAdapter`) when the node
       mutates storage directly without firing `widget.callback`, or wrap
       `widget.callback` when it uses standard callbacks.
2. **Download Target & Workflow Signature**:
   - `web/resolver/search/download_target_methods.js`: add Pattern A nodes to
     `exactMap` (custom adapters are resolved via `getCustomNodeModelCategory`).
   - `web/resolver/shell/workflow_state_methods.js`: add Pattern A/C node types
     to `staticFallback` and single-LoRA nodes to `loraStrengthNodeTypes`.
3. **Live Graph Updates After Apply (`web/resolver/shell/workflow_update_methods.js`)**:
   - Verify `findGraphWidgetForResolution` locates the target widget.
   - If the node's JS uses a closure-backed DOM widget that only re-reads
     storage in `node.onConfigure` (like `H3VideoLoraStackForImage`), return
     `false` from `applyWorkflowResolutionValuesToGraph` for that node so
     `updateWorkflowInComfyUI` falls back to `app.graph.configure(workflow)`.
   - If the node has companion widgets (like LoraManager `text`), sync them in
     `applyWorkflowResolutionValuesToGraph`.
4. **Metadata Transfer UI (`web/resolver/views/tabs_image_metadata_methods.js`)**:
   - Add appendable multi-LoRA stack node types to `isAppendableLoraNodeType`.
5. **Selection Toolbox (`M`) Popover (`web/resolver/model_resolver.js`)**:
   - Verify `handleNodeSelectionToolboxClick` fallback entries use the real
     serialized `widget_index` / `widget_name` for container adapters (e.g. `0`
     for single-widget JSON stacks rather than row index) so
     `matchesWorkflowModelReference` works when clicking **Show in Model Resolver**.

## Step 5: Tests & Verification

1. Add Python tests in `tests/test_<adapter>.py` covering:
   - Adapter registration and category/widget hints
   - Active existing, active missing, disabled existing (`active=False`),
     disabled missing (skipped), and zero-strength entries
   - `has_potential_reference`
   - End-to-end `analyze_workflow_models` + `update_model_path` (including
     subfolder paths and `widgets_values_named` sync)
   - `transfer_models_to_workflow` (`replace`, `merge`, `replace-add`, strength,
     active state)
2. Add JS tests in `tests/test_<adapter>.mjs` covering:
   - `getCustomNodeModelAdapter`, `getCustomNodeModelCategory`,
     `isCustomNodeModelWidget`, and `getCustomNodeModelEntries`
   - `observe` distinction between strength-only edits and list/active changes
   - `updateWorkflowInComfyUI` in-place vs `graph.configure` fallback
   - `getMissingModelsForNode` detection
3. Run verification using ComfyUI embedded Python and Node/ESLint:
   ```powershell
   E:\AI\AI\ComfyUI\ComfyUI_Windows_portable\python_embeded\python.exe -m compileall __init__.py core
   E:\AI\AI\ComfyUI\ComfyUI_Windows_portable\python_embeded\python.exe -m ruff check __init__.py core
   npx eslint web/
   node --test tests/test_<adapter>.mjs
   E:\AI\AI\ComfyUI\ComfyUI_Windows_portable\python_embeded\python.exe -m pytest tests/test_<adapter>.py tests/test_workflow_transfer.py tests/test_workflow_analyzer.py
   ```
4. Verify modified/untracked files with `git status` before finishing.
