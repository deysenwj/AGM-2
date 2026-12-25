#!/usr/bin/env python3
"""Exploratory, three-layer evaluation for AGM's Laya intent classifier."""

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

import laya

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "scripts/evaluation/data/laya_intent_eval_v2s.csv"
REVIEW = ROOT / "scripts/evaluation/reviews/laya_v2s_single_turn_review_20261225.csv"
REPORT_ROOT = ROOT / "scripts/evaluation/reports"
MODEL_ID = "convaiinnovations/laya-multilingual"
MODEL_PATH = "/hf-cache/hub/models--convaiinnovations--laya-multilingual/snapshots/d271d5625fc09acfb6e28398584275fdbec9134f"
EXPECTED_TOTAL = 110
EXPECTED_ELIGIBLE = 92
NO_ANSWER = "<NO_ANSWER>"

DOMAIN_LABELS = ["agm_related", "out_of_scope", "unclear_domain"]
INTENT_LABELS = [
    "product_search", "product_detail", "price_stock", "recommendation",
    "custom_order", "store_info", "delivery", "none",
]

# Descriptive criteria are deliberate: bare enum labels previously produced
# weak separation between semantically adjacent business intents.
QUESTIONS = {
    "domain": {
        "type": "choice",
        "instructions": (
            "Klasifikasikan domain pesan berdasarkan isi pesan saja. "
            "Jangan menganggap sapaan murni sebagai topik bisnis AGM."
        ),
        "criteria": {
            "agm_related": (
                "Pesan jelas membahas katalog, produk, bahan, ukuran, harga, "
                "stok, rekomendasi, pesanan custom, toko, atau pengiriman "
                "Toko AGM 2."
            ),
            "out_of_scope": (
                "Pesan jelas membahas topik atau meminta layanan yang tidak "
                "berhubungan dengan produk maupun layanan Toko AGM 2."
            ),
            "unclear_domain": (
                "Isi pesan belum menunjukkan topik bisnis yang jelas, "
                "misalnya hanya sapaan, ungkapan samar, atau rujukan tanpa "
                "objek yang bisa diidentifikasi dari pesan."
            ),
        },
    },
    "business_intent": {
        "type": "choice",
        "instructions": (
            "Pilih satu tujuan bisnis utama pelanggan. Jangan menyamakan "
            "pencarian produk, detail produk, rekomendasi, dan pesanan custom."
        ),
        "criteria": {
            "product_search": (
                "Pelanggan ingin mencari, melihat, menampilkan, atau mengetahui "
                "pilihan produk/kategori di katalog."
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
                "misalnya ukuran, bentuk, desain, jumlah pintu, sekat, atau laci."
            ),
            "store_info": (
                "Pelanggan menanyakan nama toko, alamat, lokasi, jam operasional, "
                "atau informasi dan kontak toko."
            ),
            "delivery": (
                "Pelanggan menanyakan pengiriman, area layanan, ongkos, armada, "
                "atau jadwal pengantaran."
            ),
            "none": (
                "Tidak terdapat tujuan bisnis AGM yang cukup jelas, termasuk "
                "sapaan murni, pesan di luar konteks bisnis, atau permintaan "
                "menghubungi manusia tanpa tujuan bisnis lain."
            ),
        },
    },
    "is_greeting": {
        "type": "noul",
        "instructions": (
            "Apakah pesan mengandung sapaan atau salam pembuka? "
            "Sapaan dapat hadir bersama permintaan bisnis."
        ),
    },
    "requests_human": {
        "type": "noul",
        "instructions": (
            "Apakah pelanggan secara eksplisit meminta berbicara, disambungkan, "
            "atau dialihkan kepada admin, customer service, staf, atau teknisi?"
        ),
    },
    "needs_clarification": {
        "type": "noul",
        "instructions": (
            "Dengan hanya pesan ini dan tanpa riwayat percakapan, apakah "
            "informasi belum cukup untuk menjawab atau melakukan tindakan "
            "secara aman sehingga perlu bertanya kepada pelanggan?"
        ),
    },
}

