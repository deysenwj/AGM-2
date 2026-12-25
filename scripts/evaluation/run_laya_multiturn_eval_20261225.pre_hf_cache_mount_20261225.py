#!/usr/bin/env python3

import argparse
import csv
import hashlib
import json
import math
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "scripts/evaluation/data/laya_intent_eval_v2s.csv"
FIXTURES = ROOT / "scripts/evaluation/data/laya_intent_eval_v2s_multiturn_fixtures_draft.json"
REVIEW = ROOT / "scripts/evaluation/reviews/laya_v2s_multiturn_review_20261225.csv"
REPORT_ROOT = ROOT / "scripts/evaluation/reports/laya_multiturn"

MODEL_ID = "convaiinnovations/laya-multilingual"
MODEL_PATH = "/root/.cache/huggingface/hub/models--convaiinnovations--laya-multilingual/snapshots/d271d5625fc09acfb6e28398584275fdbec9134f"
EXPECTED_COUNT = 18
NO_ANSWER = "<NO_ANSWER>"

DOMAIN_LABELS = ["agm_related", "out_of_scope", "unclear_domain"]

INTENT_LABELS = [
    "product_search",
    "product_detail",
    "price_stock",
    "recommendation",
    "custom_order",
    "store_info",
    "delivery",
    "none",
]

FIELD_MAP = {
    "domain": "domain",
    "business_intent": "business_intent",
    "is_greeting": "is_greeting",
    "requests_human": "requests_human",
    "needs_clarification": "needs_clarification",
}

QUESTIONS = {
    "domain": {
        "type": "choice",
        "instructions": (
            "Klasifikasikan domain berdasarkan keseluruhan percakapan. "
            "Pesan target adalah pesan user terakhir. Gunakan riwayat sebelumnya "
            "untuk memahami rujukan seperti ini, itu, tersebut, dan pertanyaan "
            "singkat. Jangan menilai pesan terakhir secara terisolasi."
        ),
        "criteria": {
            "agm_related": (
                "Percakapan membahas katalog, produk, bahan, ukuran, harga, "
                "stok, rekomendasi, pesanan custom, toko, atau pengiriman "
                "Toko AGM 2. Riwayat dapat menjelaskan pesan target yang singkat."
            ),
            "out_of_scope": (
                "Percakapan secara jelas membahas topik atau meminta layanan "
                "yang tidak berhubungan dengan produk maupun layanan Toko AGM 2."
            ),
            "unclear_domain": (
                "Bahkan setelah membaca seluruh riwayat, domain percakapan "
                "belum dapat diidentifikasi secara meyakinkan."
            ),
        },
    },
    "business_intent": {
        "type": "choice",
        "instructions": (
            "Tentukan tujuan bisnis utama dari pesan user terakhir dengan "
            "membaca seluruh riwayat percakapan. Gunakan konteks untuk "
            "menyelesaikan referen. Pilih satu intent yang paling tepat."
        ),
        "criteria": {
            "product_search": (
                "Pelanggan ingin mencari, melihat, menampilkan, atau mengetahui "
                "pilihan produk atau kategori dalam katalog."
            ),
            "product_detail": (
                "Pelanggan menanyakan atribut atau karakteristik produk seperti "
                "bahan, ukuran, model, fungsi, konstruksi, kegunaan, atau kecocokan."
            ),
            "price_stock": (
                "Pelanggan menanyakan harga, kisaran harga, diskon, stok, "
                "ketersediaan, atau status ready suatu produk."
            ),
            "recommendation": (
                "Pelanggan meminta saran atau pilihan produk berdasarkan "
                "kebutuhan, ruang, penggunaan, atau preferensi."
            ),
            "custom_order": (
                "Pelanggan meminta produk dibuat atau diubah secara khusus, "
                "misalnya ukuran, bentuk, desain, pintu, sekat, atau laci."
            ),
            "store_info": (
                "Pelanggan menanyakan nama toko, alamat, lokasi, jam operasional, "
                "informasi, atau kontak toko."
            ),
            "delivery": (
                "Pelanggan menanyakan pengiriman, area layanan, ongkos, armada, "
                "atau jadwal pengantaran."
            ),
            "none": (
                "Tidak terdapat tujuan bisnis AGM yang cukup jelas setelah "
                "memperhitungkan seluruh konteks percakapan."
            ),
        },
    },
    "is_greeting": {
        "type": "noul",
        "instructions": (
            "Apakah pesan user terakhir mengandung sapaan atau salam pembuka? "
            "Nilai pesan target saja, bukan sapaan dari pesan lama."
        ),
        "criteria": {
            "false": "Pesan user terakhir tidak mengandung sapaan.",
            "true": "Pesan user terakhir mengandung sapaan atau salam pembuka.",
        },
    },
    "requests_human": {
        "type": "noul",
        "instructions": (
            "Apakah pesan user terakhir secara eksplisit meminta berbicara, "
            "disambungkan, atau dialihkan kepada admin, customer service, "
            "staf, atau teknisi? Nilai pesan target saja."
        ),
        "criteria": {
            "false": "Tidak ada permintaan eksplisit untuk berbicara dengan manusia.",
            "true": "Ada permintaan eksplisit untuk berbicara dengan admin, staf, CS, atau teknisi.",
        },
    },
    "needs_clarification": {
        "type": "noul",
        "instructions": (
            "Baca seluruh percakapan. Apakah masih ada informasi dari pelanggan "
            "yang wajib ditanyakan sebelum permintaan dapat dilanjutkan secara "
            "aman? Jangan tandai true hanya karena data internal katalog tidak "
            "tersedia dan perlu dikonfirmasi staf atau teknisi. Bedakan "
            "ketidakjelasan permintaan pelanggan dari kekurangan informasi "
            "internal toko."
        ),
        "criteria": {
            "false": (
                "Konteks sudah cukup untuk memahami maksud pelanggan. "
                "Informasi teknis atau katalog yang belum tersedia dapat "
                "diteruskan untuk verifikasi staf tanpa meminta klarifikasi "
                "tambahan kepada pelanggan."
            ),
            "true": (
                "Masih ada informasi penting dari pelanggan yang belum diberikan "
                "sehingga harus ditanyakan sebelum permintaan dapat dilanjutkan."
            ),
        },
    },
}


