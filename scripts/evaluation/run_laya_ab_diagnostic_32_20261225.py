#!/usr/bin/env python3

import csv
import importlib.util
import json
import random
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import laya


ROOT = Path(__file__).resolve().parents[2]
EVALUATOR = ROOT / "scripts/evaluation/evaluate_laya_intent_v2.py"

spec = importlib.util.spec_from_file_location("agm_laya_eval", EVALUATOR)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def build_english_questions():
    return {
        "domain": {
            "type": "choice",
            "instructions": "Classify the domain of the user's message.",
            "criteria": {
                "agm_related": (
                    "The message concerns AGM store products or services, "
                    "including furniture, glass, cabinets, shelves, aluminium, "
                    "ACP, rolling doors, kitchen sets, displays, partitions, "
                    "custom products, prices, stock, store information, or delivery."
                ),
                "out_of_scope": (
                    "The message clearly concerns a topic unrelated to AGM "
                    "products or services, such as unrelated coding, language "
                    "learning, general trivia, or unrelated news."
                ),
                "unclear_domain": (
                    "The message does not provide enough information to identify "
                    "a topic, such as a greeting alone, a vague request, or an "
                    "unresolved reference with no identifiable subject."
                ),
            },
        },
        "business_intent": {
            "type": "choice",
            "instructions": "Identify the customer's primary business intent.",
            "criteria": {
                "product_search": (
                    "The customer wants to find, browse, view, display, or list "
                    "product choices or catalog categories."
                ),
                "product_detail": (
                    "The customer asks about product attributes or characteristics, "
                    "including material, dimensions, model, function, construction, "
                    "use, or suitability."
                ),
                "price_stock": (
                    "The customer asks about price, cost, discount, inventory, "
                    "availability, or whether a product is in stock or ready."
                ),
                "recommendation": (
                    "The customer asks for advice or a product suggestion based "
                    "on needs, room, use case, or preferences."
                ),
                "custom_order": (
                    "The customer requests a made-to-order or modified product, "
                    "including custom dimensions, shape, design, doors, shelves, "
                    "partitions, or drawers."
                ),
                "store_info": (
                    "The customer asks for the store name, address, location, "
                    "opening hours, or store contact information."
                ),
                "delivery": (
                    "The customer asks about shipping, delivery area, delivery "
                    "cost, delivery vehicles, or delivery scheduling."
                ),
                "none": (
                    "No specific AGM business intent is expressed, including "
                    "greetings, unrelated requests, vague statements, or a "
                    "human handoff request without another business intent."
                ),
            },
        },
    }


def metric_block(records, field, labels):
    if field == "domain":
        expected_key = "expected_domain"
        predicted_key = "predicted_domain"
    elif field == "business_intent":
        expected_key = "expected_intent"
        predicted_key = "predicted_business_intent"
    else:
        raise ValueError(f"Unknown field: {field}")

    no_answer = "<NO_ANSWER>"
    prediction_labels = list(labels) + [no_answer]

    expected = [r[expected_key] for r in records]
    predicted = [
        r[predicted_key] if r[predicted_key] in labels else no_answer
        for r in records
    ]

    confusion = {
        label: {
            prediction: sum(
                actual == label and guess == prediction
                for actual, guess in zip(expected, predicted)
            )
            for prediction in prediction_labels
        }
        for label in labels
    }

    total = len(records)
    correct = sum(
        actual == guess
        for actual, guess in zip(expected, predicted)
    )

    f1_values = []
    per_label = {}

    for label in labels:
        tp = confusion[label][label]
        fp = sum(
            confusion[other][label]
            for other in labels
            if other != label
        )
        fn = sum(
            confusion[label][other]
            for other in prediction_labels
            if other != label
        )

        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )

        f1_values.append(f1)
        per_label[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": expected.count(label),
        }

    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "macro_f1": (
            sum(f1_values) / len(f1_values) if f1_values else 0.0
        ),
        "expected_distribution": dict(Counter(expected)),
        "predicted_distribution": dict(Counter(predicted)),
        "confusion_matrix": confusion,
        "per_label": per_label,
    }


