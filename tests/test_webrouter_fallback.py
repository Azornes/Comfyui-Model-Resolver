"""Tests for the opt-in WebRouter HuggingFace fallback."""

import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

from core.services.search_providers import SearchProviderRunner, SearchRequest
from core.settings import normalize_settings
from core.sources import huggingface

FILENAME = "rare_webrouter_model.safetensors"


def fake_web_router(urls=(), error=None):
    """Stand in for the package, which cannot be installed on Python 3.10."""
    calls = SimpleNamespace(init=[], search=[])

    class WebRouter:
        def __init__(self, **kwargs):
            calls.init.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def search(self, query, **kwargs):
            calls.search.append((query, kwargs))
            if error:
                raise error
            return SimpleNamespace(results=[SimpleNamespace(url=url) for url in urls])

    module = ModuleType("web_router")
    module.WebRouter = WebRouter
    return module, calls


class WebRouterFallbackTests(unittest.TestCase):
    def setUp(self):
        huggingface.clear_search_cache()
        self.addCleanup(huggingface.clear_search_cache)

    def _search(self, module, tree=None, **kwargs):
        with patch.dict(sys.modules, {"web_router": module}), patch.object(
            huggingface, "_get_repo_tree", return_value=tree or []
        ) as get_tree, patch.object(
            huggingface, "resolve_file_size", return_value=1
        ), patch.object(huggingface, "probe_remote_file_size", return_value=1):
            result = huggingface.search_huggingface_for_file(
                f"Flux/{FILENAME}",
                exact_only=True,
                use_api_search=False,
                use_comfy_org_fallback=False,
                **kwargs,
            )
        return result, get_tree

    def test_setting_defaults_to_disabled(self):
        self.assertIs(normalize_settings({})["hf_use_webrouter_fallback"], False)
        request = SearchRequest.from_mapping({"filename": FILENAME})
        self.assertIs(request.hf_use_webrouter_fallback, False)

    def test_is_not_used_unless_enabled(self):
        module, calls = fake_web_router([f"https://huggingface.co/a/b/blob/main/{FILENAME}"])
        result, _ = self._search(module)
        self.assertIsNone(result)
        self.assertEqual(calls.init, [])

    def test_finds_exact_file_without_environment_keys(self):
        module, calls = fake_web_router(
            [
                "https://huggingface.co.evil.com/attacker/repo",
                "https://huggingface.co/trusted/repo",
            ]
        )
        result, get_tree = self._search(
            module,
            tree=[{"path": FILENAME, "type": "file", "size": 1}],
            use_webrouter_fallback=True,
        )
        self.assertEqual(result.filename, FILENAME)
        self.assertEqual(result.extra_value("repo_id"), "trusted/repo")
        self.assertEqual([call.args[0] for call in get_tree.call_args_list], ["trusted/repo"])
        self.assertIs(calls.init[0]["use_environment"], False)
        query, options = calls.search[0]
        self.assertEqual(query, f'"{FILENAME}" site:huggingface.co')
        self.assertIs(options["data_apis"], False)

    def test_rejects_repo_without_the_exact_file(self):
        module, _ = fake_web_router(["https://huggingface.co/other/repo"])
        result, get_tree = self._search(
            module,
            tree=[{"path": "different.safetensors", "type": "file", "size": 1}],
            use_webrouter_fallback=True,
        )
        self.assertIsNone(result)
        get_tree.assert_called_once()

    def test_empty_results_and_errors_are_a_miss(self):
        for module, _ in (
            fake_web_router(),
            fake_web_router(error=RuntimeError("all providers failed")),
        ):
            huggingface.clear_search_cache()
            result, _ = self._search(module, use_webrouter_fallback=True)
            self.assertIsNone(result)

    def test_missing_package_is_logged_with_the_install_command(self):
        with patch.object(huggingface, "log") as log:
            result, _ = self._search(None, use_webrouter_fallback=True)
        self.assertIsNone(result)
        self.assertIn('pip install "webrouter==0.19.0"', log.error.call_args.args[0])

    def test_runs_only_after_brave_misses(self):
        module, calls = fake_web_router()
        candidate = {
            "repo": "trusted/repo",
            "branch": "main",
            "filename": FILENAME,
            "url": "https://huggingface.co/trusted/repo",
        }
        with patch.object(
            huggingface, "_search_brave_for_huggingface_candidates", return_value=[candidate]
        ):
            result, _ = self._search(
                module,
                tree=[{"path": FILENAME, "type": "file", "size": 1}],
                brave_api_key="brave-key",
                use_webrouter_fallback=True,
            )
        self.assertIsNotNone(result)
        self.assertEqual(calls.search, [])

    def test_enabling_it_after_a_miss_searches_again(self):
        module, _ = fake_web_router(["https://huggingface.co/trusted/repo"])
        tree = [{"path": FILENAME, "type": "file", "size": 1}]
        self.assertIsNone(self._search(module, tree=tree)[0])
        self.assertIsNotNone(self._search(module, tree=tree, use_webrouter_fallback=True)[0])

    def test_search_request_forwards_the_setting(self):
        owner = MagicMock()
        owner.search_huggingface_for_file.return_value = None
        runner = SearchProviderRunner(owner)
        request = SearchRequest.from_mapping(
            {"filename": FILENAME, "hf_use_webrouter_fallback": True}
        )
        with patch.object(
            runner, "run_source_search", side_effect=lambda _request, _source, task, **_: task()
        ):
            runner.search_huggingface_source_task(request)
        kwargs = owner.search_huggingface_for_file.call_args.kwargs
        self.assertIs(kwargs["use_webrouter_fallback"], True)

    def test_missing_package_and_errors_are_not_cached(self):
        # Missing package must not poison _search_cache
        with patch.object(huggingface, "log"):
            self.assertIsNone(self._search(None, use_webrouter_fallback=True)[0])
        self.assertEqual(huggingface._search_cache, {})

        # Transient runtime error must not poison _search_cache either
        err_module, _ = fake_web_router(error=RuntimeError("temporary outage"))
        self.assertIsNone(self._search(err_module, use_webrouter_fallback=True)[0])
        self.assertEqual(huggingface._search_cache, {})

        # Subsequent recovery succeeds without clearing cache
        ok_module, _ = fake_web_router(["https://huggingface.co/trusted/repo"])
        result, _ = self._search(
            ok_module,
            tree=[{"path": FILENAME, "type": "file", "size": 1}],
            use_webrouter_fallback=True,
        )
        self.assertIsNotNone(result)

    def test_skips_webrouter_when_connectivity_guard_is_offline_without_caching(self):
        module, calls = fake_web_router(["https://huggingface.co/trusted/repo"])
        guard = MagicMock()
        guard.is_offline.return_value = True
        guard.get_offline_cooldown.return_value = 30.0
        with patch(
            "core.network_guard.get_connectivity_guard",
            return_value=guard,
        ):
            result, _ = self._search(module, use_webrouter_fallback=True)
        self.assertIsNone(result)
        self.assertEqual(calls.init, [])
        self.assertEqual(huggingface._search_cache, {})

    def test_skips_empty_brave_and_keeps_progress_monotonic(self):
        module, _ = fake_web_router(["https://huggingface.co/trusted/repo"])
        events_no_key = []
        self._search(
            module,
            tree=[{"path": "different.safetensors", "type": "file", "size": 1}],
            use_brave_fallback=True,
            brave_api_key="",
            use_webrouter_fallback=True,
            progress_callback=lambda event: events_no_key.append(event),
        )
        stages_no_key = [event["stage"] for event in events_no_key]
        self.assertNotIn("brave_search", stages_no_key)
        self.assertIn("webrouter_search", stages_no_key)

        events_both = []
        with patch.object(
            huggingface,
            "_search_brave_for_huggingface_candidates",
            return_value=[
                {
                    "repo": "first/repo",
                    "branch": "main",
                    "filename": FILENAME,
                    "url": "https://huggingface.co/first/repo",
                }
            ],
        ):
            self._search(
                module,
                tree=[{"path": "different.safetensors", "type": "file", "size": 1}],
                use_brave_fallback=True,
                brave_api_key="brave-key",
                use_webrouter_fallback=True,
                progress_callback=lambda event: events_both.append(event),
            )
        percentages = [event["percent"] for event in events_both]
        self.assertEqual(percentages, sorted(percentages))
        self.assertIn("brave_search", [event["stage"] for event in events_both])
        self.assertIn("webrouter_search", [event["stage"] for event in events_both])

    def test_filters_non_model_huggingface_routes(self):
        urls = [
            "https://huggingface.co/datasets/org/ds",
            "https://huggingface.co/spaces/org/app",
            "https://huggingface.co/docs/hub/security",
            "https://huggingface.co/blog/release",
            "https://huggingface.co/posts/123",
            "https://huggingface.co/collections/org/list",
            "https://huggingface.co/papers/2401.00001",
            "https://huggingface.co/models/some-slug",
            "https://huggingface.co/trusted/repo",
        ]
        candidates = huggingface._huggingface_candidates_from_urls(urls, FILENAME)
        self.assertEqual([c["repo"] for c in candidates], ["trusted/repo"])


if __name__ == "__main__":
    unittest.main()