def parse_bool(value, field):
    normalized = str(value).strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ValueError(f"Nilai boolean tidak valid pada {field}: {value!r}")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames or [], list(reader)


def safe_json(value):
    def convert(item):
        if hasattr(item, "item"):
            return item.item()
        return str(item)

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        default=convert,
    )


def number_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def probability_margin(probabilities):
    if not isinstance(probabilities, dict):
        return None

    values = [
        number_or_none(value)
        for value in probabilities.values()
    ]
    values = sorted(
        [value for value in values if value is not None],
        reverse=True,
    )

    if len(values) < 2:
        return None

    return values[0] - values[1]


def metric_block(expected, predicted, labels):
    if len(expected) != len(predicted):
        raise ValueError("Jumlah expected dan predicted berbeda")

    columns = list(labels)

    if any(value not in labels for value in predicted):
        columns.append(NO_ANSWER)

    matrix = {
        str(label): {str(column): 0 for column in columns}
        for label in labels
    }

    per_label = {}
    f1_values = []

    for label in labels:
        tp = sum(
            actual == label and guess == label
            for actual, guess in zip(expected, predicted)
        )
        fp = sum(
            actual != label and guess == label
            for actual, guess in zip(expected, predicted)
        )
        fn = sum(
            actual == label and guess != label
            for actual, guess in zip(expected, predicted)
        )

        support = sum(actual == label for actual in expected)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )

        f1_values.append(f1)
        per_label[str(label)] = {
            "support": support,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }

    for actual, guess in zip(expected, predicted):
        column = guess if guess in labels else NO_ANSWER
        matrix[str(actual)][str(column)] += 1

    correct = sum(a == b for a, b in zip(expected, predicted))

    return {
        "total": len(expected),
        "correct": correct,
        "accuracy": correct / len(expected) if expected else 0.0,
        "macro_f1": statistics.mean(f1_values) if f1_values else 0.0,
        "per_label": per_label,
        "confusion_matrix": matrix,
        "confusion_columns": [str(value) for value in columns],
    }


