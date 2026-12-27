import csv
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.ai.rule_extractor import RuleBasedExtractor
from app.config import load_keywords_config
from app.crawler.prefilter import should_process_article
from app.models.tender import RawArticle
from app.validator.business_rules import evaluate_business_rules


def evaluate_dataset(
    csv_path: Path | None = None,
) -> dict[str, object]:
    """Chạy prefilter -> RuleBasedExtractor -> business_rules trên bộ mẫu gán nhãn."""
    path = csv_path or (ROOT_DIR / "tests" / "data" / "labeled_samples.csv")
    kw_cfg = load_keywords_config()
    extractor = RuleBasedExtractor(kw_cfg)

    tp = fp = fn = tn = 0
    errors: list[dict[str, str]] = []

    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=1):
            title = (row["title"] or "").strip()
            expected = (row["label"] or "").strip().upper() == "RELEVANT"
            note = (row.get("note") or "").strip()

            # Giả lập nguồn đấu thầu đã có hạn nộp để kiểm tra đúng khả năng phân loại ngành/tư vấn
            art = RawArticle(
                source_id="SRC_NAT_MSC",
                source_name="Mua sắm công",
                priority=1,
                region="TP.HCM",
                title=title,
                url=f"https://example.com/{idx}",
                html_text=f"{title}. Thời hạn nộp hồ sơ thầu trước 30/12/2026 14:00.",
                closing_date="2026-12-30T14:00:00",
                locations=["TP.HCM"],
            )

            pf = should_process_article(
                art.title,
                art.html_text,
                kw_cfg,
                skip_tender_signal=True,
            )
            if not pf.passed:
                predicted = False
                reason = f"PreFilter: {pf.reason}"
            else:
                ai_res = extractor.extract(art)
                outcome = evaluate_business_rules(
                    ai_res, source_region="TP.HCM", raw_text=art.html_text
                )
                predicted = outcome.approval_decision in ("DUYỆT", "XEM XÉT")
                reason = (
                    f"Decision={outcome.approval_decision}, Score={ai_res.relevance_score}, "
                    f"Excl={outcome.exclusion_reason or ''}"
                )

            if expected and predicted:
                tp += 1
            elif not expected and predicted:
                fp += 1
                errors.append(
                    {"type": "FP", "title": title, "note": note, "reason": reason}
                )
            elif expected and not predicted:
                fn += 1
                errors.append(
                    {"type": "FN", "title": title, "note": note, "reason": reason}
                )
            else:
                tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )

    return {
        "total": tp + fp + fn + tn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "errors": errors,
    }


def main() -> None:
    metrics = evaluate_dataset()
    print("=== KẾT QUẢ ĐÁNH GIÁ TRÊN BỘ MẪU CHUẨN ===")
    print(
        f"Tổng mẫu: {metrics['total']} | "
        f"TP={metrics['tp']} FP={metrics['fp']} FN={metrics['fn']} TN={metrics['tn']}"
    )
    print(
        f"Precision: {metrics['precision']:.4f} | "
        f"Recall: {metrics['recall']:.4f} | "
        f"F1: {metrics['f1']:.4f}"
    )
    errs = metrics["errors"]
    if errs:
        print("\nCác mẫu dự đoán sai:")
        for e in errs:
            print(f"  [{e['type']}] {e['title']} ({e['note']}) -> {e['reason']}")
    else:
        print("\nKhông có mẫu dự đoán sai.")


if __name__ == "__main__":
    main()
