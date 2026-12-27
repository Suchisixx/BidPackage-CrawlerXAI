from scripts.evaluate import evaluate_dataset


def test_evaluation_meets_precision_and_recall_thresholds():
    metrics = evaluate_dataset()
    assert metrics["total"] >= 60
    assert metrics["precision"] >= 0.85, (
        f"Precision quá thấp: {metrics['precision']:.4f}, lỗi: {metrics['errors']}"
    )
    assert metrics["recall"] >= 0.85, (
        f"Recall quá thấp: {metrics['recall']:.4f}, lỗi: {metrics['errors']}"
    )
