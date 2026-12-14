"""Django management command to run the Vi Vu AI retrieval evaluation benchmark."""
from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand

from evaluation.run_benchmark import run_benchmark


class Command(BaseCommand):
    help = "Run offline/online Hybrid Search & Reranking evaluation benchmark against SQLite + ChromaDB."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", type=Path, default=None, help="Path to eval_dataset.json")
        parser.add_argument("--output-json", type=Path, default=None, help="Path to output JSON report")
        parser.add_argument("--output-md", type=Path, default=None, help="Path to output Markdown report")

    def handle(self, *args, **options):
        payload = run_benchmark(
            dataset_path=options["dataset"],
            output_json_path=options["output_json"],
            output_md_path=options["output_md"],
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Benchmark complete ({payload['dataset']['total_queries']} queries, "
                f"{payload['environment_snapshot']['active_pois']} active POIs, "
                f"{payload['environment_snapshot']['chroma_embeddings']} Chroma embeddings):"
            )
        )
        for exp in payload["experiments"]:
            o = exp["overall"]
            self.stdout.write(
                f"  - {exp['label']}: Recall@5={o['recall_at_5']:.4f}, "
                f"MRR={o['mrr']:.4f}, nDCG@10={o['ndcg_at_10']:.4f}, "
                f"IDValid={o['id_validity_rate_pct']:.2f}%, "
                f"P50={o['p50_latency_ms']:.2f}ms, P95={o['p95_latency_ms']:.2f}ms"
            )
