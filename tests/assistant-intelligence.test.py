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
        self.assertIn('stok 2', answer)
        # Assert structured product card block is attached
        self.assertIn('```json_product_recommendations', answer)
        self.assertIn('https://res.cloudinary.com/test/lemari.jpg', answer)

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

    def test_normalize_preserves_valid_hermes_product_selection(self):
        products = [
            {
                "id": f"p{i}",
                "name": f"Produk {i}",
                "price": 1000000 * i,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
                "image_url": f"https://res.cloudinary.com/test/p{i}.jpg",
            }
            for i in range(1, 6)
        ]

        raw_text = (
            "Saya merekomendasikan Produk 2 dan Produk 4.\n"
            "```json_product_recommendations\n"
            '[{"id":"p2"},{"id":"p4"},{"id":"unknown"},{"id":"p2"}]'
            "\n```"
        )

        normalized = ai_worker.normalize_hermes_product_block(
            raw_text, products
        )

        self.assertIn('"id": "p2"', normalized)
        self.assertIn('"id": "p4"', normalized)
        self.assertNotIn('"id": "p1"', normalized)
        self.assertNotIn('"id": "p3"', normalized)
        self.assertNotIn('"id": "p5"', normalized)
        self.assertEqual(normalized.count('"id":'), 2)

    def test_normalize_matches_product_names_in_hermes_prose(self):
        products = [
            {
                "id": "p1", "name": "Etalase Aluminium",
                "price": 1800000, "stock": 1,
            },
            {
                "id": "p2", "name": "Rak Aluminium",
                "price": 900000, "stock": 1,
            },
            {
                "id": "p3", "name": "Lemari ACP",
                "price": 2500000, "stock": 1,
            },
        ]

        raw_text = (
            "Saya merekomendasikan Etalase Aluminium dan Rak Aluminium."
        )
        normalized = ai_worker.normalize_hermes_product_block(
            raw_text, products
        )

        self.assertIn('"id": "p1"', normalized)
        self.assertIn('"id": "p2"', normalized)
        self.assertNotIn('"id": "p3"', normalized)
        self.assertEqual(normalized.count('"id":'), 2)




    def test_catalog_facts_still_include_zero_stock_products(self):
        item = {
            "id": "zero-stock", "name": "Lemari Stok Habis",
            "price": 2000000, "stock": 0,
            "image_url": "https://res.cloudinary.com/test/empty.jpg",
        }
        answer = ai_worker.catalog_fact_response("berapa stok Lemari Stok Habis?", [item])
        self.assertIn("Lemari Stok Habis", answer)
        self.assertIn("stok 0", answer)
        self.assertIn('"stock": 0', answer)

    def test_extract_door_counts_various(self):
        self.assertEqual(ai_worker.extract_door_count('cari lemari 3 pintu'), 3)
        self.assertEqual(ai_worker.extract_door_count('butuh yang 4 pt'), 4)
        self.assertEqual(ai_worker.extract_door_count('model satu pintu ada?'), 1)
        self.assertEqual(ai_worker.extract_door_count('meja makan'), None)


    def test_greeting_bypasses_hermes(self):
        prompt = "Halo, apakah AGM Assistant aktif? Jawab singkat dalam bahasa Indonesia."
        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value="Berikut rekomendasi produk yang ditemukan dari katalog AGM.",
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt, prompt, [], "test-conversation", []
            )

        self.assertIn("Halo! Saya AGM Assistant.", response)
        self.assertNotIn("rekomendasi produk", response.lower())
        hermes.assert_not_called()

    def test_greeting_is_safe_from_hermes_timeout(self):
        prompt = "Halo, apakah AGM Assistant aktif?"
        with patch.object(
            ai_worker,
            "call_hermes_cli",
            side_effect=TimeoutError("simulated Hermes timeout"),
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt, prompt, [], "test-conversation", []
            )

        self.assertIn("Halo! Saya AGM Assistant.", response)
        hermes.assert_not_called()

    def test_product_query_returns_safe_message_after_hermes_timeout(self):
        prompt = "Apakah meja aluminium tersedia?"
        with patch.object(
            ai_worker,
            "call_hermes_cli",
            side_effect=TimeoutError("simulated Hermes timeout"),
        ):
            response = ai_worker.generate_ai_response(
                prompt, prompt, [], "test-conversation", []
            )

        self.assertIn("sedang mengalami gangguan", response)
        self.assertNotIn("json_product_recommendations", response)
    def test_factual_cards_are_not_limited_and_recommendations_need_selection(self):
        products = [
            {
                "id": f"p{i}", "name": f"Produk {i}",
                "price": 100000 + i, "stock": 2,
            }
            for i in range(1, 7)
        ]

        normalized = ai_worker.normalize_hermes_product_block(
            "Rekomendasi:", products
        )
        facts = ai_worker.catalog_fact_response(
            "berapa harga produk?", products
        )

        self.assertNotIn("json_product_recommendations", normalized)
        for i in range(1, 7):
            self.assertIn(f'"id": "p{i}"', facts)
    def test_specific_recommendation_without_selection_does_not_create_cards(self):
        products = [
            {
                "id": f"p{i}", "name": f"Produk {i}",
                "price": 100000 + i, "stock": 2,
            }
            for i in range(1, 5)
        ]
        prompt = "Rekomendasikan lemari aluminium"
        hermes_text = (
            "Saya memilih beberapa opsi berdasarkan kebutuhan Anda. "
            "Berikut alasannya."
        )

        with patch.object(
            ai_worker, "call_hermes_cli", return_value=hermes_text
        ):
            response = ai_worker.generate_ai_response(
                prompt, prompt,
                [(item, 10) for item in products],
                "test-conversation", [],
            )

        self.assertIn(hermes_text, response)
        self.assertNotIn("json_product_recommendations", response)
        for i in range(1, 5):
            self.assertNotIn(f'"id": "p{i}"', response)
    def test_recommendation_with_price_and_stock_returns_max_three_cards(self):
        products = [
            {
                "id": f"p{i}",
                "name": f"Produk {i}",
                "price": 100000 * i,
                "stock": 2,
                "unit": "Pcs",
                "image_url": f"https://res.cloudinary.com/test/p{i}.jpg",
            }
            for i in range(1, 7)
        ]

        prompt = (
            "Tolong rekomendasikan 3 produk aluminium untuk kebutuhan rumah. "
            "Tampilkan nama produk, harga, dan stok."
        )
        nl = chr(10)
        hermes_text = (
            "Berikut pilihan produk." + nl
            + "```json_product_recommendations" + nl
            + '[{"id":"p1"},{"id":"p2"},{"id":"p3"},{"id":"p4"},{"id":"p5"}]'
            + nl + "```"
        )

        with patch.object(
            ai_worker, "call_hermes_cli", return_value=hermes_text
        ) as hermes, patch.object(
            ai_worker, "catalog_fact_response"
        ) as facts:
            response = ai_worker.generate_ai_response(
                prompt, prompt,
                [(item, 10) for item in products],
                "test-conversation", [],
            )

        hermes.assert_called_once()
        facts.assert_not_called()
        self.assertEqual(response.count('"id":'), 3)
        self.assertIn('"id": "p1"', response)
        self.assertIn('"id": "p2"', response)
        self.assertIn('"id": "p3"', response)
        self.assertNotIn('"id": "p4"', response)
        self.assertNotIn('"id": "p5"', response)
        self.assertNotIn('"id": "p6"', response)
        self.assertNotIn("Rp 100.000; stok", response)

    def test_factual_price_query_still_returns_all_catalog_products(self):
        products = [
            {
                "id": f"p{i}",
                "name": f"Produk {i}",
                "price": 100000 * i,
                "stock": 2,
            }
            for i in range(1, 7)
        ]

        prompt = "Berapa harga produk yang tersedia?"
        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt, prompt,
                [(item, 10) for item in products],
                "test-conversation", [],
            )

        hermes.assert_not_called()
        for i in range(1, 7):
            self.assertIn(f'"id": "p{i}"', response)


    def test_selected_response_is_stored_as_job_response(self):
        source = Path(ai_worker.__file__).read_text()
        self.assertIn('"response": ai_response_text', source)



if __name__ == '__main__':
    unittest.main()