def calibration_block(records, field):
    pairs = []

    for record in records:
        confidence = record.get(f"{field}_answer_confidence")
        correct = record.get(f"{field}_correct")

        if confidence is not None and correct is not None:
            pairs.append((float(confidence), bool(correct)))

    if not pairs:
        return {"count": 0, "ece_10_bins": None, "bins": []}

    bins = []
    ece = 0.0

    for index in range(10):
        low = index / 10
        high = (index + 1) / 10

        members = [
            (confidence, correct)
            for confidence, correct in pairs
            if low <= confidence < high
            or (index == 9 and confidence == 1.0)
        ]

        if not members:
            continue

        avg_confidence = statistics.mean(x[0] for x in members)
        accuracy = statistics.mean(float(x[1]) for x in members)

        ece += (
            len(members) / len(pairs)
            * abs(avg_confidence - accuracy)
        )

        bins.append({
            "lower_bound": low,
            "upper_bound": high,
            "count": len(members),
            "mean_answer_confidence": avg_confidence,
            "observed_accuracy": accuracy,
        })

    return {
        "count": len(pairs),
        "ece_10_bins": ece,
        "bins": bins,
        "warning": (
            "Diagnostik eksploratif pada 18 fixture; bukan bukti "
            "kalibrasi atau probabilitas kebenaran yang tervalidasi."
        ),
    }


