"""A retrieval evaluation with separate tuning and evaluation cases."""
import argparse
import json
from pathlib import Path
from statistics import mean
from time import perf_counter

from personal_memory.embeddings import LocalE5
from personal_memory.retrieval import search


class LocalReranker:
    def __init__(self, directory):
        import numpy
        import onnxruntime
        from tokenizers import Tokenizer

        self.np = numpy
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = onnxruntime.InferenceSession(
            str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.inputs = {entry.name for entry in self.session.get_inputs()}

    def __call__(self, query, passages):
        tokens = self.tokenizer.encode_batch([(query, text) for text in passages])
        inputs = {
            "input_ids": [token.ids for token in tokens],
            "attention_mask": [token.attention_mask for token in tokens],
            "token_type_ids": [token.type_ids for token in tokens],
        }
        logits = self.session.run(None, {
            name: self.np.asarray(inputs[name], dtype=self.np.int64) for name in self.inputs
        })[0]
        if logits.shape != (len(passages), 1):
            raise ValueError(f"Expected one score per query and passage pair, got {logits.shape}")
        return logits[:, 0].tolist()


def retrieve(case, model, reranker, scope=False):
    known_scope = case.get("known_scope", {}) if scope else {}
    records = [{"id": key, "topic": case["topic"], "text": text, "subject": known_scope.get(key, "self"),
                "kind": "experience"} for key, text in case["memories"] if known_scope.get(key) != "expired"]
    query = case["query"]
    start = perf_counter()
    keyword = search(records, {"query": query, "strategy": "keyword", "limit": 3})
    keyword_time = perf_counter() - start
    start = perf_counter()
    hybrid = search(records, {"query": query, "strategy": "hybrid", "limit": 6}, model)
    hybrid_time = perf_counter() - start
    ranked = []
    start = perf_counter()
    if hybrid:
        scores = reranker(query, [row["text"] for row in hybrid])
        ranked = sorted(zip(scores, (row["id"] for row in hybrid)), reverse=True)
    rerank_time = hybrid_time + perf_counter() - start
    return {
        "keyword": [row["id"] for row in keyword],
        "hybrid": [row["id"] for row in hybrid[:3]],
        "rerank": ranked,
        "time": {"keyword": keyword_time, "hybrid": hybrid_time, "rerank": rerank_time},
    }


def retrieved(result, strategy, cutoff):
    if strategy == "rerank":
        return [key for score, key in result["rerank"] if score >= cutoff][:3]
    return result[strategy]


def choose_cutoff(development):
    scores = sorted({score for _, result in development for score, _ in result["rerank"]})
    cutoffs = [-float("inf"), *scores, float("inf")]

    def grade(cutoff):
        exact, extra = 0, 0
        for case, result in development:
            predicted = set(retrieved(result, "rerank", cutoff))
            expected = set(case["expected"])
            exact += predicted == expected
            extra += len(predicted - expected)
        return exact, -extra

    return max(cutoffs, key=grade)


def summarize(results, cutoff):
    for strategy in ("keyword", "hybrid", "rerank"):
        expected_total = hits = firstrank = positives = negatives = empty = exact = extras = 0
        for case, output in results:
            gold = set(case["expected"])
            actual = retrieved(output, strategy, cutoff)
            predicted = set(actual)
            if gold:
                positives += 1
                firstrank += bool(actual) and actual[0] in gold
                hits += gold <= predicted
                expected_total += len(gold)
            else:
                negatives += 1
                empty += not actual
            exact += predicted == gold
            extras += len(predicted - gold)
        ms = 1000 * mean(output["time"][strategy] for _, output in results)
        print(f"{strategy}: 首条正确 {firstrank}/{positives}, 找齐 {hits}/{positives} "
              f"（共 {expected_total} 条标准证据）, 正确查空 {empty}/{negatives}, "
              f"集合完全正确 {exact}/{len(results)}, 多取 {extras} 条, 平均 {ms:.1f} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("embedding_dir", type=Path)
    parser.add_argument("reranker_dir", type=Path)
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("recall_cases.json"))
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    model = LocalE5(args.embedding_dir)
    reranker = LocalReranker(args.reranker_dir)
    development = [(case, retrieve(case, model, reranker)) for case in cases if case["split"] == "dev"]
    cutoff = choose_cutoff(development)
    print(f"只用 {len(development)} 道调参题选择重排阈值 {cutoff:.4f}")
    evaluation = [(case, retrieve(case, model, reranker)) for case in cases if case["split"] == "eval"]
    for case, result in evaluation:
        print(case["id"], case["topic"], "期望:", case["expected"],
              "关键词:", result["keyword"], "混合:", result["hybrid"],
              "重排:", retrieved(result, "rerank", cutoff))
    summarize(evaluation, cutoff)
    scoped_development = [(case, retrieve(case, model, reranker, scope=True))
                          for case in cases if case["split"] == "dev"]
    scoped_cutoff = choose_cutoff(scoped_development)
    print(f"使用已知对象和时效标签，调参阈值 {scoped_cutoff:.4f}")
    scoped_evaluation = [(case, retrieve(case, model, reranker, scope=True))
                         for case in cases if case["split"] == "eval"]
    for case, result in scoped_evaluation:
        print(case["id"], case["topic"], "期望:", case["expected"],
              "关键词:", result["keyword"], "混合:", result["hybrid"],
              "重排:", retrieved(result, "rerank", scoped_cutoff))
    summarize(scoped_evaluation, scoped_cutoff)


if __name__ == "__main__":
    main()
