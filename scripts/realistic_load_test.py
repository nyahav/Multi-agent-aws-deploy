#!/usr/bin/env python3
"""Realistic traffic simulation for the FastAPI service.

This generates a small but realistic mix of health checks, readiness probes,
user questions, and metrics scrapes so Prometheus/Grafana show meaningful
request-rate and latency changes.
"""

from __future__ import annotations

import json
import os
import random
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Dict, List

import requests

BASE_URL = os.getenv("BASE_URL", "http://localhost:8080")
DURATION_SECONDS = int(os.getenv("DURATION_SECONDS", "90"))
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "8"))

QUESTIONS: List[str] = [
    "What are the fees for trading on Example Trade?",
    "How can I open an investment account?",
    "What is the difference between a regular account and a trading account?",
    "Can you explain risk levels for stock investing?",
    "What are the market hours for the Tel Aviv stock exchange?",
    "How do I buy and sell shares in the platform?",
    "What is the best strategy for a beginner investor?",
    "Can you tell me about portfolio diversification?",
    "How do I transfer funds into my trading account?",
    "What is the spread and how does it affect my trades?",
]


def call_health() -> tuple[int, float]:
    start = time.perf_counter()
    r = requests.get(f"{BASE_URL}/health", timeout=5)
    return r.status_code, time.perf_counter() - start


def call_ready() -> tuple[int, float]:
    start = time.perf_counter()
    r = requests.get(f"{BASE_URL}/ready", timeout=5)
    return r.status_code, time.perf_counter() - start


def call_metrics() -> tuple[int, float]:
    start = time.perf_counter()
    r = requests.get(f"{BASE_URL}/metrics", timeout=5)
    return r.status_code, time.perf_counter() - start


def call_ask() -> tuple[int, float]:
    question = random.choice(QUESTIONS)
    start = time.perf_counter()
    r = requests.post(
        f"{BASE_URL}/ask",
        json={"question": question},
        timeout=10,
    )
    return r.status_code, time.perf_counter() - start


def one_iteration() -> Dict[str, float]:
    choice = random.choices(
        population=["health", "ready", "metrics", "ask"],
        weights=[40, 30, 15, 15],
        k=1,
    )[0]

    if choice == "health":
        code, latency = call_health()
    elif choice == "ready":
        code, latency = call_ready()
    elif choice == "metrics":
        code, latency = call_metrics()
    else:
        code, latency = call_ask()

    return {"status_code": code, "latency": latency}


def worker(results: List[Dict[str, float]], stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        results.append(one_iteration())
        time.sleep(random.uniform(0.15, 0.8))


def main() -> None:
    print(f"Starting realistic load test against {BASE_URL} for {DURATION_SECONDS}s with {MAX_WORKERS} workers")
    results: List[Dict[str, float]] = []
    stop_event = threading.Event()
    futures = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        for _ in range(MAX_WORKERS):
            futures.append(pool.submit(worker, results, stop_event))

        deadline = time.time() + DURATION_SECONDS
        while time.time() < deadline:
            time.sleep(1)

        stop_event.set()

    # Wait for workers to exit cleanly
    for future in futures:
        future.result(timeout=10)

    total_requests = len(results)
    mean_latency = statistics.fmean(r["latency"] for r in results) if results else 0.0
    p95_latency = statistics.quantiles([r["latency"] for r in results], n=100)[94] if len(results) >= 20 else max((r["latency"] for r in results), default=0.0)
    status_codes = {}
    for r in results:
        code = r["status_code"]
        status_codes[code] = status_codes.get(code, 0) + 1

    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "base_url": BASE_URL,
        "duration_seconds": DURATION_SECONDS,
        "max_workers": MAX_WORKERS,
        "total_requests": total_requests,
        "mean_latency_seconds": round(mean_latency, 4),
        "p95_latency_seconds": round(p95_latency, 4),
        "status_codes": dict(sorted(status_codes.items())),
    }

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