def main():
    print("===== 1. MEMBACA DATASET =====", flush=True)

    _, eligible, _ = mod.read_dataset()

    selected_ids = ['LAYA-PRODUCT_SEARCH-07', 'LAYA-PRODUCT_SEARCH-02', 'LAYA-PRODUCT_SEARCH-05', 'LAYA-PRODUCT_SEARCH-10', 'LAYA-PRODUCT_DETAIL-05', 'LAYA-PRODUCT_DETAIL-09', 'LAYA-PRODUCT_DETAIL-03', 'LAYA-PRODUCT_DETAIL-07', 'LAYA-PRICE_STOCK-05', 'LAYA-PRICE_STOCK-08', 'LAYA-PRICE_STOCK-09', 'LAYA-PRICE_STOCK-06', 'LAYA-RECOMMENDATION-01', 'LAYA-RECOMMENDATION-07', 'LAYA-RECOMMENDATION-08', 'LAYA-RECOMMENDATION-09', 'LAYA-CUSTOM_ORDER-07', 'LAYA-CUSTOM_ORDER-02', 'LAYA-CUSTOM_ORDER-04', 'LAYA-CUSTOM_ORDER-05', 'LAYA-STORE_INFO-04', 'LAYA-STORE_INFO-10', 'LAYA-HUMAN_HANDOFF-05', 'LAYA-STORE_INFO-05', 'LAYA-DELIVERY-07', 'LAYA-DELIVERY-06', 'LAYA-DELIVERY-08', 'LAYA-DELIVERY-02', 'LAYA-HUMAN_HANDOFF-09', 'LAYA-HUMAN_HANDOFF-01', 'LAYA-HUMAN_HANDOFF-06', 'LAYA-CLARIFICATION-09']

    rows_by_id = {
        row["question_id"]: row
        for row in eligible
    }

    missing_ids = [
        qid for qid in selected_ids
        if qid not in rows_by_id
    ]

    if missing_ids:
        raise SystemExit(
            f"BLOCKED: ID tidak ditemukan dalam dataset eligible: {missing_ids}"
        )

    sample = [rows_by_id[qid] for qid in selected_ids]

    from collections import Counter

    counts = Counter(row["v2_business_intent"] for row in sample)

    expected_counts = {
        "product_search": 4,
        "product_detail": 4,
        "price_stock": 4,
        "recommendation": 4,
        "custom_order": 4,
        "store_info": 4,
        "delivery": 4,
        "none": 4,
    }

    if len(sample) != 32:
        raise SystemExit("BLOCKED: jumlah sampel bukan 32.")

    if counts != Counter(expected_counts):
        raise SystemExit(
            f"BLOCKED: distribusi intent tidak cocok: {dict(counts)}"
        )

    if any(row["v2_domain"] != "agm_related" for row in sample):
        raise SystemExit("BLOCKED: ditemukan sampel non-AGM.")

    print("PASS: 32 ID tervalidasi.", flush=True)
    print("INTENT SUPPORT:", dict(counts), flush=True)
    print("SAMPLE IDS:", [row["question_id"] for row in sample], flush=True)

    questions_id = {
        "domain": mod.QUESTIONS["domain"],
        "business_intent": mod.QUESTIONS["business_intent"],
    }

    conditions = {
        "A_five_fields_id": mod.QUESTIONS,
        "B_two_fields_id": questions_id,
        "C_two_fields_en": build_english_questions(),
    }

    print("\n===== 2. MEMUAT MODEL =====", flush=True)

    load_started = time.perf_counter()
    agent = laya.load(mod.MODEL_ID, device="cpu")
    load_seconds = time.perf_counter() - load_started

    print(
        f"PASS: model loaded in {load_seconds:.3f}s",
        flush=True,
    )

    results = {name: {} for name in conditions}
    latencies = {name: [] for name in conditions}

    experiment_started = time.perf_counter()

    print("\n===== 3. INFERENCE =====", flush=True)

    for index, row in enumerate(sample, 1):
        qid = row["question_id"]

        for condition, questions in conditions.items():
            inference_started = time.perf_counter()

            details = laya.decide(
                agent,
                row["question"].strip(),
                questions=questions,
                return_details=True,
                lang="id",
            )

            latencies[condition].append(
                time.perf_counter() - inference_started
            )

            answers = details.answers or {}

            record = {
                "question_id": qid,
                "question": row["question"],
                "expected_domain": row["v2_domain"],
                "expected_intent": row["v2_business_intent"],
            }

            for field, allowed in (
                ("domain", mod.DOMAIN_LABELS),
                ("business_intent", mod.INTENT_LABELS),
            ):
                answer = answers.get(field)

                if not isinstance(answer, dict):
                    answer = {}

                predicted = answer.get("choice")

                if predicted not in allowed:
                    predicted = None

                expected = (
                    record["expected_domain"]
                    if field == "domain"
                    else record["expected_intent"]
                )

                confidence = (details.answer_confidence or {}).get(field)

                if field == "domain":
                    record["predicted_domain"] = predicted
                    record["domain_correct"] = (
                        None if predicted is None
                        else predicted == expected
                    )
                    record["domain_answer_confidence"] = confidence
                else:
                    record["predicted_business_intent"] = predicted
                    record["business_intent_correct"] = (
                        None if predicted is None
                        else predicted == expected
                    )
                    record["business_intent_answer_confidence"] = confidence

            results[condition][qid] = record

        if index % 4 == 0 or index == len(sample):
            print(
                f"PROGRESS: {index}/{len(sample)} "
                f"({index / len(sample) * 100:.0f}%)",
                flush=True,
            )

    print("\n===== 4. HASIL PERBANDINGAN =====")

    summary = {
        "status": "EXPLORATORY_DIAGNOSTIC_NOT_FINAL",
        "model": mod.MODEL_ID,
        "sample_size": len(sample),
        "inference_count": len(sample) * len(conditions),
        "sampling_method": "fixed_balanced_32_agm_related",
        "sampling_per_business_intent": 4,
        "label_human_review_complete": False,
        "model_load_seconds": load_seconds,
        "sample_question_ids": [r["question_id"] for r in sample],
        "conditions": {},
    }

    for condition in conditions:
        print(f"\n--- {condition} ---")

        condition_records = list(results[condition].values())

        condition_summary = {
            "mean_latency_seconds": statistics.mean(
                latencies[condition]
            ),
            "median_latency_seconds": statistics.median(
                latencies[condition]
            ),
        }

        print(
            "MEAN LATENCY:",
            round(condition_summary["mean_latency_seconds"], 4),
        )
        print(
            "MEDIAN LATENCY:",
            round(condition_summary["median_latency_seconds"], 4),
        )

        for field, labels in (
            ("domain", mod.DOMAIN_LABELS),
            ("business_intent", mod.INTENT_LABELS),
        ):
            metrics = metric_block(
                condition_records,
                field,
                labels,
            )

            condition_summary[field] = metrics

            print(
                field,
                f"accuracy={metrics['correct']}/{metrics['total']}",
                f"({metrics['accuracy']:.2%})",
                f"macro_f1={metrics['macro_f1']:.4f}",
            )
            print("EXPECTED:", metrics["expected_distribution"])
            print("PREDICTED:", metrics["predicted_distribution"])
            print(
                "CONFUSION:",
                json.dumps(
                    metrics["confusion_matrix"],
                    ensure_ascii=False,
                ),
            )

        summary["conditions"][condition] = condition_summary

    print("\n===== 5. PERBANDINGAN PER KASUS =====")

    for row in sample:
        qid = row["question_id"]
        print(f"\n{qid} | {row['question']}")

        for condition in conditions:
            result = results[condition][qid]

            print(
                condition,
                "| domain:", result["predicted_domain"],
                "| intent:", result["predicted_business_intent"],
            )

    elapsed = time.perf_counter() - experiment_started
    summary["total_inference_seconds"] = elapsed

    report_id = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    output_dir = (
        ROOT
        / "scripts/evaluation/reports/laya_ab_diagnostic_32"
        / f"run_{report_id}"
    )

    output_dir.mkdir(parents=True, exist_ok=False)

    csv_path = output_dir / "predictions.csv"

    columns = [
        "condition",
        "question_id",
        "question",
        "expected_domain",
        "predicted_domain",
        "domain_correct",
        "domain_answer_confidence",
        "expected_intent",
        "predicted_business_intent",
        "business_intent_correct",
        "business_intent_answer_confidence",
    ]

    with csv_path.open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()

        for condition in conditions:
            for record in results[condition].values():
                writer.writerow({
                    "condition": condition,
                    **record,
                })

    summary["report_directory"] = str(output_dir)

    summary_path = output_dir / "summary.json"

    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)

    print("\n===== 6. STATUS =====")
    print("PASS: eksperimen selesai")
    print("STATUS: EXPLORATORY_DIAGNOSTIC_NOT_FINAL")
    print("INFERENCES:", summary["inference_count"])
    print("ELAPSED:", round(elapsed, 2), "seconds")
    print("REPORT:", output_dir)
    print("CSV:", csv_path)
    print("SUMMARY:", summary_path)


if __name__ == "__main__":
    main()
