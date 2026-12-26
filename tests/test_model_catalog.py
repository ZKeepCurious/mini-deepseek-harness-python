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