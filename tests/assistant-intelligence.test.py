import os
import unittest
import re
import json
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

    def test_contextual_alternatives_relax_only_door_count_and_keep_constraints(self):
        catalog = [
            {
                "id": "wardrobe-five-zero",
                "name": "Lemari pakaian ACP 5 pintu",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari ACP",
                "stock": 0,
                "image_url": "https://res.cloudinary.com/test/five-zero.jpg",
            },
            {
                "id": "wardrobe-four-acp",
                "name": "Lemari pakaian ACP 4 pintu",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari ACP",
                "stock": 2,
                "image_url": "https://res.cloudinary.com/test/four-acp.jpg",
            },
            {
                "id": "wardrobe-three-glass",
                "name": "Lemari pakaian kaca 3 pintu",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari kaca",
                "stock": 2,
                "image_url": "https://res.cloudinary.com/test/three-glass.jpg",
            },
            {
                "id": "kitchen-four-acp",
                "name": "Lemari dapur ACP 4 pintu",
                "category": "Furniture",
                "subcategory": "Lemari dapur",
                "description": "Lemari ACP",
                "stock": 3,
                "image_url": "https://res.cloudinary.com/test/kitchen-four.jpg",
            },
            {
                "id": "wardrobe-four-no-image",
                "name": "Lemari pakaian ACP 4 pintu model B",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari ACP",
                "stock": 2,
            },
        ]

        prompt = "Rekomendasikan lemari pakaian ACP 5 pintu"
        candidates = ai_worker.build_contextual_recommendation_candidates(
            prompt,
            catalog,
        )

        self.assertEqual(
            [item["id"] for item in candidates],
            ["wardrobe-four-acp"],
        )
        self.assertEqual(ai_worker.extract_door_count("lemari sepuluh pintu"), 10)
        self.assertEqual(ai_worker.extract_door_count("lemari tujuh pt"), 7)

    def test_unavailable_door_count_uses_hermes_selected_contextual_alternative(self):
        prompt = "Rekomendasikan lemari pakaian ACP 5 pintu"
        catalog = [
            {
                "id": "wardrobe-four",
                "name": "Lemari pakaian ACP 4 pintu",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari pakaian berbahan ACP",
                "price": 2400000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/wardrobe-four.jpg",
            },
            {
                "id": "wardrobe-three",
                "name": "Lemari pakaian ACP 3 pintu",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari pakaian berbahan ACP",
                "price": 2200000,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/wardrobe-three.jpg",
            },
            {
                "id": "kitchen-four",
                "name": "Lemari dapur ACP 4 pintu",
                "category": "Furniture",
                "subcategory": "Lemari dapur",
                "description": "Lemari dapur ACP",
                "price": 2000000,
                "discount": 0,
                "stock": 3,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/kitchen-four.jpg",
            },
            {
                "id": "wardrobe-five-zero",
                "name": "Lemari pakaian ACP 5 pintu",
                "category": "Furniture",
                "subcategory": "Lemari pakaian",
                "description": "Lemari pakaian ACP",
                "price": 3000000,
                "discount": 0,
                "stock": 0,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/wardrobe-five.jpg",
            },
        ]
        hermes_response = (
            "```json_product_recommendations\n"
            + json.dumps([{"id": "wardrobe-four"}])
            + "\n```"
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value=hermes_response,
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                "[KATALOG TEST]",
                [],
                "contextual-door-fallback-test",
                [],
                catalog_snapshot=catalog,
            )

        hermes.assert_called_once()
        hermes_prompt = hermes.call_args.args[0]
        self.assertIn("CONTEXTUAL PRODUCT ALTERNATIVES", hermes_prompt)
        self.assertIn("wardrobe-four", hermes_prompt)
        self.assertNotIn('"id": "kitchen-four"', hermes_prompt)

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual([record["id"] for record in records], ["wardrobe-four"])
        self.assertIn("5 pintu belum ditemukan", response.lower())
        self.assertIn("berbeda dari permintaan", response.lower())
        self.assertNotIn("kitchen-four", block.group(1))
        self.assertNotIn("wardrobe-five-zero", block.group(1))

    def test_product_comparison_matches_each_side_independently(self):
        prompt = (
            "Bandingkan etalase 1 meter dengan "
            "lemari pajang 1 pintu +lampu."
        )

        etalase = {
            "name": "Etalase 1 meter",
            "category": "Furniture",
            "subcategory": "Etalase",
            "description": "",
        }
        lemari = {
            "name": "Lemari pajang 1 pintu +lampu",
            "category": "Furniture",
            "subcategory": "Lemari pajang",
            "description": "",
        }
        unrelated = {
            "name": "Rak aluminium",
            "category": "Furniture",
            "subcategory": "Rak",
            "description": "",
        }

        segments = ai_worker.get_product_comparison_segments(prompt)
        self.assertEqual(len(segments), 2)

        self.assertTrue(
            ai_worker.product_matches_catalog_query(etalase, prompt)
        )
        self.assertTrue(
            ai_worker.product_matches_catalog_query(lemari, prompt)
        )
        self.assertFalse(
            ai_worker.product_matches_catalog_query(unrelated, prompt)
        )

        # Pencarian satu produk tetap menggunakan filter ketat sebelumnya.
        self.assertFalse(
            ai_worker.product_matches_catalog_query(
                etalase, "butuh lemari satu pintu"
            )
        )

    def test_product_comparison_matches_mixed_kitchen_and_furniture(self):
        prompt = (
            "Bandingkan Kitchen Set 3 Pintu dengan Etalase 1 meter."
        )

        kitchen_set = {
            "name": "Kitchen Set 3 Pintu",
            "category": "Furniture",
            "subcategory": "Kitchen",
            "description": "",
        }
        etalase = {
            "name": "Etalase 1 meter",
            "category": "Furniture",
            "subcategory": "Etalase",
            "description": "",
        }
        unrelated = {
            "name": "Lemari pakaian 2 pintu",
            "category": "Furniture",
            "subcategory": "Lemari",
            "description": "",
        }

        self.assertEqual(
            len(ai_worker.get_product_comparison_segments(prompt)), 2
        )
        self.assertTrue(
            ai_worker.product_matches_catalog_query(kitchen_set, prompt)
        )
        self.assertTrue(
            ai_worker.product_matches_catalog_query(etalase, prompt)
        )
        self.assertFalse(
            ai_worker.product_matches_catalog_query(unrelated, prompt)
        )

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
            {
                "id": "m6",
                "name": "Meja kompor kombinasi ACP kaca aluminium",
                "subcategory": "Meja kompor",
                "description": "Bahan aluminium, kaca, dan ACP",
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
        self.assertIn("Meja kompor kombinasi ACP kaca aluminium", response)
        self.assertNotIn("Etalase 1 meter", response)
        self.assertNotIn("Lemari pajang 4 pt ACP", response)
        self.assertIn("panel/penutup", response)
        self.assertIn("bidang bening atau riben", response)
        self.assertIn("profil/rangka", response)
        self.assertIn("Contoh kombinasi material", response)
        self.assertIn("ACP, Kaca, Aluminium", response)
        self.assertNotIn("PVC", response)
        self.assertIn("bukan rincian konstruksi", response.lower())
        self.assertEqual(
            response.count("Meja kompor kombinasi ACP kaca aluminium"), 1
        )
        self.assertNotIn("Etalase 1 meter", response)
        self.assertNotIn("Lemari pajang 4 pt ACP", response)
        self.assertNotIn("Lemari kaca premium", response)
        self.assertNotIn("Meja kayu solid", response)
        self.assertNotIn("json_product_catalog", response)
        self.assertNotIn("json_product_recommendations", response)
        self.assertNotIn("tahan air", response.lower())
        self.assertNotIn("anti rayap", response.lower())

    def test_material_combination_candidate_pool_keeps_full_catalog_for_followup(self):
        catalog = [
            {"id": "acp-kaca-aluminium", "name": "Meja kompor kombinasi"},
            {"id": "acp-pvc", "name": "Bopet TV PVC"},
            {"id": "kaca-only", "name": "Etalase kaca"},
        ]

        candidates = ai_worker.build_material_combination_candidate_pool(catalog)

        self.assertEqual([item for item, _score in candidates], catalog)
        self.assertEqual([score for _item, score in candidates], [0, 0, 0])

    def test_material_combination_followup_uses_history_and_caps_to_three(self):
        prompt = "Ada contoh produk AGM yang menggunakan kombinasi bahan tersebut?"
        history = [
            {
                "role": "user",
                "content": "Apa perbedaan bahan ACP, kaca, dan aluminium?",
            },
            {
                "role": "assistant",
                "content": "Saya sudah menjelaskan fungsi ACP, kaca, dan aluminium.",
            },
        ]

        products = [
            {
                "id": "combo-1",
                "name": "Meja kompor U box lantai dinding ACP",
                "description": "Bahan alumunium, kaca dan ACP",
                "stock": 3,
                "image_url": "https://res.cloudinary.com/test/combo-1.jpg",
            },
            {
                "id": "combo-2",
                "name": "Meja kompor L ACP stiker",
                "description": "Bahan alumunium, ACP dan kaca stiker",
                "stock": 2,
                "image_url": "https://res.cloudinary.com/test/combo-2.jpg",
            },
            {
                "id": "combo-3",
                "name": "Lemari sudut",
                "description": "Bahan aluminium kaca ACP",
                "stock": 1,
                "images": ["https://res.cloudinary.com/test/combo-3.jpg"],
            },
            {
                "id": "not-combo",
                "name": "Bopet TV PVC",
                "description": "Bahan aluminium ACP dan PVC",
                "stock": 5,
                "image_url": "https://res.cloudinary.com/test/not-combo.jpg",
            },
            {
                "id": "not-combo-2",
                "name": "Lemari dapur 3 pintu",
                "description": "Bahan aluminium",
                "stock": 5,
                "image_url": "https://res.cloudinary.com/test/not-combo-2.jpg",
            },
            {
                "id": "combo-4",
                "name": "Meja TV sekat",
                "description": "Bahan aluminium kaca dan ACP",
                "stock": 5,
                "image_url": "https://res.cloudinary.com/test/combo-4.jpg",
            },
        ]

        response = ai_worker.generate_ai_response(
            prompt,
            prompt,
            [(item, 100 - index) for index, item in enumerate(products)],
            "material-combination-followup-test",
            history,
        )

        self.assertIn("Ada. Berikut contoh produk AGM", response)
        self.assertIn("mencantumkan seluruh material yang Anda tanyakan", response)
        self.assertIn("Meja kompor U box lantai dinding ACP", response)
        self.assertIn("Meja kompor L ACP stiker", response)
        self.assertIn("Lemari sudut", response)
        self.assertNotIn("Bopet TV PVC", response)
        self.assertNotIn("Lemari dapur 3 pintu", response)
        self.assertNotIn("Meja TV sekat", response)

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)

        records = json.loads(block.group(1))
        self.assertEqual(len(records), 3)
        self.assertEqual(
            [record["id"] for record in records],
            ["combo-1", "combo-2", "combo-3"],
        )
        self.assertEqual(
            len({record["id"] for record in records}),
            len(records),
        )

    def test_material_combination_followup_without_context_asks_clarification(self):
        prompt = "Ada contoh produk dengan kombinasi bahan tersebut?"

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "material-combination-no-context-test",
                [],
            )

        self.assertIn("Material apa saja", response)
        self.assertNotIn("json_product_recommendations", response)
        hermes.assert_not_called()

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

    def test_product_comparison_filters_zero_stock_hermes_recommendation(self):
        prompt = (
            "Bandingkan etalase 1 meter dengan "
            "lemari pajang 1 pintu +lampu."
        )
        self.assertFalse(ai_worker.is_catalog_recommendation_intent(prompt))

        products = [
            {
                "id": "stocked-etalase",
                "name": "Etalase 1 meter",
                "subcategory": "Etalase",
                "price": 1200000,
                "discount": 50000,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/etalase.jpg",
            },
            {
                "id": "zero-stock-lemari",
                "name": "Lemari pajang 1 pintu +lampu",
                "subcategory": "Lemari pajang",
                "price": 1120000,
                "discount": 50000,
                "stock": 0,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/lemari.jpg",
            },
            {
                "id": "unselected-rak",
                "name": "Rak aluminium",
                "subcategory": "Rak",
                "price": 900000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/rak.jpg",
            },
        ]
        hermes_response = (
            "Perbandingan tepat. Etalase cocok untuk transaksi, "
            "sedangkan lemari pajang cocok untuk display vertikal.\n\n"
            "```json_product_recommendations\n"
            + json.dumps([
                {"id": "stocked-etalase"},
                {"id": "zero-stock-lemari"},
            ])
            + "\n```"
        )

        with patch.object(
            ai_worker, "catalog_fact_response", return_value=None
        ), patch.object(
            ai_worker, "call_hermes_cli", return_value=hermes_response
        ):
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [(item, 10) for item in products],
                "product-comparison-stock-filter-test",
                [],
            )

        self.assertIn("Perbandingan tepat.", response)
        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(
            [record["id"] for record in records],
            ["stocked-etalase"],
        )
        self.assertEqual(records[0]["stock"], 1)
        self.assertNotIn("zero-stock-lemari", block.group(1))
        self.assertNotIn("unselected-rak", block.group(1))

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

    def test_explicit_recommendation_count_supports_up_to_five(self):
        self.assertEqual(
            ai_worker.extract_requested_recommendation_count(
                "Rekomendasi 5 lemari"
            ),
            5,
        )
        self.assertEqual(
            ai_worker.extract_requested_recommendation_count(
                "Rekomendasikan lima lemari"
            ),
            5,
        )
        self.assertEqual(
            ai_worker.extract_requested_recommendation_count(
                "Rekomendasi empat lemari"
            ),
            4,
        )
        self.assertEqual(
            ai_worker.extract_requested_recommendation_count(
                "Rekomendasikan lemari 5 pintu"
            ),
            3,
        )
        self.assertEqual(
            ai_worker.extract_requested_recommendation_count(
                "Rekomendasi lemari"
            ),
            3,
        )
        for prompt in (
            "Rekomendasi 6 lemari",
            "Rekomendasi 10 lemari",
            "Rekomendasikan enam lemari",
            "Rekomendasikan sepuluh lemari",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(
                    ai_worker.extract_requested_recommendation_count(prompt),
                    5,
                )

    def test_recommendation_count_correction_completes_five_same_category(self):
        prompt = "Saya minta 5 kenapa anda hanya memberikan 3"
        previous_prompt = "Rekomendasi 5 lemari"

        catalog = [
            {
                "id": f"wardrobe-{index}",
                "name": f"Lemari Aluminium {index} Pintu",
                "category": "Furniture",
                "subcategory": "Lemari",
                "price": 1000000 + index * 100000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": f"https://res.cloudinary.com/test/wardrobe-{index}.jpg",
            }
            for index in range(1, 6)
        ]
        catalog.append({
            "id": "kitchen-unrelated",
            "name": "Kitchen Set Aluminium",
            "category": "Furniture",
            "subcategory": "Kitchen Set",
            "price": 3000000,
            "discount": 0,
            "stock": 4,
            "unit": "Pcs",
            "image_url": "https://res.cloudinary.com/test/kitchen.jpg",
        })

        history = [
            {"role": "user", "content": previous_prompt},
            {
                "role": "assistant",
                "content": (
                    "Berikut tiga lemari:\n"
                    "```json_product_recommendations\n"
                    + json.dumps([
                        {"id": "wardrobe-1"},
                        {"id": "wardrobe-2"},
                        {"id": "wardrobe-3"},
                    ])
                    + "\n```"
                ),
            },
        ]

        self.assertTrue(
            ai_worker.is_recommendation_count_correction(prompt)
        )
        self.assertEqual(
            ai_worker.extract_requested_recommendation_count(prompt),
            5,
        )

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "recommendation-count-correction-test",
                history,
                catalog_snapshot=catalog,
            )

        hermes.assert_not_called()

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))

        self.assertEqual(len(records), 5)
        self.assertEqual(
            [record["id"] for record in records],
            [f"wardrobe-{index}" for index in range(1, 6)],
        )
        self.assertTrue(all(record["stock"] > 0 for record in records))
        self.assertTrue(all(record["image_url"] for record in records))
        self.assertNotIn("kitchen-unrelated", block.group(1))

    def test_recommendation_count_correction_reports_available_eligible_count(self):
        prompt = "Saya minta 5 kenapa anda hanya memberikan 3"
        previous_prompt = "Rekomendasi 5 lemari"

        catalog = [
            {
                "id": f"wardrobe-{index}",
                "name": f"Lemari Aluminium {index} Pintu",
                "category": "Furniture",
                "subcategory": "Lemari",
                "price": 1000000 + index * 100000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": f"https://res.cloudinary.com/test/wardrobe-{index}.jpg",
            }
            for index in range(1, 5)
        ]

        catalog.extend([
            {
                "id": "wardrobe-zero-stock",
                "name": "Lemari Aluminium Stok Kosong",
                "category": "Furniture",
                "subcategory": "Lemari",
                "price": 1800000,
                "discount": 0,
                "stock": 0,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/zero.jpg",
            },
            {
                "id": "wardrobe-no-image",
                "name": "Lemari Aluminium Tanpa Foto",
                "category": "Furniture",
                "subcategory": "Lemari",
                "price": 1900000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
            },
        ])

        history = [
            {"role": "user", "content": previous_prompt},
            {
                "role": "assistant",
                "content": (
                    "Berikut rekomendasi lemari:\n"
                    "```json_product_recommendations\n"
                    + json.dumps([
                        {"id": "wardrobe-1"},
                        {"id": "wardrobe-2"},
                        {"id": "wardrobe-3"},
                    ])
                    + "\n```"
                ),
            },
        ]

        response = ai_worker.generate_ai_response(
            prompt,
            prompt,
            [],
            "recommendation-count-available-test",
            history,
            catalog_snapshot=catalog,
        )

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))

        self.assertEqual(len(records), 4)
        self.assertIn("empat pilihan", response.lower())
        self.assertNotIn("lima pilihan", response.lower())
        self.assertNotIn("wardrobe-zero-stock", block.group(1))
        self.assertNotIn("wardrobe-no-image", block.group(1))


    def test_recommendation_count_correction_without_history_asks_context(self):
        prompt = "Saya minta 5 kenapa anda hanya memberikan 3"

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "recommendation-count-no-history-test",
                [],
                catalog_snapshot=[],
            )

        hermes.assert_not_called()
        self.assertIn("jenis produk", response.lower())


    def test_previous_recommendation_price_followup_uses_exact_catalog_ids(self):
        prompt = "Berikan informasi harga dari produk rekomendasi anda"

        catalog = [
            {
                "id": "recommended-1",
                "name": "Lemari Pajang 4 Pintu",
                "price": 4500000,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/one.jpg",
            },
            {
                "id": "recommended-2",
                "name": "Lemari Dapur 3 Pintu",
                "price": 2100000,
                "discount": 100000,
                "stock": 0,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/two.jpg",
            },
            {
                "id": "unrelated-product",
                "name": "Meja Kompor Aluminium",
                "price": 900000,
                "discount": 0,
                "stock": 3,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/other.jpg",
            },
        ]

        history = [
            {
                "role": "user",
                "content": "Rekomendasi dua lemari",
            },
            {
                "role": "assistant",
                "content": (
                    "Rekomendasi sebelumnya:\n"
                    "```json_product_recommendations\n"
                    + json.dumps([
                        {"id": "recommended-1"},
                        {"id": "recommended-2"},
                    ])
                    + "\n```"
                ),
            },
        ]

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "previous-recommendation-price-test",
                history,
                catalog_snapshot=catalog,
            )

        hermes.assert_not_called()
        self.assertIn("Lemari Pajang 4 Pintu", response)
        self.assertIn("Lemari Dapur 3 Pintu", response)
        self.assertIn("stok tercatat 0", response)
        self.assertNotIn("Meja Kompor Aluminium", response)

        block = re.search(
            r"```json_product_catalog\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(
            [record["id"] for record in records],
            ["recommended-1", "recommended-2"],
        )

    def test_named_previous_recommendation_price_returns_only_named_product(self):
        prompt = (
            "Berapa harga Lemari Pajang 8 Pintu yang tadi Anda rekomendasikan? "
            "Berapa stok yang tersedia?"
        )

        catalog = [
            {
                "id": "recommended-1",
                "name": "Lemari Pajang 4 Pintu",
                "price": 4500000,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/one.jpg",
            },
            {
                "id": "recommended-2",
                "name": "Lemari Pajang 8 Pintu",
                "price": 3150000,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/two.jpg",
            },
            {
                "id": "unrelated-product",
                "name": "Meja Kompor Aluminium",
                "price": 900000,
                "discount": 0,
                "stock": 3,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/other.jpg",
            },
        ]

        history = [
            {"role": "user", "content": "Rekomendasikan dua lemari"},
            {
                "role": "assistant",
                "content": (
                    "Berikut rekomendasinya:\n"
                    "```json_product_recommendations\n"
                    + json.dumps([
                        {"id": "recommended-1"},
                        {"id": "recommended-2"},
                    ])
                    + "\n```"
                ),
            },
        ]

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "named-previous-price-test",
                history,
                catalog_snapshot=catalog,
            )

        hermes.assert_not_called()
        self.assertIn("Lemari Pajang 8 Pintu", response)
        self.assertNotIn("Lemari Pajang 4 Pintu", response)
        self.assertNotIn("Meja Kompor Aluminium", response)

        block = re.search(
            r"```json_product_catalog\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(
            [record["id"] for record in records],
            ["recommended-2"],
        )

    def test_explicit_outside_recommendation_price_without_catalog_name_does_not_dump_previous_products(self):
        prompt = (
            "Berapa harga dan stok [nama produk lain] yang tidak termasuk "
            "dalam lima rekomendasi sebelumnya?"
        )

        catalog = [
            {
                "id": "recommended-1",
                "name": "Lemari Pajang 4 Pintu",
                "price": 4500000,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
            },
        ]

        history = [
            {"role": "user", "content": "Rekomendasikan lemari"},
            {
                "role": "assistant",
                "content": (
                    "Rekomendasi:\n"
                    "```json_product_recommendations\n"
                    + json.dumps([{"id": "recommended-1"}])
                    + "\n```"
                ),
            },
        ]

        resolved = ai_worker.extract_previous_recommendation_products(
            history, catalog
        )
        self.assertEqual(
            [item["id"] for item in resolved],
            ["recommended-1"],
        )

        response = ai_worker.generate_ai_response(
            prompt,
            prompt,
            [],
            "explicit-outside-placeholder-test",
            history,
            catalog_snapshot=catalog,
        )

        self.assertIn("belum dapat diidentifikasi", response.lower())
        self.assertNotIn("Lemari Pajang 4 Pintu", response)
        self.assertNotIn("harga referensi katalog", response)
        self.assertNotIn("json_product_catalog", response)

    def test_named_catalog_product_outside_previous_recommendations_is_answered_from_exact_catalog(self):
        prompt = (
            "Berapa harga dan stok Etalase 1 meter yang tidak termasuk "
            "dalam lima rekomendasi sebelumnya?"
        )

        catalog = [
            {
                "id": "recommended-1",
                "name": "Lemari Pajang 4 Pintu",
                "price": 4500000,
                "discount": 0,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/one.jpg",
            },
            {
                "id": "outside-etalase",
                "name": "Etalase 1 meter",
                "price": 1200000,
                "discount": 50000,
                "stock": 1,
                "unit": "Pcs",
                "image_url": "https://res.cloudinary.com/test/etalase.jpg",
            },
        ]

        history = [
            {"role": "user", "content": "Rekomendasikan lemari"},
            {
                "role": "assistant",
                "content": (
                    "Rekomendasi:\n"
                    "```json_product_recommendations\n"
                    + json.dumps([{"id": "recommended-1"}])
                    + "\n```"
                ),
            },
        ]

        response = ai_worker.generate_ai_response(
            prompt,
            prompt,
            [],
            "outside-etalase-exact-catalog-test",
            history,
            catalog_snapshot=catalog,
        )

        self.assertIn("Etalase 1 meter", response)
        self.assertIn("Rp 1.150.000", response)
        self.assertIn("stok tercatat 1 Pcs", response)
        self.assertNotIn("Lemari Pajang 4 Pintu", response)

        block = re.search(
            r"```json_product_catalog\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(
            [record["id"] for record in records],
            ["outside-etalase"],
        )

    def test_exclusion_stock_query_returns_only_other_in_stock_products(self):
        prompt = (
            "Selain Etalase 1 meter, apakah ada produk etalase kaca lain "
            "yang stoknya tersedia?"
        )

        excluded = {
            "id": "excluded-etalase",
            "name": "Etalase 1 meter",
            "category": "Furniture",
            "subcategory": "Etalase",
            "description": "Bahan alumunium kaca",
            "stock": 1,
            "unit": "Pcs",
            "image_url": "https://res.cloudinary.com/test/excluded.jpg",
        }
        alternative = {
            "id": "alternative-etalase",
            "name": "Etalase Kaca 2 meter",
            "category": "Furniture",
            "subcategory": "Etalase",
            "description": "Etalase kaca",
            "stock": 2,
            "unit": "Pcs",
            "image_url": "https://res.cloudinary.com/test/alternative.jpg",
        }
        zero_stock = {
            "id": "zero-stock-etalase",
            "name": "Etalase Kaca 3 meter",
            "category": "Furniture",
            "subcategory": "Etalase",
            "description": "Etalase kaca",
            "stock": 0,
            "unit": "Pcs",
            "image_url": "https://res.cloudinary.com/test/zero.jpg",
        }
        unrelated = {
            "id": "unrelated-rak",
            "name": "Rak Kaca 2 Tingkat",
            "category": "Furniture",
            "subcategory": "Rak",
            "description": "Rak kaca",
            "stock": 4,
            "unit": "Pcs",
            "image_url": "https://res.cloudinary.com/test/rak.jpg",
        }

        catalog = [excluded, alternative, zero_stock, unrelated]

        with patch.object(ai_worker, "call_hermes_cli") as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [(excluded, 10)],
                "exclusion-stock-alternative-test",
                [],
                catalog_snapshot=catalog,
            )

        hermes.assert_not_called()
        self.assertIn("Etalase Kaca 2 meter", response)
        self.assertNotIn("Etalase 1 meter", response)
        self.assertNotIn("Etalase Kaca 3 meter", response)
        self.assertNotIn("Rak Kaca 2 Tingkat", response)

        block = re.search(
            r"```json_product_catalog\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(
            [record["id"] for record in records],
            ["alternative-etalase"],
        )
        self.assertTrue(all(record["stock"] > 0 for record in records))

    def test_exclusion_stock_query_without_alternatives_returns_no_product_card(self):
        prompt = (
            "Selain Etalase 1 meter, apakah ada produk etalase kaca lain "
            "yang stoknya tersedia?"
        )

        catalog = [
            {
                "id": "excluded-etalase",
                "name": "Etalase 1 meter",
                "category": "Furniture",
                "subcategory": "Etalase",
                "stock": 1,
                "unit": "Pcs",
            },
            {
                "id": "zero-stock-etalase",
                "name": "Etalase Kaca 2 meter",
                "category": "Furniture",
                "subcategory": "Etalase",
                "description": "Etalase kaca",
                "stock": 0,
                "unit": "Pcs",
            },
        ]

        response = ai_worker.generate_ai_response(
            prompt,
            prompt,
            [(catalog[0], 10)],
            "exclusion-stock-empty-test",
            [],
            catalog_snapshot=catalog,
        )

        self.assertIn("belum ada produk lain", response.lower())
        self.assertNotIn("Etalase 1 meter", response)
        self.assertNotIn("Etalase Kaca 2 meter", response)
        self.assertNotIn("json_product_catalog", response)

    def test_exclusion_stock_query_with_unmatched_name_does_not_dump_catalog(self):
        prompt = (
            "Selain Etalase Super X, apakah ada produk etalase lain "
            "yang stoknya tersedia?"
        )

        catalog = [
            {
                "id": "etalase-1",
                "name": "Etalase 1 meter",
                "category": "Furniture",
                "subcategory": "Etalase",
                "stock": 1,
                "unit": "Pcs",
            },
        ]

        response = ai_worker.generate_ai_response(
            prompt,
            prompt,
            [(catalog[0], 10)],
            "exclusion-stock-unknown-name-test",
            [],
            catalog_snapshot=catalog,
        )

        self.assertIn("belum dapat dicocokkan", response.lower())
        self.assertNotIn("Etalase 1 meter", response)
        self.assertNotIn("json_product_catalog", response)

    def test_previous_recommendation_comparison_is_scoped_to_last_cards(self):
        prompt = (
            "Dari lima produk tadi, mana yang paling cocok untuk pajangan "
            "toko dengan ruang terbatas? Bandingkan kelebihannya."
        )

        allowed = [
            {
                "id": f"prior-{index}",
                "name": name,
                "category": "Furniture",
                "subcategory": "Lemari",
                "description": "Data katalog produk",
                "stock": 2,
                "unit": "Pcs",
            }
            for index, name in enumerate([
                "Lemari Pajang 4 Pintu",
                "Lemari 4 pt belah 8",
                "Lemari Sudut",
                "Lemari 3 pt Taperwer",
                "Lemari Pajang 8 Pintu",
            ], start=1)
        ]
        forbidden = [
            {
                "id": "not-prior-1",
                "name": "Lemari ACP 2 Pintu Sleding UK 120",
                "stock": 2,
                "unit": "Pcs",
            },
            {
                "id": "not-prior-2",
                "name": "Lemari Pakaian 2 pt Sleding Oval",
                "stock": 2,
                "unit": "Pcs",
            },
        ]
        catalog = allowed + forbidden
        history = [
            {"role": "user", "content": "Rekomendasikan 5 produk lemari."},
            {
                "role": "assistant",
                "content": (
                    "Berikut lima pilihan.\n"
                    "```json_product_recommendations\n"
                    + json.dumps(
                        [{"id": item["id"]} for item in allowed],
                        ensure_ascii=False,
                    )
                    + "\n```"
                ),
            },
        ]

        # Hermes attempts to introduce a sixth, unlisted catalog product.
        hermes_output = (
            "Lemari Sudut bisa dipertimbangkan. "
            "Alternatifnya Lemari ACP 2 Pintu Sleding UK 120."
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value=hermes_output,
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                "FULL CATALOG MUST NOT BE PASSED TO THIS FOLLOW-UP",
                [(item, 10) for item in forbidden],
                "previous-recommendation-comparison-scope-test",
                history,
                catalog_snapshot=catalog,
            )

        hermes.assert_called_once()
        submitted_prompt = hermes.call_args.args[0]
        self.assertEqual(hermes.call_args.kwargs.get("history"), [])

        for item in allowed:
            self.assertIn(item["name"], submitted_prompt)
            self.assertIn(item["name"], response)

        for item in forbidden:
            self.assertNotIn(item["name"], submitted_prompt)
            self.assertNotIn(item["name"], response)

        self.assertIn("belum cukup", response.lower())

    def test_previous_recommendation_comparison_detection_requires_reference(self):
        self.assertTrue(
            ai_worker.is_previous_recommendation_comparison_query(
                "Dari lima produk tadi, mana yang paling cocok? Bandingkan kelebihannya."
            )
        )

        natural_followups = [
            "Bandingkan kelima produk yang baru Anda rekomendasikan tadi.",
            "Bandingkan produk yang Anda rekomendasikan tadi.",
            "Bandingkan produk yang tadi Anda rekomendasikan.",
            "Bandingkan pilihan yang barusan Anda sarankan.",
            "Bandingkan produk yang baru saja direkomendasikan sebelumnya.",
            "Bandingkan semua produk yang baru kamu rekomendasikan.",
            "Bandingkan semua produk yang baru saja kamu rekomendasikan.",
            "Bandingkan produk yang tadi kamu rekomendasikan.",
            "Bandingkan produk yang kamu rekomendasikan tadi.",
            "Bandingkan ketiga lemari yang tadi kamu rekomendasikan.",
            "Bandingkan ketiga lemari pakaian yang tadi kamu rekomendasikan.",
            "Bandingkan dua etalase yang tadi Anda rekomendasikan.",
            "Bandingkan ketiga produk yang tadi kamu rekomendasikan.",
        ]

        for prompt in natural_followups:
            with self.subTest(prompt=prompt):
                self.assertTrue(
                    ai_worker.is_previous_recommendation_comparison_query(prompt)
                )

        self.assertFalse(
            ai_worker.is_previous_recommendation_comparison_query(
                "Bandingkan etalase 1 meter dengan lemari pajang 1 meter."
            )
        )

        self.assertFalse(
            ai_worker.is_previous_recommendation_comparison_query(
                "Bandingkan tiga lemari yang tersedia di katalog."
            )
        )




    def test_previous_recommendation_reference_detects_category_and_ordinal_phrases(self):
        stock_prompt = (
            "Dari ketiga lemari tersebut, mana yang stoknya paling banyak?"
        )
        stock_followup = (
            "Berapa stok masing-masing dari ketiga lemari "
            "yang kamu rekomendasikan tadi?"
        )
        comparison_prompt = (
            "Bandingkan ketiga lemari yang tadi kamu rekomendasikan."
        )

        self.assertTrue(
            ai_worker.has_previous_recommendation_reference(stock_prompt)
        )
        self.assertTrue(
            ai_worker.is_previous_recommendation_fact_query(stock_prompt)
        )
        self.assertTrue(
            ai_worker.is_previous_recommendation_superlative_query(stock_prompt)
        )
        self.assertFalse(
            ai_worker.is_previous_recommendation_comparison_query(stock_prompt)
        )
        self.assertTrue(
            ai_worker.is_previous_recommendation_fact_query(stock_followup)
        )
        self.assertTrue(
            ai_worker.is_previous_recommendation_comparison_query(
                comparison_prompt
            )
        )

        self.assertFalse(
            ai_worker.is_previous_recommendation_fact_query(
                "Berapa stok lemari yang paling banyak di seluruh katalog?"
            )
        )


    def test_previous_recommendation_stock_superlative_never_dumps_full_catalog(self):
        allowed = [
            {
                "id": "closet-1",
                "name": "Lemari acp 2 pintu sleding UK 120",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "description": "Kaca acp",
                "price": 2700000,
                "discount": 100000,
                "stock": 2,
                "unit": "Pcs",
            },
            {
                "id": "closet-2",
                "name": "Lemari pakaian 2 pt sleding oval",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "description": "Bahan alumunium acp",
                "price": 2500000,
                "discount": 100000,
                "stock": 1,
                "unit": "Pcs",
            },
            {
                "id": "closet-3",
                "name": "Lemari pakaian acp 3 pt oval",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "description": "Bahan alumunium acp",
                "price": 2500000,
                "discount": 100000,
                "stock": 1,
                "unit": "Pcs",
            },
        ]
        forbidden = {
            "id": "outside-1",
            "name": "Lemari pajang 4 pintu",
            "category": "Furniture",
            "subcategory": "Lemari Pajang",
            "description": "Produk katalog lain",
            "price": 1000000,
            "discount": 0,
            "stock": 99,
            "unit": "Pcs",
        }
        catalog = allowed + [forbidden]

        history = [
            {
                "role": "user",
                "content": (
                    "Rekomendasikan maksimal 3 produk lemari pakaian "
                    "yang stoknya tersedia."
                ),
            },
            {
                "role": "assistant",
                "content": (
                    "Berikut tiga pilihan.\n"
                    "```json_product_recommendations\n"
                    + json.dumps(
                        [{"id": item["id"]} for item in allowed],
                        ensure_ascii=False,
                    )
                    + "\n```"
                ),
            },
            {
                "role": "user",
                "content": (
                    "Berapa stok masing-masing dari ketiga lemari "
                    "yang kamu rekomendasikan tadi?"
                ),
            },
            {
                "role": "assistant",
                "content": "Stok katalog telah ditampilkan untuk tiga produk.",
            },
        ]

        prompt = (
            "Dari ketiga lemari tersebut, mana yang stoknya paling banyak?"
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            side_effect=AssertionError(
                "Stock superlative must use exact previous catalog IDs"
            ),
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [(forbidden, 10)],
                "previous-recommendation-stock-superlative-test",
                history,
                catalog_snapshot=catalog,
            )

        hermes.assert_not_called()
        self.assertIn(allowed[0]["name"], response)
        self.assertIn("2 Pcs", response)

        for item in allowed[1:]:
            self.assertNotIn(item["name"], response)

        self.assertNotIn(forbidden["name"], response)
        self.assertNotIn("json_product_catalog", response)
        self.assertNotIn("json_product_recommendations", response)


    def test_previous_recommendation_cheapest_selects_only_tied_lowest_prices(self):
        allowed = [
            {
                "id": "closet-1",
                "name": "Lemari acp 2 pintu sleding UK 120",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "price": 2700000,
                "discount": 100000,
                "stock": 2,
                "unit": "Pcs",
            },
            {
                "id": "closet-2",
                "name": "Lemari pakaian 2 pt sleding oval",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "price": 2500000,
                "discount": 100000,
                "stock": 1,
                "unit": "Pcs",
            },
            {
                "id": "closet-3",
                "name": "Lemari pakaian acp 3 pt oval",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "price": 2500000,
                "discount": 100000,
                "stock": 1,
                "unit": "Pcs",
            },
        ]

        history = [
            {
                "role": "user",
                "content": "Rekomendasikan tiga lemari pakaian.",
            },
            {
                "role": "assistant",
                "content": (
                    "Berikut rekomendasinya.\n"
                    "```json_product_recommendations\n"
                    + json.dumps(
                        [{"id": item["id"]} for item in allowed],
                        ensure_ascii=False,
                    )
                    + "\n```"
                ),
            },
        ]

        prompt = "Mana yang paling murah dari ketiga lemari tersebut?"

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            side_effect=AssertionError(
                "Price superlative must use exact previous catalog IDs"
            ),
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [],
                "previous-recommendation-cheapest-test",
                history,
                catalog_snapshot=allowed,
            )

        hermes.assert_not_called()
        self.assertNotIn(allowed[0]["name"], response)
        self.assertIn(allowed[1]["name"], response)
        self.assertIn(allowed[2]["name"], response)
        self.assertIn("Rp2.400.000", response)


    def test_previous_recommendation_comparison_after_stock_followup_keeps_original_three_cards(self):
        prompt = "Bandingkan ketiga lemari yang tadi kamu rekomendasikan."

        allowed = [
            {
                "id": "closet-1",
                "name": "Lemari acp 2 pintu sleding UK 120",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "description": "Data katalog lemari ACP dua pintu",
                "stock": 2,
                "unit": "Pcs",
                "price": 1500000,
            },
            {
                "id": "closet-2",
                "name": "Lemari pakaian 2 pt sleding oval",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "description": "Data katalog lemari pakaian dua pintu",
                "stock": 1,
                "unit": "Pcs",
                "price": 1250000,
            },
            {
                "id": "closet-3",
                "name": "Lemari pakaian acp 3 pt oval",
                "category": "Furniture",
                "subcategory": "Lemari Pakaian",
                "description": "Data katalog lemari ACP tiga pintu",
                "stock": 1,
                "unit": "Pcs",
                "price": 1750000,
            },
        ]

        forbidden = {
            "id": "closet-forbidden",
            "name": "Lemari Sudut",
            "category": "Furniture",
            "subcategory": "Lemari Pakaian",
            "description": "Produk lain di katalog, bukan rekomendasi sebelumnya",
            "stock": 4,
            "unit": "Pcs",
        }

        catalog = allowed + [forbidden]

        history = [
            {
                "role": "user",
                "content": "Rekomendasikan maksimal 3 produk lemari pakaian yang stoknya tersedia.",
            },
            {
                "role": "assistant",
                "content": (
                    "Berikut tiga pilihan lemari.\n"
                    "```json_product_recommendations\n"
                    + json.dumps(
                        [{"id": item["id"]} for item in allowed],
                        ensure_ascii=False,
                    )
                    + "\n```"
                ),
            },
            {
                "role": "user",
                "content": "Berapa stok masing-masing dari ketiga lemari yang kamu rekomendasikan tadi?",
            },
            {
                "role": "assistant",
                "content": (
                    "Stok referensi katalog tersedia.\n"
                    "```json_product_catalog\n"
                    + json.dumps(
                        [{"id": item["id"]} for item in allowed],
                        ensure_ascii=False,
                    )
                    + "\n```"
                ),
            },
        ]

        hermes_output = (
            "Ketiga lemari dapat dibandingkan berdasarkan data katalog. "
            + " | ".join(item["name"] for item in allowed)
            + ". Data harga dan stok tetap perlu dikonfirmasi kepada CS."
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value=hermes_output,
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                "FULL CATALOG MUST NOT BE USED AS THE COMPARISON SCOPE",
                [(forbidden, 10)],
                "comparison-after-stock-followup-test",
                history,
                catalog_snapshot=catalog,
            )

        hermes.assert_called_once()
        submitted_prompt = hermes.call_args.args[0]
        self.assertEqual(hermes.call_args.kwargs.get("history"), [])

        for item in allowed:
            self.assertIn(item["name"], submitted_prompt)
            self.assertIn(item["name"], response)

        self.assertNotIn(forbidden["name"], submitted_prompt)
        self.assertNotIn(forbidden["name"], response)
        self.assertNotIn("json_product_recommendations", response)
        self.assertNotIn("json_product_catalog", response)

    def test_unlisted_two_word_catalog_product_name_is_rejected(self):
        allowed = [{"id": "allowed-1", "name": "Lemari Pajang 4 Pintu"}]
        catalog = allowed + [{"id": "outside-1", "name": "Lemari Sudut"}]

        self.assertTrue(
            ai_worker.contains_unlisted_catalog_product_mention(
                "Alternatif lainnya adalah Lemari Sudut.",
                allowed,
                catalog,
            )
        )

    def test_unlisted_distinctive_single_word_product_name_is_rejected(self):
        allowed = [{"id": "allowed-1", "name": "Lemari Pajang 4 Pintu"}]
        catalog = allowed + [{"id": "outside-1", "name": "Asterion"}]

        self.assertTrue(
            ai_worker.contains_unlisted_catalog_product_mention(
                "Produk Asterion juga dapat dipilih.",
                allowed,
                catalog,
            )
        )

    def test_generic_single_word_is_not_treated_as_product_mention(self):
        allowed = [{"id": "allowed-1", "name": "Lemari Pajang 4 Pintu"}]
        catalog = allowed + [{"id": "outside-1", "name": "Lemari"}]

        self.assertFalse(
            ai_worker.contains_unlisted_catalog_product_mention(
                "Lemari tersebut cocok untuk kebutuhan pajangan.",
                allowed,
                catalog,
            )
        )

    def test_short_unlisted_name_inside_allowed_full_name_is_not_flagged(self):
        allowed = [{"id": "allowed-1", "name": "Lemari Sudut 3 Pintu"}]
        catalog = allowed + [{"id": "outside-1", "name": "Lemari Sudut"}]

        self.assertFalse(
            ai_worker.contains_unlisted_catalog_product_mention(
                "Lemari Sudut 3 Pintu termasuk rekomendasi sebelumnya.",
                allowed,
                catalog,
            )
        )

    def test_short_unlisted_name_separately_mentioned_is_rejected(self):
        allowed = [{"id": "allowed-1", "name": "Lemari Sudut 3 Pintu"}]
        catalog = allowed + [{"id": "outside-1", "name": "Lemari Sudut"}]

        self.assertTrue(
            ai_worker.contains_unlisted_catalog_product_mention(
                "Lemari Sudut 3 Pintu tersedia. Alternatifnya Lemari Sudut.",
                allowed,
                catalog,
            )
        )

    def test_five_requested_recommendations_produce_five_cards(self):
        prompt = "Rekomendasi 5 lemari"
        products = [
            {
                "id": f"wardrobe-{index}",
                "name": f"Lemari Aluminium {index} Pintu",
                "subcategory": "Lemari",
                "price": 1000000 + index * 100000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": (
                    f"https://res.cloudinary.com/test/wardrobe-{index}.jpg"
                ),
            }
            for index in range(1, 6)
        ]

        hermes_response = (
            "Saya memilih produk yang paling relevan.\n"
            "```json_product_recommendations\n"
            + json.dumps([{"id": "wardrobe-1"}])
            + "\n```"
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value=hermes_response,
        ):
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [(item, 10) for item in products],
                "five-recommendation-test",
                [],
            )

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))

        self.assertEqual(len(records), 5)
        self.assertEqual(
            [record["id"] for record in records],
            [f"wardrobe-{index}" for index in range(1, 6)],
        )
        self.assertTrue(all(record["stock"] > 0 for record in records))
        self.assertTrue(all(record["image_url"] for record in records))
        self.assertIn("lima pilihan", response.lower())

    def test_five_requested_recommendations_backfill_from_full_catalog(self):
        prompt = "Rekomendasi 5 lemari"

        catalog = [
            {
                "id": f"snapshot-wardrobe-{index}",
                "name": f"Lemari Aluminium {index} Pintu",
                "category": "Furniture",
                "subcategory": "Lemari",
                "description": "Lemari aluminium",
                "price": 1000000 + index * 100000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": f"https://res.cloudinary.com/test/snapshot-{index}.jpg",
            }
            for index in range(1, 6)
        ]

        matched = catalog[:3]
        expected_ids = [item["id"] for item in catalog]

        hermes_response = (
            "Saya memilih produk yang relevan.\n"
            "```json_product_recommendations\n"
            + json.dumps([{"id": item_id} for item_id in expected_ids])
            + "\n```"
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value=hermes_response,
        ):
            response = ai_worker.generate_ai_response(
                prompt,
                "[KATALOG TEST]",
                [(item, 10) for item in matched],
                "five-products-full-catalog-backfill-test",
                [],
                catalog_snapshot=catalog,
            )

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block, msg=f"Recommendation block missing: {response!r}")

        records = json.loads(block.group(1))
        self.assertEqual(len(records), 5)
        self.assertEqual(
            {record["id"] for record in records},
            set(expected_ids),
        )
        self.assertTrue(all(record["stock"] > 0 for record in records))
        self.assertTrue(all(record["image_url"] for record in records))

    def test_general_recommendation_still_defaults_to_three_cards(self):
        prompt = "Rekomendasi lemari"
        products = [
            {
                "id": f"default-wardrobe-{index}",
                "name": f"Lemari Aluminium {index} Pintu",
                "subcategory": "Lemari",
                "price": 1000000 + index * 100000,
                "discount": 0,
                "stock": 2,
                "unit": "Pcs",
                "image_url": (
                    f"https://res.cloudinary.com/test/default-{index}.jpg"
                ),
            }
            for index in range(1, 6)
        ]

        hermes_response = (
            "Saya memilih produk yang paling relevan.\n"
            "```json_product_recommendations\n"
            + json.dumps([{"id": "default-wardrobe-1"}])
            + "\n```"
        )

        with patch.object(
            ai_worker,
            "call_hermes_cli",
            return_value=hermes_response,
        ):
            response = ai_worker.generate_ai_response(
                prompt,
                prompt,
                [(item, 10) for item in products],
                "default-three-recommendation-test",
                [],
            )

        block = re.search(
            r"```json_product_recommendations\s*(.*?)\s*```",
            response,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(len(records), 3)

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

    def test_laya_advisory_includes_confident_intent_and_handoff(self):
        result = {
            "status": "ok",
            "model": "convaiinnovations/laya-multilingual",
            "latency_ms": 1500,
            "fields": {
                "business_intent": {
                    "valid": True,
                    "prediction": "custom_order",
                    "confidence": 0.9421,
                },
                "requests_human": {
                    "valid": True,
                    "prediction": True,
                    "probability_true": 0.9191,
                    "confidence": 0.9191,
                },
                "domain": {
                    "valid": True,
                    "prediction": "out_of_scope",
                    "confidence": 0.99,
                },
                "needs_clarification": {
                    "valid": True,
                    "prediction": True,
                    "confidence": 0.99,
                },
            },
        }
        with patch.object(
            ai_worker, "request_laya_classification", return_value=result
        ):
            context = ai_worker.build_laya_advisory_context(
                "Saya ingin pesan kitchen set custom."
            )

        self.assertIn("custom_order", context)
        self.assertIn("berbicara dengan admin atau CS", context)
        self.assertNotIn("out_of_scope", context)
        self.assertNotIn("needs_clarification", context)

    def test_laya_advisory_ignores_low_confidence_predictions(self):
        result = {
            "status": "ok",
            "model": "convaiinnovations/laya-multilingual",
            "latency_ms": 1500,
            "fields": {
                "business_intent": {
                    "valid": True,
                    "prediction": "store_info",
                    "confidence": 0.2595,
                },
                "requests_human": {
                    "valid": True,
                    "prediction": False,
                    "probability_true": 0.01,
                    "confidence": 0.99,
                },
            },
        }
        with patch.object(
            ai_worker, "request_laya_classification", return_value=result
        ):
            context = ai_worker.build_laya_advisory_context(
                "Di mana alamat Toko AGM 2?"
            )

        self.assertEqual(context, "")

    def test_laya_advisory_falls_back_when_classifier_unavailable(self):
        with patch.object(
            ai_worker, "request_laya_classification", return_value=None
        ):
            context = ai_worker.build_laya_advisory_context(
                "Saya mencari lemari."
            )

        self.assertEqual(context, "")

    def test_laya_context_is_injected_into_hermes_prompt(self):
        result = {
            "status": "ok",
            "model": "convaiinnovations/laya-multilingual",
            "latency_ms": 1500,
            "fields": {
                "business_intent": {
                    "valid": True,
                    "prediction": "custom_order",
                    "confidence": 0.9421,
                },
                "requests_human": {
                    "valid": True,
                    "prediction": False,
                    "probability_true": 0.01,
                    "confidence": 0.99,
                },
            },
        }
        prompt = "Saya ingin pesan kitchen set custom."

        with patch.object(
            ai_worker, "request_laya_classification", return_value=result
        ), patch.object(
            ai_worker, "call_hermes_cli", return_value="MOCK_HERMES_RESPONSE"
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt, "BASE_PROMPT", [], "laya-regression-test", []
            )

        self.assertEqual(response, "MOCK_HERMES_RESPONSE")
        hermes.assert_called_once()
        hermes_prompt = hermes.call_args.args[0]
        self.assertIn("KLASIFIKASI LAYA", hermes_prompt)
        self.assertIn("custom_order", hermes_prompt)

    def test_design_state_extractor_accepts_fenced_and_plain_type_alias(self):
        newline = chr(10)
        fence = chr(96) * 3
        payload = json.dumps({
            "type": "kitchen_set",
            "shape": "L",
            "dimensions": {
                "length": None,
                "width": None,
                "unit": "cm",
            },
        })

        plain = (
            "Berikut draf desain."
            + newline
            + "json_design_state"
            + newline
            + payload
            + newline
        )

        parsed, span = ai_worker.extract_json_design_state_block(plain)

        self.assertIsInstance(parsed, dict)
        self.assertEqual(parsed.get("category"), "kitchen_set")
        self.assertNotIn("type", parsed)
        self.assertIsNotNone(span)
        self.assertTrue(plain[span[0]:span[1]].startswith("json_design_state"))

        fenced = (
            "Draf desain."
            + newline
            + fence + "json_design_state"
            + newline
            + payload
            + newline
            + fence
        )

        fenced_parsed, fenced_span = (
            ai_worker.extract_json_design_state_block(fenced)
        )

        self.assertEqual(fenced_parsed.get("category"), "kitchen_set")
        self.assertNotIn("type", fenced_parsed)
        self.assertIsNotNone(fenced_span)
        self.assertTrue(
            fenced[fenced_span[0]:fenced_span[1]].startswith(
                fence + "json_design_state"
            )
        )

    def test_design_followup_without_state_requests_context_before_catalog(self):
        from unittest.mock import patch

        prompt = (
            "Ubah warna panel ACP menjadi hitam. Pertahankan bentuk L "
            "dan seluruh dimensi sebelumnya. Jangan mengubah material rangka aluminium."
        )

        self.assertTrue(
            ai_worker.is_design_state_modification_without_state(prompt)
        )
        self.assertFalse(
            ai_worker.is_design_state_modification_without_state(
                "Tampilkan seluruh produk kitchen set yang tersedia."
            )
        )

        with patch.object(ai_worker, "call_hermes_cli") as hermes_mock:
            response = ai_worker.generate_ai_response(
                user_prompt=prompt,
                full_prompt="catalog context",
                matched_catalog_items=[],
                conversation_id="test-cross-chat-design",
                session_history=[],
                active_design_state=None,
            )

        self.assertIn("draf desain sebelumnya", response.lower())
        hermes_mock.assert_not_called()

    def test_active_design_followup_detects_modification_not_catalog_listing(self):
        state = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {"length": 240, "width": 180, "unit": "cm"},
        }

        self.assertTrue(
            ai_worker.is_design_state_followup(
                "Ubah warna panel ACP menjadi hitam. Pertahankan seluruh dimensi.",
                state,
            )
        )
        self.assertFalse(
            ai_worker.is_design_state_followup(
                "Ubah warna panel ACP menjadi hitam.",
                None,
            )
        )
        self.assertFalse(
            ai_worker.is_design_state_followup(
                "Tampilkan daftar produk kitchen set yang tersedia.",
                state,
            )
        )

    def test_new_custom_design_creation_bypasses_catalog_shortcuts(self):
        from unittest.mock import patch

        prompt = (
            "Saya ingin membuat draf kitchen set custom berbentuk L. "
            "Panjang sisi A 240 cm, sisi B 180 cm, kedalaman 60 cm, "
            "tinggi 85 cm. Material rangka aluminium dan panel ACP putih. "
            "Pertahankan seluruh ukuran dan material yang saya tentukan. "
            "Simpan spesifikasi ini sebagai state desain agar dapat saya revisi "
            "pada percakapan berikutnya."
        )

        self.assertFalse(
            ai_worker.is_design_state_modification_without_state(prompt)
        )
        self.assertTrue(
            ai_worker.is_new_custom_design_request(prompt)
        )

        with patch.object(
            ai_worker, "build_laya_advisory_context", return_value=""
        ), patch.object(
            ai_worker, "call_hermes_cli", return_value="HERMES_DESIGN_RESPONSE"
        ) as hermes_mock:
            response = ai_worker.generate_ai_response(
                user_prompt=prompt,
                full_prompt="catalog context",
                matched_catalog_items=[],
                conversation_id="test-new-custom-design",
                session_history=[],
                active_design_state=None,
            )

        self.assertEqual(response, "HERMES_DESIGN_RESPONSE")
        hermes_mock.assert_called_once()

    def test_active_design_followup_bypasses_catalog_shortcuts(self):
        state = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {"length": 240, "width": 180, "depth": 60, "height": 85, "unit": "cm"},
            "material": {"frame": "aluminium", "panel": "ACP putih"},
            "requirements": ["area kompor", "area sink"],
        }
        prompt = (
            "Ubah warna panel ACP menjadi hitam. "
            "Pertahankan bentuk L dan seluruh dimensi sebelumnya. "
            "Jangan mengubah material rangka aluminium. "
            "Pertahankan area kompor dan sink."
        )
        base_prompt = (
            "[CURRENT DESIGN STATE IN SESSION]\\n"
            + json.dumps(state, ensure_ascii=False)
            + "\\nPertanyaan/Instruksi Customer:\\n"
            + prompt
        )

        with patch.object(
            ai_worker, "request_laya_classification", return_value=None
        ), patch.object(
            ai_worker, "catalog_fact_response",
            side_effect=AssertionError("catalog fact shortcut must be bypassed"),
        ), patch.object(
            ai_worker, "catalog_listing_response",
            side_effect=AssertionError("catalog listing shortcut must be bypassed"),
        ), patch.object(
            ai_worker, "call_hermes_cli", return_value="DESIGN_UPDATED"
        ) as hermes:
            response = ai_worker.generate_ai_response(
                prompt,
                base_prompt,
                [({"name": "Produk ACP katalog", "stock": 5}, 10)],
                "design-followup-test",
                [],
                active_design_state=state,
            )

        self.assertEqual(response, "DESIGN_UPDATED")
        hermes.assert_called_once()
        sent_prompt = hermes.call_args.args[0]
        self.assertIn("[CURRENT DESIGN STATE IN SESSION]", sent_prompt)
        self.assertIn('"category": "kitchen_set"', sent_prompt)

    def test_catalog_listing_requires_catalog_object_after_universal_quantifier(self):
        self.assertFalse(
            ai_worker.is_catalog_listing_intent(
                "Ubah warna panel ACP menjadi hitam. Pertahankan seluruh dimensi."
            )
        )
        self.assertFalse(
            ai_worker.is_catalog_listing_intent(
                "Pertahankan semua ukuran kitchen set sebelumnya."
            )
        )
        self.assertTrue(
            ai_worker.is_catalog_listing_intent(
                "Tampilkan daftar produk kitchen set yang tersedia."
            )
        )
        self.assertTrue(
            ai_worker.is_catalog_listing_intent(
                "Tampilkan seluruh produk kitchen set."
            )
        )



class AssistantDesignIntegrityRegressionTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {
                "length": 240, "width": 180, "depth": 60,
                "height": 85, "unit": "cm"
            },
            "material": {"frame": "aluminium", "panel": "ACP putih"},
            "color": "putih",
            "requirements": ["area kompor", "area sink"],
            "visualization": {
                "status": "ready",
                "imageUrl": "https://example.com/design-v1.png",
                "designVersion": 1,
                "visualizationHistory": [],
            },
        }

    def test_custom_design_price_bypasses_catalog(self):
        prompt = (
            "Berapa harga kitchen set salumunium berbentuk L "
            "dengan ukuran tersebut?"
        )
        products = [
            ({"id": "p1", "name": "Kitchen Set 5 pintu", "price": 0, "stock": 0}, 10),
            ({"id": "p2", "name": "Kitchen Set 6 pintu", "price": 0, "stock": 0}, 9),
        ]

        with patch.object(
            ai_worker, "catalog_fact_response",
            side_effect=AssertionError("custom quote must bypass catalog"),
        ), patch.object(
            ai_worker, "call_hermes_cli",
            side_effect=AssertionError("custom quote must not call Hermes"),
        ):
            response = ai_worker.generate_ai_response(
                prompt, "catalog context", products,
                "test-custom-price", [], self.state
            )

        self.assertIn("harga final perlu dihitung", response.lower())
        self.assertIn("admin agm", response.lower())
        self.assertNotIn("Rp 0", response)
        self.assertNotIn("json_product_catalog", response)
        self.assertNotIn("json_product_recommendations", response)

    def test_named_catalog_variant_keeps_catalog_price_route(self):
        prompt = "Berapa harga Kitchen Set 5 pintu yang tercatat di katalog?"
        self.assertFalse(
            ai_worker.is_active_design_price_query(prompt, self.state)
        )

    def test_zero_catalog_price_is_not_rendered_as_rp_zero(self):
        item = {
            "id": "zero-price-test",
            "name": "Kitchen Set 5 pintu",
            "price": 0,
            "discount": 0,
            "stock": 0,
            "unit": "Pcs",
            "image_url": "https://example.com/kitchen.jpg",
        }
        response = ai_worker.catalog_fact_response(
            "Berapa harga Kitchen Set 5 pintu yang tercatat di katalog?",
            [item],
        )

        self.assertNotIn("Rp 0", response)
        self.assertIn("harga belum tercatat", response.lower())
        self.assertIn("stok tercatat 0", response)

        block = re.search(
            r"```json_product_catalog\s*(.*?)```", response, re.DOTALL
        )
        self.assertIsNotNone(block)
        records = json.loads(block.group(1))
        self.assertEqual(len(records), 1)
        self.assertIsNone(records[0]["price"])
        self.assertIsNone(records[0]["final_price"])

    def test_color_revision_preserves_unrequested_fields(self):
        prompt = (
            "Ubah warna panel ACP menjadi hitam. "
            "Pertahankan seluruh ukuran, material rangka aluminium, "
            "bentuk L, serta fitur kompor dan sink."
        )
        candidate = {
            "category": "other",
            "shape": "U",
            "dimensions": {
                "length": 240, "width": 180, "depth": 60,
                "height": 80, "unit": "cm"
            },
            "material": {"frame": "stainless", "panel": "ACP hitam"},
            "color": "hitam",
            "requirements": ["area kompor"],
        }

        merged = ai_worker.merge_design_state_with_user_intent(
            self.state, candidate, prompt
        )

        self.assertEqual(merged["category"], "kitchen_set")
        self.assertEqual(merged["shape"], "L")
        self.assertEqual(merged["dimensions"]["length"], 240)
        self.assertEqual(merged["dimensions"]["width"], 180)
        self.assertEqual(merged["dimensions"]["depth"], 60)
        self.assertEqual(merged["dimensions"]["height"], 85)
        self.assertEqual(merged["material"]["frame"], "aluminium")
        self.assertEqual(merged["material"]["panel"], "ACP hitam")
        self.assertEqual(merged["color"], "hitam")
        self.assertEqual(
            merged["requirements"], ["area kompor", "area sink"]
        )

    def test_explicit_height_change_uses_customer_number(self):
        prompt = (
            "Ubah tinggi meja menjadi 90 cm. "
            "Pertahankan sisi A, sisi B, dan kedalaman."
        )
        candidate = {
            "dimensions": {
                "length": 999, "width": 999, "depth": 999,
                "height": 80, "unit": "cm"
            }
        }
        merged = ai_worker.merge_design_state_with_user_intent(
            self.state, candidate, prompt
        )

        self.assertEqual(merged["dimensions"]["height"], 90)
        self.assertEqual(merged["dimensions"]["length"], 240)
        self.assertEqual(merged["dimensions"]["width"], 180)
        self.assertEqual(merged["dimensions"]["depth"], 60)

    def test_design_summary_comes_from_snapshot_without_mutation(self):
        prompt = (
            "Saya ingin mengubah desain sebelumnya, biarkan kamu "
            "menyebut kembali ukuran dan material desain saya?"
        )
        self.assertTrue(ai_worker.is_design_state_summary_query(prompt))

        before = json.dumps(self.state, sort_keys=True)
        with patch.object(
            ai_worker, "call_hermes_cli",
            side_effect=AssertionError("summary must not call Hermes"),
        ), patch.object(
            ai_worker, "catalog_fact_response",
            side_effect=AssertionError("summary must not query catalog"),
        ), patch.object(
            ai_worker, "catalog_listing_response",
            side_effect=AssertionError("summary must not list catalog"),
        ):
            response = ai_worker.generate_ai_response(
                prompt, "state context", [], "test-summary", [], self.state
            )

        for expected in (
            "Bentuk: L", "Sisi A: 240 cm", "Sisi B: 180 cm",
            "Kedalaman: 60 cm", "Tinggi Meja: 85 cm",
            "Rangka: aluminium", "Panel: ACP putih",
            "area kompor", "area sink",
        ):
            self.assertIn(expected, response)

        self.assertEqual(json.dumps(self.state, sort_keys=True), before)
        self.assertNotIn("json_design_state", response)

    def test_summary_without_state_does_not_invent_dimensions(self):
        prompt = "Sebutkan kembali ukuran dan material desain saya."
        with patch.object(
            ai_worker, "call_hermes_cli",
            side_effect=AssertionError("missing state must not call Hermes"),
        ):
            response = ai_worker.generate_ai_response(
                prompt, "no state", [], "test-summary-missing", [], None
            )

        self.assertIn("belum menemukan draf desain aktif", response.lower())
        self.assertNotIn("240 cm", response)
        self.assertNotIn("85 cm", response)

    def test_state_version_comparison_ignores_visualization_only(self):
        same = dict(self.state)
        same["visualization"] = {"status": "stale"}
        self.assertFalse(
            ai_worker.design_state_core_changed(self.state, same)
        )

        changed = dict(self.state)
        changed["color"] = "hitam"
        self.assertTrue(
            ai_worker.design_state_core_changed(self.state, changed)
        )



class AssistantDesignIntegrityEdgeCaseTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 85, "unit": "cm"
            },
            "material": {
                "frame": "aluminium lama",
                "panel": "ACP putih"
            },
            "requirements": ["area kompor", "area sink"],
        }

    def test_changing_frame_does_not_change_panel(self):
        candidate = {
            "material": {
                "frame": "aluminium hitam",
                "panel": "ACP hitam"
            }
        }
        merged = ai_worker.merge_design_state_with_user_intent(
            self.state,
            candidate,
            "Ubah material rangka menjadi aluminium hitam."
        )
        self.assertEqual(merged["material"]["frame"], "aluminium hitam")
        self.assertEqual(merged["material"]["panel"], "ACP putih")

    def test_negated_panel_color_survives_positive_frame_color_change(self):
        candidate = {
            "material": {
                "frame": "aluminium hitam",
                "panel": "ACP hitam"
            }
        }
        merged = ai_worker.merge_design_state_with_user_intent(
            self.state,
            candidate,
            "Jangan ubah warna panel ACP, tetapi ubah warna rangka menjadi hitam."
        )
        self.assertEqual(merged["material"]["frame"], "aluminium hitam")
        self.assertEqual(merged["material"]["panel"], "ACP putih")

    def test_generic_kitchen_price_is_not_assumed_custom_quote(self):
        self.assertFalse(
            ai_worker.is_active_design_price_query(
                "Berapa harga kitchen set?", self.state
            )
        )

    def test_explicit_active_design_price_still_routes_to_admin(self):
        self.assertTrue(
            ai_worker.is_active_design_price_query(
                "Berapa harga kitchen set salumunium berbentuk L "
                "dengan ukuran tersebut?",
                self.state,
            )
        )

    def test_valid_base_price_with_full_discount_is_not_unpriced(self):
        response = ai_worker.catalog_fact_response(
            "Berapa harga lemari?",
            [{
                "id": "full-discount-test",
                "name": "Lemari Test",
                "price": 1000000,
                "discount": 1000000,
                "stock": 1,
                "unit": "Pcs",
            }],
        )
        first_line = response.splitlines()[0]
        self.assertIn("harga dasar katalog Rp 1.000.000", first_line)
        self.assertIn("diskon tercatat Rp 1.000.000", first_line)
        self.assertNotIn("harga belum tercatat", first_line.lower())
        self.assertNotIn("Rp 0", first_line)



    def test_legacy_scalar_material_migrates_when_frame_changes(self):
        previous = {
            "version": 2,
            "category": "kitchen_set",
            "shape": "L",
            "material": "Aluminium",
            "color": "Hitam",
            "dimensions": {
                "length": 240,
                "width": 180,
                "depth": 60,
                "height": 85,
                "unit": "cm",
            },
            "requirements": ["area kompor", "area sink"],
        }
        candidate = {
            "material": {
                "frame": "aluminium hitam",
                "panel": "ACP hitam",
            },
            "color": "Hitam",
        }
        prompt = (
            "Jangan ubah warna panel ACP, tetapi ubah warna rangka "
            "menjadi aluminium hitam."
        )

        merged = ai_worker.merge_design_state_with_user_intent(
            previous, candidate, prompt
        )

        self.assertEqual(merged["material"]["primary"], "Aluminium")
        self.assertEqual(merged["material"]["frame"], "aluminium hitam")
        self.assertNotIn("panel", merged["material"])
        self.assertEqual(merged["dimensions"], previous["dimensions"])
        self.assertEqual(merged["requirements"], previous["requirements"])

        changed = ai_worker.design_state_core_changed(previous, merged)
        merged["version"] = previous["version"] + 1 if changed else previous["version"]
        self.assertTrue(changed)
        self.assertEqual(merged["version"], 3)

    def test_legacy_scalar_material_can_receive_explicit_panel_change(self):
        previous = {
            "version": 2,
            "category": "kitchen_set",
            "material": "Aluminium",
        }
        candidate = {
            "material": {
                "frame": "aluminium hitam",
                "panel": "ACP hitam",
            }
        }

        merged = ai_worker.merge_design_state_with_user_intent(
            previous,
            candidate,
            "Ubah warna panel ACP menjadi hitam, pertahankan rangka yang sudah ada.",
        )

        self.assertEqual(merged["material"]["primary"], "Aluminium")
        self.assertEqual(merged["material"]["panel"], "ACP hitam")
        self.assertNotIn("frame", merged["material"])


    def test_legacy_scalar_material_can_receive_explicit_top_change(self):
        previous = {
            "version": 2,
            "category": "kitchen_set",
            "material": "Aluminium",
        }
        candidate = {
            "material": {
                "top": "Keramik putih",
            }
        }

        merged = ai_worker.merge_design_state_with_user_intent(
            previous,
            candidate,
            "Ubah material permukaan menjadi keramik putih.",
        )

        self.assertEqual(merged["material"]["primary"], "Aluminium")
        self.assertEqual(merged["material"]["top"], "Keramik putih")
        self.assertTrue(
            ai_worker.design_state_core_changed(previous, merged)
        )


    def test_legacy_scalar_material_can_receive_explicit_glass_change(self):
        previous = {
            "version": 2,
            "category": "kitchen_set",
            "material": "Aluminium",
        }
        candidate = {
            "material": {
                "glass": "kaca riben",
            }
        }

        merged = ai_worker.merge_design_state_with_user_intent(
            previous,
            candidate,
            "Ubah kaca menjadi kaca riben.",
        )

        self.assertEqual(merged["material"]["primary"], "Aluminium")
        self.assertEqual(merged["material"]["glass"], "kaca riben")
        self.assertTrue(
            ai_worker.design_state_core_changed(previous, merged)
        )


