"""Measure candidate loading and warm local vector queries on synthetic data."""
import argparse
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from personal_memory.embeddings import LocalE5
from personal_memory.retrieval import search
from personal_memory.store import Store


OWNER = {"user": "sample", "app": "notes", "role": "owner"}
CLIENTS = {"benchmark": OWNER}


def populate(store, total):
    for number in range(total):
        is_relevant = number == 0
        draft = {
            "source_id": str(number), "topic": "演示准备" if is_relevant else f"日常事务{number}",
            "subject": "self", "kind": "time" if is_relevant else "experience",
            "text": ("上次现场无网，我用电脑里预存的样例完成展示。" if is_relevant
                     else f"例行工作结束后更新条目 {number}，用于每周归档。"),
            "occurred_on": "2026-12-08",
        }
        store.create(draft, OWNER)


def measure(run, iterations=12):
    timings = []
    for _ in range(iterations):
        start = perf_counter()
        loaded, result = run()
        timings.append(1000 * (perf_counter() - start))
        if not result or result[0]["source_id"] != "0":
            raise RuntimeError("Seeded relevant record was not ranked first")
    return loaded, median(timings)


def compare(store, query, strategy, model=None):
    request = {"query": query, "strategy": strategy, "limit": 6}

    def before():
        rows = store.list(OWNER, active=True)
        return len(rows), search(rows, request, model)

    def after():
        rows, scores = store.indexed_records(OWNER, None, query, (), 6, strategy, 0.87)
        return len(rows), search(rows, request, model, vector_scores=scores)

    # Warm both paths before measuring.
    before()
    after()
    old_rows, old_time = measure(before)
    new_rows, new_time = measure(after)
    print(f"{strategy}: 原文读入 {old_rows} → {new_rows} 条；查询中位数 {old_time:.2f} → {new_time:.2f} 毫秒")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=3000)
    parser.add_argument("--embedding-dir", type=Path)
    args = parser.parse_args()
    if args.rows < 1:
        parser.error("rows must be positive")
    with TemporaryDirectory() as work:
        store = Store(Path(work) / "keywords.sqlite3", CLIENTS)
        populate(store, args.rows)
        compare(store, "演示准备时怎么用预存样例？", "keyword")
        if args.embedding_dir:
            model = LocalE5(args.embedding_dir)
            database = Path(work) / "semantic.sqlite3"
            store = Store(database, CLIENTS, model)
            populate(store, 48)
            # Startup should reuse the saved vectors; the runtime test covers the encoding count.
            store = Store(database, CLIENTS, model)
            compare(store, "展示期间连不上网有什么备用方案？", "semantic", model)


if __name__ == "__main__":
    main()