def validate_inputs():
    for path in (DATASET, FIXTURES, REVIEW):
        if not path.is_file():
            raise SystemExit(f"BLOCKED: file tidak ditemukan: {path}")

    dataset_hash = sha256(DATASET)

    with DATASET.open("r", encoding="utf-8-sig", newline="") as handle:
        source_rows = list(csv.DictReader(handle))

    source_by_id = {
        row["question_id"]: row
        for row in source_rows
    }

    document = json.loads(FIXTURES.read_text(encoding="utf-8"))
    fixtures = document.get("fixtures")

    if document.get("status") != "DRAFT_FOR_MULTITURN_REVIEW":
        raise SystemExit("BLOCKED: status root fixture tidak sesuai")

    if document.get("fixture_count") != EXPECTED_COUNT:
        raise SystemExit("BLOCKED: metadata fixture_count tidak sesuai")

    if document.get("source_dataset_sha256") != dataset_hash:
        raise SystemExit("BLOCKED: hash dataset pada fixture tidak cocok")

    if not isinstance(fixtures, list) or len(fixtures) != EXPECTED_COUNT:
        raise SystemExit("BLOCKED: jumlah fixture bukan 18")

    review_fields, review_rows = read_csv(REVIEW)
    required_review_fields = {
        "fixture_id",
        "source_question_id",
        "review_domain",
        "review_business_intent",
        "review_is_greeting",
        "review_requests_human",
        "review_needs_clarification",
        "review_requires_context",
        "review_decision",
        "reviewer",
        "review_status",
        "source_dataset_sha256",
    }

    missing = sorted(required_review_fields - set(review_fields))
    if missing:
        raise SystemExit(f"BLOCKED: kolom review hilang: {missing}")

    review_by_source = {
        row["source_question_id"]: row
        for row in review_rows
    }

    if len(review_by_source) != len(review_rows):
        raise SystemExit("BLOCKED: source_question_id review duplikat")

    fixture_ids = [item.get("fixture_id") for item in fixtures]
    source_ids = [item.get("source_question_id") for item in fixtures]

    if len(set(fixture_ids)) != EXPECTED_COUNT:
        raise SystemExit("BLOCKED: fixture_id duplikat")

    if len(set(source_ids)) != EXPECTED_COUNT:
        raise SystemExit("BLOCKED: source_question_id duplikat")

    if set(source_ids) != set(review_by_source):
        raise SystemExit("BLOCKED: cakupan ID fixture dan review berbeda")

    cases = []

    for fixture in fixtures:
        fid = fixture["fixture_id"]
        sid = fixture["source_question_id"]

        if sid not in source_by_id:
            raise SystemExit(f"BLOCKED: source ID tidak ditemukan: {sid}")

        source = source_by_id[sid]
        review = review_by_source[sid]

        if parse_bool(source["v2_requires_context"], "requires_context") is not True:
            raise SystemExit(f"BLOCKED: source tidak membutuhkan konteks: {sid}")

        if review.get("fixture_id") != fid:
            raise SystemExit(f"BLOCKED: fixture ID review berbeda: {fid}")

        if review.get("review_decision") != "REVIEW_PASS":
            raise SystemExit(f"BLOCKED: keputusan review tidak valid: {fid}")

        if review.get("reviewer") != "USER_AUTHORIZED_ASSISTANT_REVIEW":
            raise SystemExit(f"BLOCKED: reviewer tidak sesuai: {fid}")

        if review.get("review_status") != "ASSISTANT_REVIEWED_NOT_HUMAN_APPROVED":
            raise SystemExit(f"BLOCKED: status review tidak sesuai: {fid}")

        if review.get("source_dataset_sha256") != dataset_hash:
            raise SystemExit(f"BLOCKED: hash review tidak sesuai: {fid}")

        if fixture.get("review_status") != "DRAFT_NOT_HUMAN_APPROVED":
            raise SystemExit(f"BLOCKED: status fixture bukan draft: {fid}")

        messages = fixture.get("messages")

        if not isinstance(messages, list) or len(messages) != 3:
            raise SystemExit(f"BLOCKED: jumlah pesan tidak valid: {fid}")

        roles = [message.get("role") for message in messages]

        if roles != ["user", "assistant", "user"]:
            raise SystemExit(f"BLOCKED: urutan role salah: {fid}")

        context_session = fixture.get("context_session")

        if context_session not in {"same_session", "previous_day_context"}:
            raise SystemExit(f"BLOCKED: context_session tidak dikenal: {fid}")

        if any(message.get("session") != context_session for message in messages[:2]):
            raise SystemExit(f"BLOCKED: sesi riwayat tidak konsisten: {fid}")

        if messages[2].get("session") != "current":
            raise SystemExit(f"BLOCKED: sesi target tidak valid: {fid}")

        for message in messages:
            if not isinstance(message.get("content"), str):
                raise SystemExit(f"BLOCKED: content bukan string: {fid}")
            if not message["content"].strip():
                raise SystemExit(f"BLOCKED: content kosong: {fid}")

        target_index = fixture.get("target_message_index")

        if type(target_index) is not int or target_index != 2:
            raise SystemExit(f"BLOCKED: target index bukan pesan terakhir: {fid}")

        if messages[target_index]["content"] != source["question"]:
            raise SystemExit(f"BLOCKED: target berbeda dari dataset: {fid}")

        if fixture.get("source_question_text") != source["question"]:
            raise SystemExit(f"BLOCKED: source_question_text berbeda: {fid}")

        if not fixture.get("response_guardrails"):
            raise SystemExit(f"BLOCKED: response_guardrails kosong: {fid}")

        if not isinstance(fixture.get("annotation_rationale"), str):
            raise SystemExit(f"BLOCKED: rationale tidak valid: {fid}")

        proposed = fixture.get("proposed_contextual_labels", {})

        expected = {
            "domain": review["review_domain"],
            "business_intent": review["review_business_intent"],
            "is_greeting": parse_bool(review["review_is_greeting"], "review_is_greeting"),
            "requests_human": parse_bool(review["review_requests_human"], "review_requests_human"),
            "needs_clarification": parse_bool(review["review_needs_clarification"], "review_needs_clarification"),
            "requires_context": parse_bool(review["review_requires_context"], "review_requires_context"),
        }

        for field, value in expected.items():
            if proposed.get(field) != value:
                raise SystemExit(f"BLOCKED: label review dan fixture berbeda: {fid} / {field}")

        if expected["domain"] not in DOMAIN_LABELS:
            raise SystemExit(f"BLOCKED: domain tidak dikenal: {fid}")

        if expected["business_intent"] not in INTENT_LABELS:
            raise SystemExit(f"BLOCKED: intent tidak dikenal: {fid}")

        if expected["requires_context"] is not True:
            raise SystemExit(f"BLOCKED: requires_context bukan true: {fid}")

        state = [
            {
                "role": message["role"],
                "content": message["content"],
            }
            for message in messages
        ]

        cases.append({
            "fixture_id": fid,
            "source_question_id": sid,
            "context_session": context_session,
            "state": state,
            "expected": expected,
            "source_question": source["question"],
        })

    if len(cases) != EXPECTED_COUNT:
        raise SystemExit("BLOCKED: jumlah case tervalidasi bukan 18")

    return cases, dataset_hash, sha256(FIXTURES), sha256(REVIEW)


