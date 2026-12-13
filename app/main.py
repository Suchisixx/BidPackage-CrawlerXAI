import argparse
import logging

from app.config import load_env_settings
from app.pipeline import TenderPipeline


def main() -> None:
    env = load_env_settings()
    logging.basicConfig(
        level=getattr(logging, env.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="ETC AI Tender Intelligence – South Edition (CLI)"
    )
    parser.add_argument(
        "--sources",
        nargs="*",
        default=None,
        help="Danh sách source_id cần quét (bỏ trống để quét tất cả nguồn enabled: true)",
    )
    parser.add_argument(
        "--max-articles",
        type=int,
        default=25,
        help="Số bài viết tối đa mỗi nguồn",
    )
    parser.add_argument(
        "--use-ai",
        action="store_true",
        help="Bật Gemini AI (mặc định chỉ dùng bộ quy tắc)",
    )
    args = parser.parse_args()

    pipeline = TenderPipeline(progress_cb=print)
    summary, _ = pipeline.run(
        source_ids=args.sources,
        max_articles_per_source=args.max_articles,
        use_ai=args.use_ai,
    )
    print("\n=== TỔNG KẾT PHIÊN QUÉT ===")
    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