class AssistantDesignNegationRegressionTests(unittest.TestCase):
    def test_do_not_change_preserves_frame_and_height(self):
        previous = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 85, "unit": "cm"
            },
            "material": {
                "frame": "aluminium",
                "panel": "ACP putih"
            },
            "requirements": ["area kompor", "area sink"]
        }
        candidate = {
            "material": {
                "frame": "stainless",
                "panel": "ACP hitam"
            },
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 80, "unit": "cm"
            },
            "color": "hitam"
        }
        prompt = (
            "Ubah warna panel ACP menjadi hitam. "
            "Jangan ubah material rangka aluminium atau tinggi meja."
        )

        merged = ai_worker.merge_design_state_with_user_intent(
            previous, candidate, prompt
        )

        self.assertEqual(merged["material"]["panel"], "ACP hitam")
        self.assertEqual(merged["material"]["frame"], "aluminium")
        self.assertEqual(merged["dimensions"]["height"], 85)
        self.assertEqual(merged["dimensions"]["length"], 240)
        self.assertEqual(
            merged["requirements"], ["area kompor", "area sink"]
        )

    def test_negated_dimension_is_not_authorized(self):
        prompt = "Jangan ubah tinggi meja menjadi 80 cm."
        self.assertIsNone(
            ai_worker._design_field_action(
                prompt, ai_worker._dimension_patterns("height")
            )
        )