def print_dry_run(cases, hashes):
    print("\n===== LAYA MULTI-TURN DRY-RUN =====")
    print("MODE: DRY_RUN_NO_INFERENCE")
    print("MODEL:", MODEL_ID)
    print("FIXTURES VALIDATED:", len(cases))
    print("SESSION DISTRIBUTION:", dict(Counter(x["context_session"] for x in cases)))
    print(
        "DOMAIN DISTRIBUTION:",
        dict(Counter(x["expected"]["domain"] for x in cases)),
    )
    print(
        "INTENT DISTRIBUTION:",
        dict(Counter(x["expected"]["business_intent"] for x in cases)),
    )
    print(
        "NEEDS CLARIFICATION:",
        dict(Counter(x["expected"]["needs_clarification"] for x in cases)),
    )
    print("MESSAGE FORMAT: chronological role/content list")
    print("SESSION METADATA SENT TO MODEL: false")
    print("SOURCE DATASET SHA-256:", hashes["dataset"])
    print("FIXTURE SHA-256:", hashes["fixture"])
    print("REVIEW SHA-256:", hashes["review"])
    print("PASS: 18 fixture valid.")
    print("PASS: label review cocok dengan fixture.")
    print("PASS: pesan target cocok dengan dataset sumber.")
    print("PASS: dry-run tidak memuat model dan tidak melakukan inference.")
    print("STATUS: READY_FOR_LOCAL_INFERENCE")