FIELD_MAP = {
    "domain": ("review_domain", "domain"),
    "business_intent": ("review_business_intent", "business_intent"),
    "is_greeting": ("review_is_greeting", "is_greeting"),
    "requests_human": ("review_requests_human", "requests_human"),
    "needs_clarification": (
        "review_needs_clarification",
        "needs_clarification",
    ),
}

REQUIRED_COLUMNS = {
    "question_id", "question", "split",
    "v2_domain", "v2_business_intent",
    "v2_is_greeting", "v2_requests_human",
    "v2_needs_clarification", "v2_requires_context",
    "v2_label_status", "v2_single_turn_eligible",
}

REVIEW_REQUIRED_COLUMNS = {
    "question_id", "question",
    "review_domain", "review_business_intent",
    "review_is_greeting", "review_requests_human",
    "review_needs_clarification",
    "review_decision", "reviewer",
    "review_guideline_version", "review_context_mode",
    "review_note",
}


def parse_bool(value, field, question_id):
    normalized = str(value).strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ValueError(
        f"{question_id}: nilai boolean tidak valid untuk {field}: {value!r}"
    )


def read_dataset():
    if not DATASET.is_file():
        raise SystemExit(f"BLOCKED: dataset tidak ditemukan: {DATASET}")
    if not REVIEW.is_file():
        raise SystemExit(f"BLOCKED: file review tidak ditemukan: {REVIEW}")

    with DATASET.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        all_rows = list(reader)
        source_columns = set(reader.fieldnames or [])

    missing = sorted(REQUIRED_COLUMNS - source_columns)
    if missing:
        raise SystemExit(f"BLOCKED: kolom dataset hilang: {missing}")

    if len(all_rows) != EXPECTED_TOTAL:
        raise SystemExit(
            f"BLOCKED: diharapkan {EXPECTED_TOTAL} baris sumber, "
            f"ditemukan {len(all_rows)}"
        )

    source_ids = [row["question_id"] for row in all_rows]
    if len(source_ids) != len(set(source_ids)):
        raise SystemExit("BLOCKED: question_id duplikat dalam dataset sumber")

    eligible_source = [
        row for row in all_rows
        if row["v2_single_turn_eligible"].strip().lower() == "true"
    ]
    pending = [
        row for row in all_rows
        if row["v2_single_turn_eligible"].strip().lower() == "false"
    ]

    if len(eligible_source) != EXPECTED_ELIGIBLE or len(pending) != 18:
        raise SystemExit(
            "BLOCKED: pembagian dataset berubah; "
            f"eligible={len(eligible_source)}, pending={len(pending)}"
        )

    for row in eligible_source:
        qid = row["question_id"]
        if parse_bool(row["v2_requires_context"], "requires_context", qid):
            raise SystemExit(f"BLOCKED: {qid} membutuhkan konteks sebelumnya")
        if not row["question"].strip():
            raise SystemExit(f"BLOCKED: pertanyaan kosong pada {qid}")

    with REVIEW.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        review_rows = list(reader)
        review_columns = set(reader.fieldnames or [])

    missing_review = sorted(REVIEW_REQUIRED_COLUMNS - review_columns)
    if missing_review:
        raise SystemExit(
            f"BLOCKED: kolom file review hilang: {missing_review}"
        )

    if len(review_rows) != EXPECTED_ELIGIBLE:
        raise SystemExit(
            f"BLOCKED: diharapkan {EXPECTED_ELIGIBLE} baris review, "
            f"ditemukan {len(review_rows)}"
        )

    review_ids = [row["question_id"] for row in review_rows]
    if len(review_ids) != len(set(review_ids)):
        raise SystemExit("BLOCKED: question_id duplikat dalam file review")

    source_by_id = {row["question_id"]: row for row in eligible_source}
    review_by_id = {row["question_id"]: row for row in review_rows}

    missing_ids = sorted(set(source_by_id) - set(review_by_id))
    extra_ids = sorted(set(review_by_id) - set(source_by_id))

    if missing_ids or extra_ids:
        raise SystemExit(
            "BLOCKED: ID dataset dan review tidak sama; "
            f"missing={missing_ids}, extra={extra_ids}"
        )

    allowed_reviewers = {
        "USER_APPROVED_IN_CONVERSATION",
        "USER_AUTHORIZED_ASSISTANT_REVIEW",
    }

    eligible = []

    for qid, source in source_by_id.items():
        reviewed = review_by_id[qid]

        if reviewed["question"] != source["question"]:
            raise SystemExit(
                f"BLOCKED: teks pertanyaan sumber dan review berbeda pada {qid}"
            )

        if reviewed["review_decision"].strip().upper() != "APPROVED":
            raise SystemExit(
                f"BLOCKED: review belum APPROVED pada {qid}"
            )

        reviewer = reviewed["reviewer"].strip()
        if reviewer not in allowed_reviewers:
            raise SystemExit(
                f"BLOCKED: identitas reviewer tidak dikenal pada {qid}: {reviewer!r}"
            )

        guideline = reviewed["review_guideline_version"].strip()
        if not guideline:
            raise SystemExit(
                f"BLOCKED: versi pedoman review kosong pada {qid}"
            )

        context_mode = reviewed["review_context_mode"].strip()
        if context_mode.upper() != "SINGLE_TURN":
            raise SystemExit(
                f"BLOCKED: mode review bukan SINGLE_TURN pada {qid}: "
                f"{context_mode!r}"
            )

        if reviewed["review_domain"] not in DOMAIN_LABELS:
            raise SystemExit(f"BLOCKED: domain review tidak valid pada {qid}")

        if reviewed["review_business_intent"] not in INTENT_LABELS:
            raise SystemExit(f"BLOCKED: business intent review tidak valid pada {qid}")

        for field in (
            "review_is_greeting",
            "review_requests_human",
            "review_needs_clarification",
        ):
            parse_bool(reviewed[field], field, qid)

        merged = dict(source)
        for column in REVIEW_REQUIRED_COLUMNS:
            if column != "question_id":
                merged[column] = reviewed[column]

        merged["_review_decision"] = reviewed["review_decision"].strip()
        merged["_reviewer"] = reviewer
        merged["_review_guideline_version"] = guideline
        merged["_review_context_mode"] = context_mode
        merged["_review_note"] = reviewed["review_note"]

        eligible.append(merged)

    if len(eligible) != EXPECTED_ELIGIBLE:
        raise SystemExit("BLOCKED: jumlah data reviewed tidak sesuai")

    return all_rows, eligible, pending