class AssistantDesignConjunctionGuardTests(unittest.TestCase):
    def setUp(self):
        self.previous = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 85, "unit": "cm"
            },
            "material": {
                "frame": "aluminium",
                "panel": "ACP putih"
            },
            "requirements": ["area kompor", "area sink"]
        }
        self.candidate = {
            "material": {
                "frame": "stainless",
                "panel": "ACP hitam"
            },
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 80, "unit": "cm"
            },
            "color": "hitam"
        }

    def test_conjoined_jangan_clause_preserves_protected_fields(self):
        prompt = (
            "Ubah warna panel ACP menjadi hitam "
            "dan jangan ubah material rangka atau tinggi meja."
        )
        merged = ai_worker.merge_design_state_with_user_intent(
            self.previous, self.candidate, prompt
        )
        self.assertEqual(merged["color"], "hitam")
        self.assertEqual(merged["material"]["panel"], "ACP hitam")
        self.assertEqual(merged["material"]["frame"], "aluminium")
        self.assertEqual(merged["dimensions"]["height"], 85)

    def test_conjoined_pertahankan_clause_preserves_protected_fields(self):
        prompt = (
            "Ubah warna panel ACP menjadi hitam "
            "dan pertahankan material rangka serta tinggi meja."
        )
        merged = ai_worker.merge_design_state_with_user_intent(
            self.previous, self.candidate, prompt
        )
        self.assertEqual(merged["color"], "hitam")
        self.assertEqual(merged["material"]["frame"], "aluminium")
        self.assertEqual(merged["dimensions"]["height"], 85)



