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
