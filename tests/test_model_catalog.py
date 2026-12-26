"""models/catalog 宿主逻辑（settings-controller/models.ts）。"""
import os
import tempfile
import unittest

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.seams.credentials_local import LocalCredentialProvider, install_credentials
from miniharness.settings import install_settings
from miniharness.web.model_catalog import (
    ModelCatalogFault,
    build_model_catalog,
    has_provider_api_key,
    initialize_default_model,
)


class TestHasProviderApiKey(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ctx = Context(name="model-catalog")
        self.addCleanup(self.ctx.dispose)
        self.settings = install_settings(
            self.ctx, path=os.path.join(self._tmp.name, "settings.json"))
        self.settings.register(
            "credentials",
            defaults={"apiKeyEnv": "FAKE_LLM_API_KEY"},
            secrets=[],
        )
        provider = LocalCredentialProvider(
            filename=os.path.join(self._tmp.name, "credentials.json"))
        install_credentials(self.ctx, provider)
        provider.set("FAKE_LLM_API_KEY", "configured")
        self.adapter = FakeLlmAdapter()

    def test_requires_settings_and_credentials_services(self):
        bare = Context(name="bare")
        self.addCleanup(bare.dispose)
        with self.assertRaises(ModelCatalogFault) as fault:
            has_provider_api_key(bare, self.adapter)
        self.assertEqual(fault.exception.code, "models/provider-credentials-unavailable")

    def test_true_when_configured_api_key_ref(self):
        self.assertTrue(has_provider_api_key(self.ctx, self.adapter))

    def test_false_when_ref_unset(self):
        creds = self.ctx.get("credentials")
        creds.unset("FAKE_LLM_API_KEY")
        self.assertFalse(has_provider_api_key(self.ctx, self.adapter))


class TestBuildModelCatalog(unittest.TestCase):
    def test_failures_empty_when_provider_succeeds(self):
        ctx = Context(name="catalog-build")
        self.addCleanup(ctx.dispose)
        adapter = FakeLlmAdapter()

        def models_for_route(route: str):
            return [{"id": "fake-model", "name": "fake-model"}] if route == "fake" else []

        catalog = build_model_catalog(
            ctx=ctx,
            adapter=adapter,
            default_selection={"provider": "fake", "model": "fake-model"},
            models_for_route=models_for_route,
        )
        self.assertEqual(catalog["routableProviders"], ["fake"])
        self.assertEqual(catalog["failures"], [])

    def test_provider_failure_is_isolated_from_other_groups(self):
        ctx = Context(name="catalog-fail")
        self.addCleanup(ctx.dispose)

        class _Adapter:
            profiles = {"ok": {}, "bad": {}}

        def models_for_route(route: str):
            if route == "bad":
                raise RuntimeError("discovery exploded")
            return [{"id": "ok-model", "name": "ok-model"}]

        catalog = build_model_catalog(
            ctx=ctx,
            adapter=_Adapter(),
            default_selection={"provider": "ok", "model": "ok-model"},
            models_for_route=models_for_route,
        )
        self.assertEqual(catalog["routableProviders"], ["ok"])
        self.assertEqual(catalog["groups"][0]["id"], "ok")
        self.assertEqual(catalog["failures"][0]["id"], "bad")
        self.assertIn("exploded", catalog["failures"][0]["message"])


class TestInitializeDefaultModel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ctx = Context(name="init-default")
        self.addCleanup(self.ctx.dispose)
        self.settings = install_settings(
            self.ctx, path=os.path.join(self._tmp.name, "settings.json"))
        self.settings.register(
            "credentials",
            defaults={"apiKeyEnv": "FAKE_LLM_API_KEY"},
            secrets=[],
        )
        provider = LocalCredentialProvider(
            filename=os.path.join(self._tmp.name, "credentials.json"))
        install_credentials(self.ctx, provider)
        self.adapter = FakeLlmAdapter()

    def test_catalog_failure_does_not_save(self):
        saved = []

        def catalog():
            return {
                "groups": [],
                "failures": [{
                    "id": "deepseek-account",
                    "name": "deepseek-account",
                    "message": "boom",
                }],
            }

        with self.assertRaises(ModelCatalogFault) as fault:
            initialize_default_model(
                ctx=self.ctx,
                adapter=self.adapter,
                default_selection=lambda: {"provider": "deepseek-account", "model": "x"},
                catalog=catalog,
                save_selection=saved.append,
            )
        self.assertEqual(fault.exception.code, "models/provider-models-unavailable")
        self.assertEqual(saved, [])