def run_inference(cases, hashes):
    import laya

    print("\nLoading model:", MODEL_ID, flush=True)
    load_started = time.perf_counter()
    agent = laya.load(MODEL_PATH, device="cpu")
    model_load_seconds = time.perf_counter() - load_started
    print(f"PASS: model loaded in {model_load_seconds:.3f}s", flush=True)

    records = []
    all_errors = []
    started = time.perf_counter()

    for index, case in enumerate(cases, start=1):
        inference_started = time.perf_counter()

        details = laya.decide(
            agent,
            case["state"],
            questions=QUESTIONS,
            return_details=True,
            lang="id",
        )

        latency = time.perf_counter() - inference_started
        answers = details.answers or {}
        probabilities = details.probabilities or {}
        answer_confidence = details.answer_confidence or {}
        decision_confidence = details.confidence or {}
        usage = details.usage or {}

        record = {
            "fixture_id": case["fixture_id"],
            "source_question_id": case["source_question_id"],
            "context_session": case["context_session"],
            "question": case["source_question"],
            "conversation_json": safe_json(case["state"]),
            "message_count": len(case["state"]),
            "latency_seconds": latency,
            "usage_truncated": bool(usage.get("truncated", False)),
            "state_tokens": usage.get("state_tokens"),
            "state_tokens_dropped": usage.get("state_tokens_dropped"),
            "input_tokens": usage.get("input_tokens"),
        }

        for field, answer_name in FIELD_MAP.items():
            expected = case["expected"][field]
            answer = answers.get(answer_name)

            if not isinstance(answer, dict):
                answer = {}

            if field in {"domain", "business_intent"}:
                predicted = answer.get("choice")
                allowed = DOMAIN_LABELS if field == "domain" else INTENT_LABELS

                if predicted not in allowed:
                    predicted = None
            else:
                try:
                    probability_true = float(answer.get("noul"))
                    predicted = probability_true >= 0.5
                except (TypeError, ValueError):
                    predicted = None

            field_probs = probabilities.get(answer_name, {})
            if not isinstance(field_probs, dict):
                field_probs = {}

            confidence = number_or_none(answer_confidence.get(answer_name))
            decision = number_or_none(decision_confidence.get(answer_name))
            margin = probability_margin(field_probs)
            correct = None if predicted is None else predicted == expected

            record[f"{field}_expected"] = expected
            record[f"{field}_predicted"] = predicted
            record[f"{field}_correct"] = correct
            record[f"{field}_answer_confidence"] = confidence
            record[f"{field}_decision_confidence"] = decision
            record[f"{field}_margin"] = margin
            record[f"{field}_probabilities"] = safe_json(field_probs)

            if correct is not True:
                all_errors.append({
                    "fixture_id": case["fixture_id"],
                    "source_question_id": case["source_question_id"],
                    "field": field,
                    "expected": expected,
                    "predicted": predicted if predicted is not None else NO_ANSWER,
                    "answer_confidence": confidence,
                    "margin": margin,
                    "latency_seconds": latency,
                })

        record["usage_json"] = safe_json(usage)
        records.append(record)

        print(
            f"PROGRESS: {index}/{len(cases)} "
            f"({index / len(cases) * 100:.1f}%) "
            f"| {case['fixture_id']} "
            f"| {latency:.3f}s "
            f"| truncated={record['usage_truncated']}",
            flush=True,
        )

    evaluation_seconds = time.perf_counter() - started
    latencies = [record["latency_seconds"] for record in records]
    truncated_cases = [
        record for record in records
        if record["usage_truncated"]
    ]

    field_metrics = {}

    for field in FIELD_MAP:
        expected = [record[f"{field}_expected"] for record in records]
        predicted = [record[f"{field}_predicted"] for record in records]

        labels = (
            DOMAIN_LABELS if field == "domain"
            else INTENT_LABELS if field == "business_intent"
            else [False, True]
        )

        metrics = metric_block(expected, predicted, labels)
        metrics["calibration_diagnostic"] = calibration_block(records, field)
        field_metrics[field] = metrics

    confidence_summary = {}

    for field in FIELD_MAP:
        values = [
            record[f"{field}_answer_confidence"]
            for record in records
            if record[f"{field}_answer_confidence"] is not None
        ]

        margins = [
            record[f"{field}_margin"]
            for record in records
            if record[f"{field}_margin"] is not None
        ]

        confidence_summary[field] = {
            "answer_confidence_count": len(values),
            "mean_answer_confidence": (
                statistics.mean(values) if values else None
            ),
            "mean_margin": (
                statistics.mean(margins) if margins else None
            ),
        }

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output_dir = REPORT_ROOT / f"run_{timestamp}"
    output_dir.mkdir(parents=True, exist_ok=False)

    prediction_columns = list(records[0].keys())

    with (output_dir / "predictions.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=prediction_columns)
        writer.writeheader()
        writer.writerows(records)

    error_columns = [
        "fixture_id",
        "source_question_id",
        "field",
        "expected",
        "predicted",
        "answer_confidence",
        "margin",
        "latency_seconds",
    ]

    with (output_dir / "errors.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=error_columns)
        writer.writeheader()
        writer.writerows(all_errors)

    for field, metrics in field_metrics.items():
        matrix = metrics["confusion_matrix"]
        columns = metrics["confusion_columns"]
        matrix_rows = []

        for expected_label, cells in matrix.items():
            row = {"expected": expected_label}
            row.update({column: cells.get(column, 0) for column in columns})
            matrix_rows.append(row)

        with (output_dir / f"confusion_{field}.csv").open(
            "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["expected", *columns],
            )
            writer.writeheader()
            writer.writerows(matrix_rows)

    summary = {
        "benchmark_status": (
            "EXPLORATORY_CONTEXTUAL_COMPLETED"
            if not truncated_cases
            else "EXPLORATORY_CONTEXTUAL_COMPLETED_WITH_TRUNCATION"
        ),
        "approval": {
            "human_label_approval_for_multiturn": False,
            "production_readiness_confirmed": False,
            "held_out_test_confirmed": False,
        },
        "model": MODEL_ID,
        "model_version": getattr(laya, "__version__", None),
        "device": "cpu",
        "language": "id",
        "inference_calls": len(records),
        "fixture_count": len(cases),
        "dataset_sha256": hashes["dataset"],
        "fixture_sha256": hashes["fixture"],
        "review_sha256": hashes["review"],
        "context_session_distribution": dict(
            Counter(case["context_session"] for case in cases)
        ),
        "model_state_format": "chronological_json_list_role_content",
        "model_state_excludes_session_metadata": True,
        "truncation": {
            "truncated_fixture_count": len(truncated_cases),
            "truncated_fixture_ids": [
                record["fixture_id"] for record in truncated_cases
            ],
            "total_state_tokens_dropped": sum(
                int(record["state_tokens_dropped"] or 0)
                for record in records
            ),
        },
        "model_load_seconds": model_load_seconds,
        "evaluation_loop_seconds": evaluation_seconds,
        "latency_seconds": {
            "mean": statistics.mean(latencies),
            "median": statistics.median(latencies),
            "min": min(latencies),
            "max": max(latencies),
            "p95": sorted(latencies)[
                max(0, math.ceil(0.95 * len(latencies)) - 1)
            ],
        },
        "confidence_and_margin": confidence_summary,
        "metrics": field_metrics,
        "error_count_by_field": {
            field: sum(
                record[f"{field}_correct"] is not True
                for record in records
            )
            for field in FIELD_MAP
        },
        "total_field_errors": len(all_errors),
        "interpretation_notes": [
            "Evaluasi menggunakan keseluruhan percakapan tiga pesan.",
            "Konteks session disimpan sebagai metadata dan tidak dikirim ke model.",
            "needs_clarification menilai kebutuhan informasi dari pelanggan setelah membaca riwayat.",
            "Kekurangan informasi katalog untuk staf tidak otomatis diberi label klarifikasi pelanggan.",
            "Semua hasil bersifat eksploratif pada 18 fixture.",
            "Label multi-turn belum berstatus human-approved.",
            "Answer confidence bukan probabilitas kebenaran yang tervalidasi.",
            "ECE 10-bin hanya diagnostik eksploratif.",
            "Hasil ini bukan held-out test atau keputusan kesiapan produksi.",
        ],
        "output_directory": str(output_dir.relative_to(ROOT)),
    }

    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print("\n===== HASIL EVALUASI MULTI-TURN =====")
    print("STATUS:", summary["benchmark_status"])
    print("INFERENCE CALLS:", len(records))

    for field in FIELD_MAP:
        metrics = field_metrics[field]
        print(
            field.upper() + ":",
            f"accuracy={metrics['accuracy']:.4f}",
            f"macro_f1={metrics['macro_f1']:.4f}",
            f"errors={summary['error_count_by_field'][field]}",
        )

    print("LATENCY MEAN:", f"{statistics.mean(latencies):.4f}s")
    print("LATENCY P95:", f"{summary['latency_seconds']['p95']:.4f}s")
    print("TRUNCATED FIXTURES:", len(truncated_cases))
    print("TOTAL FIELD ERRORS:", len(all_errors))
    print("REPORT:", output_dir.relative_to(ROOT))
    print("PASS: laporan multi-turn tersimpan terpisah.")
    print("STATUS: EXPLORATORY_ONLY")


def main():
    parser = argparse.ArgumentParser(
        description="Exploratory contextual Laya evaluation for AGM"
    )
    parser.add_argument(
        "--run-inference",
        action="store_true",
        help="Load the local Laya model and run 18 contextual fixtures",
    )
    args = parser.parse_args()

    cases, dataset_hash, fixture_hash, review_hash = validate_inputs()

    hashes = {
        "dataset": dataset_hash,
        "fixture": fixture_hash,
        "review": review_hash,
    }

    print_dry_run(cases, hashes)

    if args.run_inference:
        run_inference(cases, hashes)


if __name__ == "__main__":
    main()
