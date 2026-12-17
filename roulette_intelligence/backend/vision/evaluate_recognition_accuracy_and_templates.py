from typing import Any


DATASET_TARGET_VERIFIED_SAMPLES = 100


def _read_sample_field(sample: Any, field_name: str, default_value: Any = None) -> Any:
    if isinstance(sample, dict):
        return sample.get(field_name, default_value)
    return getattr(sample, field_name, default_value)


def assign_dataset_split(verified_count: int) -> str:
    ordinal = max(1, int(verified_count))
    position_in_hundred = ((ordinal - 1) % 100) + 1
    if position_in_hundred <= 60:
        return "train"
    if position_in_hundred <= 80:
        return "validation"
    return "test"


def _classify_confidence_bucket(confidence_value: float) -> str:
    if confidence_value >= 95.0:
        return "95-100"
    if confidence_value >= 80.0:
        return "80-94.9"
    if confidence_value >= 60.0:
        return "60-79.9"
    return "0-59.9"


def _build_honest_recommendation(
    verified_samples: int,
    overall_accuracy_percent: float | None,
    unseen_test_accuracy_percent: float | None,
    unseen_test_count: int,
    per_number_errors: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if verified_samples == 0:
        return {
            "status": "no_verified_samples",
            "model_trained": False,
            "summary": (
                "No verified spin samples have been recorded yet. Confirm or correct captured "
                "spins in the Learning Center before evaluating recognition accuracy."
            ),
            "actions": [
                "Calibrate the winning-number crop region on your live roulette table.",
                "Verify at least 100 real spin screenshots across train/validation/test splits.",
            ],
        }

    if verified_samples < DATASET_TARGET_VERIFIED_SAMPLES:
        remaining = DATASET_TARGET_VERIFIED_SAMPLES - verified_samples
        return {
            "status": "collecting_verified_samples",
            "model_trained": False,
            "summary": (
                f"Collected {verified_samples}/{DATASET_TARGET_VERIFIED_SAMPLES} verified samples "
                f"(preliminary accuracy: {overall_accuracy_percent:.2f}%). "
                f"Verify {remaining} more spins before deciding whether preprocessing tuning, "
                "template expansion, or a custom classifier is justified. No custom model has been trained."
            ),
            "actions": [
                f"Continue verifying live spin captures ({remaining} remaining to reach 100).",
                "Do not train a custom model until unseen test-split errors are measured after 100 verified samples.",
            ],
        }

    evaluation_accuracy = (
        unseen_test_accuracy_percent
        if unseen_test_count > 0 and unseen_test_accuracy_percent is not None
        else (overall_accuracy_percent or 0.0)
    )
    evaluation_basis = (
        f"unseen test split ({unseen_test_count} samples)"
        if unseen_test_count > 0 and unseen_test_accuracy_percent is not None
        else f"all {verified_samples} verified samples"
    )

    most_error_prone = [
        number for number, info in per_number_errors.items() if info["errors"] > 0
    ][:5]

    if evaluation_accuracy >= 97.0:
        return {
            "status": "ocr_sufficient",
            "model_trained": False,
            "summary": (
                f"Measured {evaluation_accuracy:.2f}% accuracy on {evaluation_basis}. "
                "Current local RapidOCR + OpenCV preprocessing pipeline is performing reliably; "
                "no custom neural model training is needed."
            ),
            "actions": [
                "Keep current OCR + template matching configuration.",
                "Spot-check occasional low-confidence captures if game resolution or theme changes.",
            ],
        }

    if evaluation_accuracy >= 90.0:
        action_list = [
            "Review crop tightness and tune CLAHE/thresholding/upscaling in preprocessing settings.",
            "Enable verified screenshot templates in OpenCvTemplateMatcherAdapter to disambiguate similar digits (0/6/8/9, 1/7).",
        ]
        if most_error_prone:
            action_list.append(
                f"Inspect error-prone numbers first: {', '.join(most_error_prone)}."
            )
        return {
            "status": "tune_preprocessing_and_templates",
            "model_trained": False,
            "summary": (
                f"Measured {evaluation_accuracy:.2f}% accuracy on {evaluation_basis}. "
                "Preprocessing tuning and verified template matching are recommended before "
                "considering a custom model. No custom model has been trained."
            ),
            "actions": action_list,
        }

    action_list = [
        "Verify region crop alignment and check for resolution drift or chip occlusion.",
        "Test grayscale/contrast/inversion preprocessing adjustments on the train split first.",
        "If unseen test accuracy stays below 90% after preprocessing and template tuning, collecting additional labeled samples to evaluate a lightweight custom digit classifier is justified.",
    ]
    if most_error_prone:
        action_list.append(
            f"Highest-error labels observed: {', '.join(most_error_prone)}."
        )
    return {
        "status": "evaluate_custom_classifier",
        "model_trained": False,
        "summary": (
            f"Measured {evaluation_accuracy:.2f}% accuracy on {evaluation_basis}, which is below "
            "the 90% threshold. After confirming crop calibration and preprocessing tuning, "
            "evaluating a lightweight custom digit classifier may be justified (no model is currently trained)."
        ),
        "actions": action_list,
    }


def evaluate_learning_dataset(samples: list[Any]) -> dict[str, Any]:
    total_samples = len(samples)
    verified_entries: list[Any] = []
    unverified_excluded = 0

    for sample in samples:
        is_verified = bool(_read_sample_field(sample, "is_verified", False))
        confirmed_raw = _read_sample_field(sample, "confirmed_number", None)
        confirmed_text = str(confirmed_raw).strip() if confirmed_raw is not None else ""
        if is_verified and confirmed_text != "":
            verified_entries.append(sample)
        else:
            unverified_excluded += 1

    split_totals: dict[str, dict[str, Any]] = {
        "train": {"total": 0, "correct": 0, "incorrect": 0, "accuracy_percent": None},
        "validation": {"total": 0, "correct": 0, "incorrect": 0, "accuracy_percent": None},
        "test": {"total": 0, "correct": 0, "incorrect": 0, "accuracy_percent": None},
    }

    confidence_buckets: dict[str, dict[str, Any]] = {
        "95-100": {"total": 0, "correct": 0, "accuracy_percent": None},
        "80-94.9": {"total": 0, "correct": 0, "accuracy_percent": None},
        "60-79.9": {"total": 0, "correct": 0, "accuracy_percent": None},
        "0-59.9": {"total": 0, "correct": 0, "accuracy_percent": None},
    }

    per_number_stats: dict[str, dict[str, Any]] = {}
    processing_times_ms: list[float] = []
    total_correct = 0

    for verified_ordinal, sample in enumerate(verified_entries, start=1):
        confirmed_number = str(_read_sample_field(sample, "confirmed_number", "")).strip()
        detected_raw = _read_sample_field(sample, "detected_number", None)
        detected_number = str(detected_raw).strip() if detected_raw is not None else ""
        confidence_value = float(_read_sample_field(sample, "confidence", 0.0) or 0.0)

        explicit_split = _read_sample_field(sample, "dataset_split", None)
        if explicit_split in split_totals:
            assigned_split = str(explicit_split)
        else:
            assigned_split = assign_dataset_split(verified_ordinal)

        # Preserve strict string comparison so "00" and "0" are never conflated.
        is_exact_match = detected_number == confirmed_number
        if is_exact_match:
            total_correct += 1

        split_record = split_totals[assigned_split]
        split_record["total"] += 1
        if is_exact_match:
            split_record["correct"] += 1
        else:
            split_record["incorrect"] += 1

        bucket_key = _classify_confidence_bucket(confidence_value)
        bucket_record = confidence_buckets[bucket_key]
        bucket_record["total"] += 1
        if is_exact_match:
            bucket_record["correct"] += 1

        number_record = per_number_stats.setdefault(
            confirmed_number,
            {"total": 0, "errors": 0, "error_rate_percent": 0.0, "confused_with": {}},
        )
        number_record["total"] += 1
        if not is_exact_match:
            number_record["errors"] += 1
            confused_label = detected_number if detected_number != "" else "<unreadable>"
            confused_map = number_record["confused_with"]
            confused_map[confused_label] = confused_map.get(confused_label, 0) + 1

        sample_latency = _read_sample_field(sample, "processing_time_ms", None)
        if sample_latency is None:
            recognition_log = _read_sample_field(sample, "recognition_log", None)
            if recognition_log is not None:
                sample_latency = _read_sample_field(recognition_log, "processing_time_ms", None)
        if sample_latency is not None:
            try:
                numeric_latency = float(sample_latency)
                if numeric_latency >= 0.0:
                    processing_times_ms.append(numeric_latency)
            except (TypeError, ValueError):
                pass

    verified_count = len(verified_entries)
    total_incorrect = verified_count - total_correct
    overall_accuracy = (
        round((total_correct / float(verified_count)) * 100.0, 2)
        if verified_count > 0
        else None
    )

    for split_record in split_totals.values():
        if split_record["total"] > 0:
            split_record["accuracy_percent"] = round(
                (split_record["correct"] / float(split_record["total"])) * 100.0, 2
            )

    for bucket_record in confidence_buckets.values():
        if bucket_record["total"] > 0:
            bucket_record["accuracy_percent"] = round(
                (bucket_record["correct"] / float(bucket_record["total"])) * 100.0, 2
            )

    for number_record in per_number_stats.values():
        if number_record["total"] > 0:
            number_record["error_rate_percent"] = round(
                (number_record["errors"] / float(number_record["total"])) * 100.0, 2
            )

    sorted_per_number_errors = dict(
        sorted(
            per_number_stats.items(),
            key=lambda item: (-item[1]["errors"], -item[1]["error_rate_percent"], item[0]),
        )
    )

    average_processing_time_ms = (
        round(sum(processing_times_ms) / float(len(processing_times_ms)), 2)
        if processing_times_ms
        else None
    )

    recommendation = _build_honest_recommendation(
        verified_samples=verified_count,
        overall_accuracy_percent=overall_accuracy,
        unseen_test_accuracy_percent=split_totals["test"]["accuracy_percent"],
        unseen_test_count=split_totals["test"]["total"],
        per_number_errors=sorted_per_number_errors,
    )

    return {
        "total_samples": total_samples,
        "verified_samples": verified_count,
        "unverified_samples_excluded": unverified_excluded,
        "correct_predictions": total_correct,
        "incorrect_predictions": total_incorrect,
        "overall_accuracy_percent": overall_accuracy,
        "split_metrics": split_totals,
        "average_processing_time_ms": average_processing_time_ms,
        "per_number_errors": sorted_per_number_errors,
        "confidence_buckets": confidence_buckets,
        "target_sample_count": DATASET_TARGET_VERIFIED_SAMPLES,
        "is_target_reached": verified_count >= DATASET_TARGET_VERIFIED_SAMPLES,
        "model_trained": False,
        "recommendation": recommendation,
    }
