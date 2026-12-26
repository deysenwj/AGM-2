import os
import unittest
from unittest.mock import patch
os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_WORKER_KEY', 'test-key')
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import ai_worker

class AssistantIntelligenceTests(unittest.TestCase):
    def test_constraint_matching(self):
        item = {'name': 'Lemari Aluminium 2 Pintu', 'subcategory': 'Lemari', 'description': ''}
        self.assertTrue(ai_worker.product_matches_constraints(item, 'butuh lemari dua pintu'))
        self.assertFalse(ai_worker.product_matches_constraints({'name': 'Meja', 'subcategory': 'Meja', 'description': ''}, 'butuh lemari dua pintu'))

    def test_catalog_facts_are_grounded(self):
        item = {
            'id': 'test-prod-1',
            'name': 'Lemari',
            'price': 3000000,
            'discount': 250000,
            'stock': 2,
            'unit': 'Pcs',
            'image_url': 'https://res.cloudinary.com/test/lemari.jpg'
        }
        answer = ai_worker.catalog_fact_response('berapa harga lemari?', [item])
        # Assert Indonesian format uses dot, not English comma
        self.assertIn('2.750.000', answer)
        self.assertNotIn('2,750,000', answer)
        self.assertIn("stok tercatat 2", answer)
        self.assertIn("belum dikonfirmasi CS", answer)
        # Assert structured product card block is attached
        self.assertIn('```json_product_catalog', answer)
        self.assertIn('https://res.cloudinary.com/test/lemari.jpg', answer)

    def test_material_comparison_does_not_dump_catalog(self):
        prompt = (
            "Tolong jelaskan perbedaan bahan ACP, kaca, "
            "dan aluminium yang digunakan AGM."
        )

        products = [
            {
                "id": "m1",
                "name": "Etalase 1 meter",
                "subcategory": "Etalase",
                "description": "Bahan aluminium dan kaca",
            },
            {
                "id": "m2",
                "name": "Lemari pajang 4 pt ACP",
                "subcategory": "Lemari pajang",
                "description": "Bahan aluminium dan ACP",
            },
            {
                "id": "m3",
                "name": "Rak kaca 3 pintu",
                "subcategory": "Rak",
                "description": "Bahan kaca dan aluminium",
            },
            {
                "id": "m4",
                "name": "Lemari kaca premium",
                "subcategory": "Lemari",
                "description": "Bahan kaca",
            },
            {
                "id": "m5",
                "name": "Meja kayu solid",
                "subcategory": "Meja",
                "description": "Bahan kayu",
            },
        ]

        self.assertTrue(ai_worker.is_material_comparison_query(prompt))
        self.assertFalse(ai_worker.is_catalog_listing_intent(prompt))

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [(item, 10) for item in products],
                "material-comparison-test",
                [],
            )

        hermes.assert_not_called()
        self.assertIn("**ACP:**", response)
        self.assertIn("**Kaca:**", response)
        self.assertIn("**Aluminium:**", response)
        self.assertIn("Etalase 1 meter", response)
        self.assertIn("Lemari pajang 4 pt ACP", response)
        self.assertIn("panel/penutup", response)
        self.assertIn("bidang bening atau riben", response)
        self.assertIn("profil/rangka", response)
        self.assertIn("Contoh kombinasi material", response)
        self.assertIn("ACP, Aluminium, PVC", response)
        self.assertIn("bukan rincian konstruksi", response.lower())
        self.assertEqual(response.count("Etalase 1 meter"), 1)
        self.assertEqual(response.count("Lemari pajang 4 pt ACP"), 1)
        self.assertNotIn("Lemari kaca premium", response)
        self.assertNotIn("Meja kayu solid", response)
        self.assertNotIn("json_product_catalog", response)
        self.assertNotIn("json_product_recommendations", response)
        self.assertNotIn("tahan air", response.lower())
        self.assertNotIn("anti rayap", response.lower())

    def test_material_comparison_requires_multiple_materials(self):
        self.assertTrue(
            ai_worker.is_material_comparison_query(
                "Jelaskan perbedaan ACP dan PVC."
            )
        )
        self.assertFalse(
            ai_worker.is_material_comparison_query(
                "Berapa harga lemari ACP?"
            )
        )
        self.assertFalse(
            ai_worker.is_material_comparison_query(
                "Apa bahan lemari kaca?"
            )
        )

    def test_gratitude_closing_does_not_add_customer_service_cta(self):
        prompt = "Oke, terima kasih. Aku lihat-lihat dulu."

        self.assertTrue(ai_worker.is_gratitude_closing(prompt))

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "gratitude-test",
                [],
            )

        hermes.assert_not_called()
        self.assertIn("Sama-sama", response)
        self.assertNotIn("WhatsApp", response)
        self.assertNotIn("hubungi CS", response)

    def test_worker_prompt_does_not_force_cta_every_turn(self):
        self.assertNotIn(
            "Akhiri dengan",
            ai_worker.SYSTEM_CONSULTANT_INSTRUCTION,
        )
        self.assertIn(
            "Jangan menambahkan CTA berulang",
            ai_worker.SYSTEM_CONSULTANT_INSTRUCTION,
        )

    def test_material_constraint_matching(self):
        acp_item = {'name': 'Lemari ACP 2 Pintu', 'subcategory': 'Lemari', 'description': 'Bahan ACP aluminium'}
        kaca_item = {'name': 'Lemari Kaca 2 Pintu', 'subcategory': 'Lemari', 'description': 'Bahan kaca bening'}

        # When user asks for ACP
        self.assertTrue(ai_worker.product_matches_constraints(acp_item, 'mau lemari acp'))
        self.assertFalse(ai_worker.product_matches_constraints(kaca_item, 'mau lemari acp'))

        # When user asks for Kaca
        self.assertTrue(ai_worker.product_matches_constraints(kaca_item, 'cari lemari kaca'))
        self.assertFalse(ai_worker.product_matches_constraints(acp_item, 'cari lemari kaca'))

    def test_empty_sse_rejected(self):
        with self.assertRaises(RuntimeError):
            ai_worker.parse_9router_sse('data: {"choices": []}\n\ndata: [DONE]\n')

    def test_invalid_hermes_selection_does_not_create_fallback_cards(self):
        item = {
            "id": "abc-123",
            "name": "Lemari pakaian 2 pt sleding oval",
            "price": 2600000,
            "discount": 100000,
            "stock": 1,
            "image_url": "https://res.cloudinary.com/test/image.jpg",
        }
        raw_text = (
            "Tentu, ini rekomendasi terbaik:\n"
            "```json_product_recommendations\n"
            '[{"invalid": true}]\n```'
        )
        normalized = ai_worker.normalize_hermes_product_block(
            raw_text, [item]
        )
        self.assertIn("Tentu, ini rekomendasi terbaik:", normalized)
        self.assertNotIn("json_product_recommendations", normalized)
        self.assertNotIn("abc-123", normalized)

    def test_broad_recommendation_asks_clarification_without_calling_hermes(self):
        prompt = "Tolong rekomendasikan produk aluminium yang tersedia di katalog AGM."

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt, prompt, [], "test-conversation", []
            )

        self.assertIn("sedang mencari produk", response)
        self.assertIn("lemari, meja, rak", response)
        hermes.assert_not_called()

    def test_specific_catalog_need_detection(self):
        self.assertFalse(
            ai_worker.has_specific_catalog_need(
                "Tolong rekomendasikan produk aluminium yang tersedia di katalog AGM."
            )
        )
        self.assertTrue(
            ai_worker.has_specific_catalog_need(
                "Rekomendasikan lemari aluminium untuk dapur."
            )
        )

    def test_recommendation_intent_requires_explicit_request(self):
        positive = (
            "Rekomendasikan lemari aluminium",
            "Carikan meja aluminium",
            "Tolong pilihkan rak",
            "Saya ingin pilihan produk",
        )
        negative = (
            "Apakah meja ini tersedia?",
            "Berapa harga lemari ini?",
            "Jelaskan material rak aluminium",
            "Model meja ini terbuat dari apa?",
        )
        for prompt in positive:
            with self.subTest(prompt=prompt):
                self.assertTrue(ai_worker.is_catalog_recommendation_intent(prompt))
        for prompt in negative:
            with self.subTest(prompt=prompt):
                self.assertFalse(ai_worker.is_catalog_recommendation_intent(prompt))

    def test_catalog_numeric_values_are_safe(self):
        self.assertEqual(ai_worker.catalog_int_value("3000000.50"), 3000000)
        self.assertEqual(ai_worker.catalog_int_value("invalid"), 0)
        self.assertEqual(ai_worker.catalog_int_value(None), 0)

    def test_malformed_product_payloads_never_leak(self):
        item = {
            "id": "abc-123",
            "name": "Lemari Pajang",
            "stock": 1,
            "image_url": "https://res.cloudinary.com/test/image.jpg",
        }
        malformed_responses = [
            (
                "Saya bantu pilihkan produk.\n"
                "json_product_recommendations\n"
                "[{'id':'abc-123'}]"
            ),
            (
                "Saya bantu pilihkan produk.\n"
                "```json_product_recommendations\n"
                '[{"id":"abc-123"}, invalid-json]'
            ),
        ]

        for raw_text in malformed_responses:
            with self.subTest(raw_text=raw_text):
                normalized = ai_worker.normalize_hermes_product_block(
                    raw_text, [item], max_recommendations=3
                )
                self.assertIn("Saya bantu pilihkan produk", normalized)
                self.assertNotIn("json_product_recommendations", normalized)
                self.assertNotIn("abc-123", normalized)
