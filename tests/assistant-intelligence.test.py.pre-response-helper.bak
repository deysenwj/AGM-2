import os
import unittest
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

    def test_normalize_hermes_product_block_strips_invalid_and_appends_clean(self):
        item = {
            'id': 'abc-123',
            'name': 'Lemari pakaian 2 pt sleding oval',
            'subcategory': 'Lemari pakaian',
            'price': 2600000,
            'discount': 100000,
            'stock': 1,
            'unit': 'Pcs',
            'image_url': 'https://res.cloudinary.com/test/image.jpg'
        }
        raw_text = "Tentu, ini rekomendasi terbaik:\n```json_product_recommendations\n[{\"invalid\": true}]\n```"
        normalized = ai_worker.normalize_hermes_product_block(raw_text, [item])
        self.assertIn('Lemari pakaian 2 pt sleding oval', normalized)
        self.assertIn('2500000', normalized)
        self.assertIn('https://res.cloudinary.com/test/image.jpg', normalized)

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

    def test_recommendations_exclude_out_of_stock_and_missing_images(self):
        products = [
            {
                "id": "available-1", "name": "Lemari Tersedia",
                "price": 3000000, "discount": 100000, "stock": 2,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/available.jpg",
            },
            {
                "id": "empty-stock", "name": "Lemari Stok Habis",
                "price": 2500000, "stock": 0,
                "image_url": "https://res.cloudinary.com/test/empty.jpg",
            },
            {
                "id": "no-image", "name": "Lemari Tanpa Gambar",
                "price": 2000000, "stock": 5,
            },
        ]
        answer = ai_worker.catalog_recommendation_response(products)
        self.assertIn("Lemari Tersedia", answer)
        self.assertIn("stok 2", answer)
        self.assertNotIn("Lemari Stok Habis", answer)
        self.assertNotIn("Lemari Tanpa Gambar", answer)
        self.assertIn("available-1", answer)
        self.assertNotIn("empty-stock", answer)

    def test_recommendation_text_and_cards_use_same_products(self):
        products = [
            {
                "id": "p1", "name": "Etalase Aluminium",
                "price": 1800000, "discount": 100000, "stock": 3,
                "image_url": "https://res.cloudinary.com/test/etalase.jpg",
            },
            {
                "id": "p2", "name": "Rak Aluminium",
                "price": 900000, "stock": 1,
                "image_url": "https://res.cloudinary.com/test/rak.jpg",
            },
        ]
        answer = ai_worker.catalog_recommendation_response(products)
        self.assertIn("Etalase Aluminium", answer)
        self.assertIn("Rak Aluminium", answer)
        self.assertIn('"id": "p1"', answer)
        self.assertIn('"id": "p2"', answer)
        self.assertIn("1.700.000", answer)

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

if __name__ == '__main__':
    unittest.main()
