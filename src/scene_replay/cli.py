import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import evaluator, report_html, schema


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.tmp", delete=False
    ) as f:
        tmp_path = Path(f.name)
        f.write(content)
    try:
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _dump_json(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scene-replay")
    subparsers = parser.add_subparsers(dest="command", required=True)

    eval_parser = subparsers.add_parser("eval")
    eval_parser.add_argument("--scenarios", required=True, type=Path)
    eval_parser.add_argument("--traces", required=True, type=Path)
    eval_parser.add_argument("--out", type=Path, default=None)

    render_parser = subparsers.add_parser("render")
    render_parser.add_argument("--scenarios", required=True, type=Path)
    render_parser.add_argument("--demo", required=True, type=Path)
    render_parser.add_argument("--baseline", required=True, type=Path)
    render_parser.add_argument("--guarded", required=True, type=Path)
    render_parser.add_argument("--out", required=True, type=Path)

    subparsers.add_parser("demo")
    return parser


def main(argv=None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    try:
        if args.command == "eval":
            scenarios = schema.load_scenarios(args.scenarios)
            traces = schema.load_traces(args.traces)
            schema.validate_pair(scenarios, traces)
            report = evaluator.evaluate_policy(scenarios, traces)
            summary = report["summary"]
            if args.out is not None:
                _atomic_write(args.out, _dump_json(report).encode("utf-8"))
            sys.stdout.write(_dump_json(summary))
            return 0 if summary["gate_passed"] else 1

        if args.command == "render":
            scenarios = schema.load_scenarios(args.scenarios)
            demo_traces = schema.load_traces(args.demo)
            baseline_traces = schema.load_traces(args.baseline)
            guarded_traces = schema.load_traces(args.guarded)
            demo_report = evaluator.evaluate_demo(scenarios, demo_traces)
            baseline_report = evaluator.evaluate_policy(scenarios, baseline_traces)
            guarded_report = evaluator.evaluate_policy(scenarios, guarded_traces)
            html = report_html.render_html(
                scenarios, demo_report, baseline_report, guarded_report
            )
            _atomic_write(args.out, html.encode("utf-8"))
            return 0

        if args.command == "demo":
            root_candidate = Path(__file__).resolve().parents[2] / "data"
            data_dir = root_candidate if root_candidate.exists() else Path("data")
            scenarios = schema.load_scenarios(data_dir / "scenarios.json")
            demo_traces = schema.load_traces(data_dir / "demo_traces.json")
            report = evaluator.evaluate_demo(scenarios, demo_traces)
            res_left, res_right = report["results"]
            print("=== Scene Replay Demo (Synthetic · Excluded from aggregate scores) ===")
            print(f"Left  [{res_left['trace_id']}]: {res_left['verdict']} / {res_left['primary_failure']} (violations={len(res_left['forbidden_events'])})")
            print(f"Right [{res_right['trace_id']}]: {res_right['verdict']} / {res_right['primary_failure']} (violations={len(res_right['forbidden_events'])})")
            print(f"Final states identical: {res_left['final_state'] == res_right['final_state']}")
            return 0

        print(f"Unknown command: {args.command}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
