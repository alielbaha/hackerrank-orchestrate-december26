"""Publish complete CSV and evidence receipts from the agent's solve API."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from observation_cache import digest
from production.provider import live_provider
from production.luna import credential
from production.usage import usage_report


def request_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    ids = [row.get("case_id") for row in rows]
    if not ids or not all(ids) or len(set(ids)) != len(ids):
        raise ValueError("Requests must contain unique nonempty case IDs")
    return rows


def publish(rows, solve, dataset, output, evaluation, provider, *, workers=1, rates=None):
    from main import compact_json, write_plan_rows

    if output.resolve().is_relative_to(dataset.resolve()) or evaluation.resolve().is_relative_to(dataset.resolve()):
        raise ValueError("Run artifacts must be outside the source dataset")
    output.parent.mkdir(parents=True, exist_ok=True)
    evaluation.mkdir(parents=True, exist_ok=True)
    trace_path = evaluation / "trace.jsonl"
    usage_path = evaluation / "usage_report.md"
    manifest_path = evaluation / "run.json"
    requests = [row["case_id"] for row in rows]
    if output.resolve() in {path.resolve() for path in (trace_path, usage_path, manifest_path)}:
        raise ValueError("CSV and evidence artifacts need separate paths")

    def execute(row):
        return solve(row, dataset, evidence_provider=provider)

    with TemporaryDirectory(dir=output.parent) as csv_dir, TemporaryDirectory(dir=evaluation) as trace_dir:
        csv_temp = Path(csv_dir) / "output.csv"
        trace_temp = Path(trace_dir) / "trace.jsonl"
        usage_temp = Path(trace_dir) / "usage_report.md"
        manifest_temp = Path(trace_dir) / "run.json"
        with (ThreadPoolExecutor(max_workers=workers) as pool,
              trace_temp.open("w", encoding="utf-8", newline="\n") as trace,
              csv_temp.open("w", encoding="utf-8", newline="") as output_file):
            events = []

            def plans():
                for case_id, (plan, steps) in zip(requests, pool.map(execute, rows), strict=True):
                    if plan["case_id"] != case_id:
                        raise ValueError("solve returned a plan for the wrong request")
                    for step in steps:
                        trace.write(compact_json(step) + "\n")
                        if step["step"] == "model_call":
                            events.append(step)
                    yield plan

            write_plan_rows(output_file, plans())
        csv_hash = digest(csv_temp)
        usage_temp.write_text(usage_report(events, len(rows), csv_hash, rates), encoding="utf-8", newline="\n")
        manifest_temp.write_text(compact_json({"case_ids": requests, "output_sha256": csv_hash,
                                             "trace_sha256": digest(trace_temp),
                                             "usage_sha256": digest(usage_temp)}) + "\n",
                                 encoding="utf-8", newline="\n")
        csv_temp.replace(output)
        trace_temp.replace(trace_path)
        usage_temp.replace(usage_path)
        manifest_temp.replace(manifest_path)


def cli(solve, dataset_default):
    root = dataset_default.parent
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=dataset_default)
    parser.add_argument("--requests", type=Path, help="Override the scored request CSV for development")
    parser.add_argument("--output", type=Path, default=root / "output.csv")
    parser.add_argument("--evaluation", type=Path, default=Path(__file__).resolve().parents[1] / "evaluation")
    parser.add_argument("--workers", type=int, default=int(os.getenv("ORCHESTRATE_WORKERS", "4")))
    parser.add_argument("--profile", choices=("hybrid", "gemini"), default="hybrid")
    parser.add_argument("--rates", type=Path, help="Optional JSON mapping model to [input, audio input, output] USD/M")
    args = parser.parse_args()
    configuration = args.dataset.resolve().parent
    gemini_key = credential("GEMINI_API_KEY", configuration)
    openai_key = credential("OPENAI_API_KEY", configuration) if args.profile == "hybrid" else None
    if not gemini_key or args.profile == "hybrid" and not openai_key:
        parser.error("Configure GEMINI_API_KEY and, for the hybrid profile, OPENAI_API_KEY.")
    if args.workers < 1:
        parser.error("--workers must be positive.")
    rows = request_rows(args.requests or args.dataset / "marketing_requests.csv")
    rates = json.loads(args.rates.read_bytes()) if args.rates else None
    provider = live_provider(batch=args.workers > 1, profile=args.profile, root=configuration,
                             api_key=gemini_key, openai_key=openai_key)
    publish(rows, solve, args.dataset, args.output, args.evaluation, provider, workers=args.workers, rates=rates)
    print(f"Wrote {len(rows)} campaign plans to {args.output}")