def display_label(value):
    if value is None:
        return NO_ANSWER
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def probability_margin(probabilities):
    if not isinstance(probabilities, dict):
        return None
    parsed = []
    for value in probabilities.values():
        try:
            parsed.append(float(value))
        except (TypeError, ValueError):
            continue
    if len(parsed) < 2:
        return None
    parsed.sort(reverse=True)
    return parsed[0] - parsed[1]


def metric_block(expected, predicted, labels):
    total = len(expected)
    correct = sum(a == b for a, b in zip(expected, predicted))
    per_label = {}
    f1_values = []

    for label in labels:
        tp = sum(a == label and b == label for a, b in zip(expected, predicted))
        fp = sum(a != label and b == label for a, b in zip(expected, predicted))
        fn = sum(a == label and b != label for a, b in zip(expected, predicted))
        support = sum(a == label for a in expected)

        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )
        f1_values.append(f1)
        per_label[display_label(label)] = {
            "support": support,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }

    matrix_columns = list(labels)
    if any(value not in labels for value in predicted):
        matrix_columns.append(NO_ANSWER)

    matrix = {
        display_label(label): {
            display_label(column): 0 for column in matrix_columns
        }
        for label in labels
    }

    for actual, guess in zip(expected, predicted):
        column = guess if guess in labels else NO_ANSWER
        matrix[display_label(actual)][display_label(column)] += 1

    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "macro_f1": statistics.mean(f1_values) if f1_values else 0.0,
        "per_label": per_label,
        "confusion_matrix": matrix,
        "confusion_columns": [display_label(x) for x in matrix_columns],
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
        ece += len(members) / len(pairs) * abs(avg_confidence - accuracy)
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
            "Diagnostik eksploratif pada sampel kecil; bukan bukti kalibrasi "
            "atau probabilitas kebenaran yang tervalidasi."
        ),
    }


def write_csv(path, records, fieldnames):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)