class AssistantDesignCompoundClauseGuardTests(unittest.TestCase):
    def setUp(self):
        self.previous = {
            "version": 1,
            "category": "kitchen_set",
            "shape": "L",
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 85, "unit": "cm"
            },
            "material": {
                "frame": "aluminium",
                "panel": "ACP putih"
            },
            "requirements": ["area kompor", "area sink"]
        }
        self.candidate = {
            "material": {
                "frame": "stainless",
                "panel": "ACP hitam"
            },
            "dimensions": {
                "length": 240, "width": 180,
                "depth": 60, "height": 80, "unit": "cm"
            },
            "color": "hitam"
        }

    def test_negated_height_survives_following_positive_color_change(self):
        prompt = (
            "Jangan ubah tinggi meja menjadi 80 cm "
            "tetapi ubah warna panel ACP menjadi hitam."
        )
        merged = ai_worker.merge_design_state_with_user_intent(
            self.previous, self.candidate, prompt
        )
        self.assertEqual(merged["dimensions"]["height"], 85)
        self.assertEqual(merged["color"], "hitam")
        self.assertEqual(merged["material"]["frame"], "aluminium")
        self.assertEqual(merged["material"]["panel"], "ACP hitam")

    def test_negated_frame_survives_following_positive_panel_change(self):
        prompt = (
            "Jangan ubah material rangka "
            "tapi ganti warna panel ACP menjadi hitam."
        )
        merged = ai_worker.merge_design_state_with_user_intent(
            self.previous, self.candidate, prompt
        )
        self.assertEqual(merged["material"]["frame"], "aluminium")
        self.assertEqual(merged["material"]["panel"], "ACP hitam")
