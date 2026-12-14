"""
Evaluate the RAG pipeline on eval/questions.jsonl.

Retrieval: for each chunk size, build an in-memory index and measure
  Hit@k  - the expected source document appears in the top-k retrieved chunks
  MRR    - mean reciprocal rank of the first chunk from the expected source
Answer (--answer): run the full query engine and check that the answer contains
one of the expected keywords (numbers, deadlines), the facts customers rely on.

Usage (from the repo root, with Ollama running or an API key in backend/.env):
  python eval/run_eval.py                       # retrieval only
  python eval/run_eval.py --answer --chunk 256  # also grade answers
"""
import argparse
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from llama_index.core import Settings, VectorStoreIndex  # noqa: E402
from llama_index.core.node_parser import SentenceSplitter  # noqa: E402

import rag  # noqa: E402


def load_questions(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def normalize(text):
    """Ignore spacing and thousands separators so '1,500' matches '1500'."""
    return re.sub(r"[\s,]", "", text)


def build_index(documents, chunk_size):
    splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=chunk_size // 8)
    nodes = splitter.get_nodes_from_documents(documents)
    return VectorStoreIndex(nodes), len(nodes)


def eval_retrieval(index, questions, top_k):
    retriever = index.as_retriever(similarity_top_k=top_k)
    hits, rr, misses = 0, 0.0, []
    for q in questions:
        sources = [n.node.metadata.get("source") for n in retriever.retrieve(q["question"])]
        if q["source"] in sources:
            hits += 1
            rr += 1 / (sources.index(q["source"]) + 1)
        else:
            misses.append((q["question"], sources))
    n = len(questions)
    return hits / n, rr / n, misses


def eval_answers(index, questions, top_k):
    engine = index.as_query_engine(similarity_top_k=top_k)
    correct, failures = 0, []
    for q in questions:
        answer = str(engine.query(q["question"]))
        if any(normalize(k) in normalize(answer) for k in q["answer_keywords"]):
            correct += 1
        else:
            failures.append((q["question"], answer.strip().replace("\n", " ")[:120]))
    return correct / len(questions), failures


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunks", default="128,256,512,1024", help="chunk sizes to compare")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--answer", action="store_true", help="also grade generated answers")
    parser.add_argument("--chunk", type=int, default=256, help="chunk size used for --answer")
    args = parser.parse_args()

    rag.configure_models()
    print(f"LLM: {getattr(Settings.llm, 'model', Settings.llm)}  "
          f"Embedding: {getattr(Settings.embed_model, 'model_name', Settings.embed_model)}")
    questions = load_questions(os.path.join(ROOT, "eval", "questions.jsonl"))
    documents = rag.load_documents(rag.DATA_DIR)
    print(f"{len(questions)} questions, {len(documents)} source documents, top_k={args.top_k}\n")

    print("| chunk size | chunks | Hit@k | MRR |")
    print("|---|---|---|---|")
    all_misses = {}
    for size in [int(s) for s in args.chunks.split(",")]:
        index, n_nodes = build_index(documents, size)
        hit, mrr, misses = eval_retrieval(index, questions, args.top_k)
        all_misses[size] = misses
        print(f"| {size} | {n_nodes} | {hit:.0%} | {mrr:.2f} |")

    for size, misses in all_misses.items():
        for question, got in misses:
            print(f"  miss @ {size}: {question} -> {got}")

    if args.answer:
        index, _ = build_index(documents, args.chunk)
        start = time.time()
        acc, failures = eval_answers(index, questions, args.top_k)
        print(f"\nAnswer accuracy (chunk {args.chunk}): {acc:.0%}  ({time.time() - start:.0f}s)")
        for question, answer in failures:
            print(f"  wrong: {question} -> {answer}")


if __name__ == "__main__":
    main()