def main():
    parser = argparse.ArgumentParser(
        description="Reviewed-label single-turn Laya evaluation for AGM"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate source/review files without model loading or inference",
    )
    args = parser.parse_args()

    all_rows, eligible, pending = read_dataset()

    reviewer_counts = dict(Counter(row["_reviewer"] for row in eligible))
    decision_counts = dict(Counter(
        row["_review_decision"].strip().upper() for row in eligible
    ))
    guideline_counts = dict(Counter(
        row["_review_guideline_version"] for row in eligible
    ))

    print("PASS: dataset sumber 110 baris")
    print("PASS: 92 single-turn ID cocok dengan 92 review ID")
    print("PASS: seluruh keputusan review APPROVED")
    print("REVIEWER DISTRIBUTION:", reviewer_counts)
    print("REVIEW DECISION DISTRIBUTION:", decision_counts)
    print("GUIDELINE DISTRIBUTION:", guideline_counts)

    if args.dry_run:
        print("\\n===== REVIEWED SINGLE-TURN DRY-RUN =====")
        print("MODE: DRY_RUN_NO_INFERENCE")
        print("FIXTURES VALIDATED:", len(eligible))
        print("MULTI-TURN EXCLUDED:", len(pending))
        print("DATASET SHA-256:", hashlib.sha256(DATASET.read_bytes()).hexdigest())
        print("REVIEW SHA-256:", hashlib.sha256(REVIEW.read_bytes()).hexdigest())
        print("MODEL PATH:", MODEL_PATH)
        print("PASS: tidak ada model yang dimuat")
        print("PASS: tidak ada inference")
        print("PASS: tidak ada laporan yang ditulis")
        print("STATUS: READY_FOR_REVIEWED_INFERENCE")
        return

    print("Loading model:", MODEL_ID, flush=True)

    load_started = time.perf_counter()
    agent = laya.load(MODEL_PATH, device="cpu")
    model_load_seconds = time.perf_counter() - load_started
    print(f"PASS: model loaded in {model_load_seconds:.3f}s", flush=True)

    predictions = []
    started = time.perf_counter()

    for index, row in enumerate(eligible, start=1):
        qid = row["question_id"]
        inference_started = time.perf_counter()

        details = laya.decide(
            agent,
            row["question"].strip(),
            questions=QUESTIONS,
            return_details=True,
            lang="id",
        )

        latency = time.perf_counter() - inference_started
        answers = details.answers or {}
        record = {
            "question_id": qid,
            "question": row["question"],
            "split": row["split"],
            "label_status": row["v2_label_status"],
            "review_decision": row["_review_decision"],
            "reviewer": row["_reviewer"],
            "review_guideline_version": row["_review_guideline_version"],
            "review_context_mode": row["_review_context_mode"],
            "review_note": row["_review_note"],
            "latency_seconds": latency,
        }

        for field, (expected_column, answer_name) in FIELD_MAP.items():
            if field in ("domain", "business_intent"):
                expected = row[expected_column]
            else:
                expected = parse_bool(row[expected_column], expected_column, qid)

            answer = answers.get(answer_name)
            if not isinstance(answer, dict):
                answer = {}

            if field in ("domain", "business_intent"):
                predicted = answer.get("choice")
                allowed = DOMAIN_LABELS if field == "domain" else INTENT_LABELS
                if predicted not in allowed:
                    predicted = None
            else:
                raw_probability = answer.get("noul")
                try:
                    probability_true = float(raw_probability)
                    predicted = probability_true >= 0.5
                except (TypeError, ValueError):
                    predicted = None

            probs = details.probabilities.get(answer_name, {})
            if not isinstance(probs, dict):
                probs = {}

            record[f"{field}_expected"] = expected
            record[f"{field}_predicted"] = predicted
            record[f"{field}_correct"] = (
                None if predicted is None else predicted == expected
            )
            record[f"{field}_answer_confidence"] = (
                details.answer_confidence.get(answer_name)
            )
            record[f"{field}_decision_confidence"] = (
                details.confidence.get(answer_name)
            )
            record[f"{field}_margin"] = probability_margin(probs)
            record[f"{field}_probabilities"] = json.dumps(
                probs, ensure_ascii=False, sort_keys=True
            )

        predictions.append(record)

        if index % 10 == 0 or index == len(eligible):
            print(
                f"PROGRESS: {index}/{len(eligible)} "
                f"({index / len(eligible) * 100:.1f}%)",
                flush=True,
            )

    evaluation_seconds = time.perf_counter() - started

    domain_expected = [r["domain_expected"] for r in predictions]
    domain_predicted = [r["domain_predicted"] for r in predictions]
    intent_expected = [r["business_intent_expected"] for r in predictions]
    intent_predicted = [r["business_intent_predicted"] for r in predictions]

    domain_metrics = metric_block(
        domain_expected, domain_predicted, DOMAIN_LABELS
    )
    intent_metrics = metric_block(
        intent_expected, intent_predicted, INTENT_LABELS
    )

    signal_metrics = {}
    for field in ("is_greeting", "requests_human", "needs_clarification"):
        expected = [r[f"{field}_expected"] for r in predictions]
        predicted = [r[f"{field}_predicted"] for r in predictions]
        signal_metrics[field] = metric_block(expected, predicted, [False, True])

    field_metrics = {
        "domain": domain_metrics,
        "business_intent": intent_metrics,
        **signal_metrics,
    }

    for field in FIELD_MAP:
        field_metrics[field]["calibration_diagnostic"] = calibration_block(
            predictions, field
        )

    latencies = [r["latency_seconds"] for r in predictions]
    confidence_summary = {}
    for field in FIELD_MAP:
        values = [
            float(r[f"{field}_answer_confidence"])
            for r in predictions
            if r[f"{field}_answer_confidence"] is not None
        ]
        margins = [
            float(r[f"{field}_margin"])
            for r in predictions
            if r[f"{field}_margin"] is not None
        ]
        confidence_summary[field] = {
            "answer_confidence_count": len(values),
            "mean_answer_confidence": (
                statistics.mean(values) if values else None
            ),
            "mean_margin": statistics.mean(margins) if margins else None,
        }

    errors = []
    for record in predictions:
        for field in FIELD_MAP:
            if record[f"{field}_correct"] is not True:
                errors.append({
                    "question_id": record["question_id"],
                    "question": record["question"],
                    "review_decision": record["review_decision"],
                    "reviewer": record["reviewer"],
                    "review_guideline_version": record["review_guideline_version"],
                    "field": field,
                    "expected": display_label(record[f"{field}_expected"]),
                    "predicted": display_label(record[f"{field}_predicted"]),
                    "answer_confidence": record[f"{field}_answer_confidence"],
                    "margin": record[f"{field}_margin"],
                    "latency_seconds": record["latency_seconds"],
                    "probabilities": record[f"{field}_probabilities"],
                })

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output_dir = REPORT_ROOT / "laya_reviewed_v1" / f"run_{timestamp}"
    output_dir.mkdir(parents=True, exist_ok=False)

    prediction_columns = [
        "question_id", "question", "split", "label_status",
        "review_decision", "reviewer", "review_guideline_version",
        "review_context_mode", "review_note", "latency_seconds"
    ]
    for field in FIELD_MAP:
        prediction_columns.extend([
            f"{field}_expected",
            f"{field}_predicted",
            f"{field}_correct",
            f"{field}_answer_confidence",
            f"{field}_decision_confidence",
            f"{field}_margin",
            f"{field}_probabilities",
        ])

    write_csv(
        output_dir / "predictions.csv", predictions, prediction_columns
    )
    write_csv(
        output_dir / "errors.csv",
        errors,
        [
            "question_id", "question", "review_decision", "reviewer",
            "review_guideline_version", "field", "expected", "predicted",
            "answer_confidence", "margin", "latency_seconds", "probabilities",
        ],
    )

    for field in ("domain", "business_intent", "is_greeting",
                  "requests_human", "needs_clarification"):
        matrix = field_metrics[field]["confusion_matrix"]
        columns = field_metrics[field]["confusion_columns"]
        matrix_rows = []
        for expected_label, cells in matrix.items():
            item = {"expected": expected_label}
            item.update({column: cells.get(column, 0) for column in columns})
            matrix_rows.append(item)
        write_csv(
            output_dir / f"confusion_{field}.csv",
            matrix_rows,
            ["expected", *columns],
        )

    label_status_counts = dict(Counter(
        row["v2_label_status"] for row in all_rows
    ))
    split_counts = dict(Counter(row["split"] for row in eligible))

    summary = {
        "benchmark_status": "EXPLORATORY_NOT_FINAL",
        "approval": {
            "review_decisions_approved": True,
            "independent_human_label_review_complete": False,
            "held_out_test_confirmed": False,
            "production_readiness_confirmed": False,
        },
        "review": {
            "file": str(REVIEW.relative_to(ROOT)),
            "rows": len(eligible),
            "decision_distribution": dict(Counter(row["_review_decision"].strip().upper() for row in eligible)),
            "reviewer_distribution": dict(Counter(row["_reviewer"] for row in eligible)),
            "guideline_version_distribution": dict(Counter(row["_review_guideline_version"] for row in eligible)),
            "context_mode_distribution": dict(Counter(row["_review_context_mode"] for row in eligible)),
            "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
            "review_sha256": hashlib.sha256(REVIEW.read_bytes()).hexdigest(),
            "expected_label_columns": {field: columns[0] for field, columns in FIELD_MAP.items()},
        },
        "model": MODEL_ID,
        "device": "cpu",
        "language": "id",
        "inference_calls": len(predictions),
        "dataset": str(DATASET.relative_to(ROOT)),
        "dataset_total_rows": len(all_rows),
        "single_turn_evaluated": len(eligible),
        "multi_turn_excluded_pending_fixtures": len(pending),
        "split_distribution_single_turn": split_counts,
        "label_status_distribution_all_rows": label_status_counts,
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
                for record in predictions
            )
            for field in FIELD_MAP
        },
        "total_field_errors": len(errors),
        "interpretation_notes": [
            "Evaluasi memakai 92 baris single-turn dengan label dari kolom review_*.",
            "Seluruh baris memiliki review_decision APPROVED; ini bukan bukti bahwa semua label diperiksa secara independen oleh manusia.",
            "Distribusi reviewer dan versi pedoman dicatat dalam summary dan predictions.csv.",
            "Pedoman anotasi pada data ini masih berstatus DRAFT.",
            "18 baris multi-turn dikecualikan dan dievaluasi terpisah.",
            "Answer confidence bukan probabilitas bahwa jawaban benar.",
            "ECE 10-bin hanya diagnostik eksploratif pada sampel ini.",
            "Hasil ini bukan held-out test atau keputusan kesiapan produksi.",
            "Satu pemanggilan Laya menghasilkan lima field per pertanyaan.",
        ],
        "output_directory": str(output_dir.relative_to(ROOT)),
    }

    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n===== HASIL EVALUASI =====")
    print("STATUS:", summary["benchmark_status"])
    print("SINGLE-TURN:", len(predictions))
    print(
        "DOMAIN:",
        f"accuracy={domain_metrics['accuracy']:.4f}",
        f"macro_f1={domain_metrics['macro_f1']:.4f}",
    )
    print(
        "BUSINESS INTENT:",
        f"accuracy={intent_metrics['accuracy']:.4f}",
        f"macro_f1={intent_metrics['macro_f1']:.4f}",
    )
    for field in ("is_greeting", "requests_human", "needs_clarification"):
        item = signal_metrics[field]
        positive = item["per_label"]["true"]
        print(
            f"{field}:",
            f"accuracy={item['accuracy']:.4f}",
            f"macro_f1={item['macro_f1']:.4f}",
            f"precision_true={positive['precision']:.4f}",
            f"recall_true={positive['recall']:.4f}",
            f"f1_true={positive['f1']:.4f}",
        )
    print(
        "LATENCY:",
        f"mean={statistics.mean(latencies):.4f}s",
        f"median={statistics.median(latencies):.4f}s",
        f"p95={summary['latency_seconds']['p95']:.4f}s",
    )
    print("FIELD ERRORS:", summary["error_count_by_field"])
    print("TOTAL FIELD ERRORS:", len(errors))
    print("REPORT:", output_dir.relative_to(ROOT))
    print("PASS: evaluasi selesai; hasil tetap berstatus eksploratif")


if __name__ == "__main__":
    main()
