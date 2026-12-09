"""20 题标准评估基准命令行入口。

用法（仓库根目录）：
    python eval/run_eval.py            # 使用 DeepSeek 真实在线实测（需配置 API Key）
    python eval/run_eval.py --mock     # 离线评估引擎自检（不调用大模型，可无 Key 复现）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for path in (str(BACKEND_DIR), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.services.eval_service import (  # noqa: E402
    ScriptedOfflineLLM,
    default_questions_path,
    default_results_dir,
    load_questions,
    run_benchmark,
)
from app.services.llm_client import (  # noqa: E402
    LLMNotConfiguredError,
    get_llm_client,
)


def _percent(value: float) -> str:
    return f"{float(value) * 100:5.1f}%"


def _print_summary(report: dict, results_dir: Path) -> None:
    metrics = report["metrics"]
    counts = report["counts"]
    mode = "离线 Mock 自检" if report.get("mode") == "offline_mock" else "DeepSeek 在线实测"
    print("")
    print("=" * 66)
    print("智能投研问答助手 · 20 题标准评估基准")
    print("=" * 66)
    print(f"评估模式        : {mode}")
    print(f"生成时间        : {report['generated_at']}")
    print(f"报告文件        : {results_dir / 'latest_report.json'}")
    print("-" * 66)
    print(f"常规题答案准确率 : {_percent(metrics['normal_answer_accuracy'])}  "
          f"({counts['normal_answer_correct']}/{counts['normal_total']})")
    print(f"常规题引用命中率 : {_percent(metrics['citation_hit_rate'])}  "
          f"({counts['normal_citation_hits']}/{counts['normal_total']})")
    print(f"陷阱题拒答拦截率 : {_percent(metrics['trap_refusal_rate'])}  "
          f"({counts['trap_refused']}/{counts['trap_total']})")
    print(f"整体拒答判定准确率: {_percent(metrics['refusal_accuracy'])}  "
          f"(TP={counts['true_positive']}, FP={counts['false_positive']}, "
          f"TN={counts['true_negative']}, FN={counts['false_negative']})")
    print(f"拒答精确率       : {_percent(metrics['refusal_precision'])}")
    print(f"全集综合准确率   : {_percent(metrics['overall_accuracy'])}")
    print("-" * 66)
    for info in report.get("trap_breakdown", {}).values():
        print(f"  · {info['label']}：{info['refused']}/{info['total']} "
              f"（拒答类型匹配 {info['reject_type_matched']}）")
    print("=" * 66)
    print(f"复现命令：{report['reproduce_command']}")
    print("")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="运行 20 题标准评估基准并生成 latest_report.json / latest_report.md"
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="离线评估引擎自检：不调用 DeepSeek，仅验证判分公式与报告结构（不代表在线效果）",
    )
    parser.add_argument("--questions", type=str, default=None, help="题库 JSON 路径")
    parser.add_argument("--results-dir", type=str, default=None, help="报告输出目录")
    args = parser.parse_args()

    questions_path = args.questions or default_questions_path()
    results_dir = Path(args.results_dir) if args.results_dir else default_results_dir()
    try:
        questions = load_questions(questions_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERROR] {exc}")
        return 1

    mode = "offline_mock" if args.mock else "live"
    if args.mock:
        client = ScriptedOfflineLLM(questions)
        print("[INFO] 当前为离线 Mock 自检模式：仅验证评估引擎与报告结构，"
              "不代表真实 DeepSeek 问答效果。")
    else:
        client = get_llm_client()
        print("[INFO] 正在调用 DeepSeek 进行 20 题在线实测，请稍候……")

    try:
        report = run_benchmark(
            llm_client=client,
            questions=questions,
            questions_path=questions_path,
            results_dir=results_dir,
            persist=True,
            mode=mode,
        )
    except LLMNotConfiguredError as exc:
        print(f"[ERROR] {exc}")
        print("[HINT] 未配置 DEEPSEEK_API_KEY 时，可先执行：")
        print("       python eval/run_eval.py --mock")
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI 需要友好输出
        print(f"[ERROR] 评估运行失败：{type(exc).__name__}: {exc}")
        return 1

    _print_summary(report, results_dir)
    print(f"Markdown 报告：{results_dir / 'latest_report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
