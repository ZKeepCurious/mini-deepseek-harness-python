import unittest

from miniharness.core.scope import Context
from miniharness.llm.auxiliary_model import (
    DEFAULT_SLOTS,
    AuxiliaryModel,
    AuxiliaryModelError,
    install_auxiliary_model,
)
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.llm.registry import LlmRegistry, install_llm
from miniharness.web.model_catalog import build_model_catalog


class AuxiliaryModelTest(unittest.TestCase):
    def test_install_registers_four_default_slots(self):
        ctx = Context(name="aux")
        self.addCleanup(ctx.dispose)
        service = install_auxiliary_model(ctx)
        ids = [slot["id"] for slot in service.list()]
        self.assertEqual(
            ids,
            ["session-title", "translation", "timeline-report", "auto-review"],
        )
        self.assertEqual(len(DEFAULT_SLOTS), 4)
        self.assertIs(ctx.get("auxiliaryModel"), service)
        self.assertIs(install_auxiliary_model(ctx), service)

    def test_preview_automatic_picks_first_listed_candidate(self):
        ctx = Context(name="aux-preview")
        self.addCleanup(ctx.dispose)
        service = AuxiliaryModel(ctx)
        catalog = {
            "deepseek-account": [{"id": "deepseek-flash"}],
            "deepseek-official": [{"id": "deepseek-flash"}],
        }
        self.assertEqual(
            service.preview_automatic(catalog),
            {"provider": "deepseek-account", "model": "deepseek-flash"},
        )

    def test_preview_automatic_skips_missing_provider_and_falls_to_primary(self):
        ctx = Context(name="aux-preview-miss")
        self.addCleanup(ctx.dispose)
        service = AuxiliaryModel(ctx)
        self.assertEqual(service.preview_automatic({}), "primary")
        self.assertIsNone(service.preview_automatic({"deepseek-account": None}))

    def test_select_auxiliary_automatic_uses_registry_catalog(self):
        ctx = Context(name="aux-select")
        self.addCleanup(ctx.dispose)
        registry = LlmRegistry()

        class _Adapter:
            provider = "deepseek-account"

            def list_models(self, provider):
                return [{"id": "deepseek-flash"}]

        registry.register(_Adapter())
        ctx.provide("llm", registry)
        service = AuxiliaryModel(ctx)
        slot = next(item for item in DEFAULT_SLOTS if item["id"] == "session-title")
        chosen = service.select(slot, {"provider": "fake", "model": "fake-model"})
        self.assertEqual(chosen["route"], {
            "provider": "deepseek-account", "model": "deepseek-flash",
        })

    def test_select_primary_when_slot_defaults_to_primary(self):
        ctx = Context(name="aux-primary")
        self.addCleanup(ctx.dispose)
        service = AuxiliaryModel(ctx)
        slot = next(item for item in DEFAULT_SLOTS if item["id"] == "auto-review")
        chosen = service.select(slot, {"provider": "fake", "model": "fake-model"})
        self.assertEqual(chosen["route"]["provider"], "fake")

    def test_select_without_route_fails_closed(self):
        ctx = Context(name="aux-none")
        self.addCleanup(ctx.dispose)
        service = AuxiliaryModel(ctx)
        slot = next(item for item in DEFAULT_SLOTS if item["id"] == "auto-review")
        with self.assertRaises(AuxiliaryModelError) as raised:
            service.select(slot, None)
        self.assertEqual(raised.exception.code, "AUXILIARY_MODEL_UNAVAILABLE")

    def test_catalog_exposes_slots_and_preview(self):
        ctx = Context(name="aux-catalog")
        self.addCleanup(ctx.dispose)
        install_auxiliary_model(ctx)
        adapter = FakeLlmAdapter()

        def models_for_route(route: str):
            return [{"id": "fake-model", "name": "fake-model"}] if route == "fake" else []

        catalog = build_model_catalog(
            ctx=ctx,
            adapter=adapter,
            default_selection={"provider": "fake", "model": "fake-model"},
            models_for_route=models_for_route,
        )
        self.assertEqual(len(catalog["auxiliarySlots"]), 4)
        self.assertEqual(catalog["auxiliaryAutomatic"], "primary")

    def test_install_llm_registers_adapter(self):
        ctx = Context(name="llm-reg")
        self.addCleanup(ctx.dispose)
        adapter = FakeLlmAdapter()
        registry = install_llm(ctx, adapter)
        self.assertIn("fake", registry.list_providers())
        self.assertTrue(registry.is_model_in_catalog("fake", adapter.model))
