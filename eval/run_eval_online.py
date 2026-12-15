"""
Run eval/questions.jsonl against the deployed web version (web/api/chat.py).

Checks, for each question:
  retrieval - the expected source document is among the retrieved chunks (top 4)
  answer    - the answer contains one of the expected keywords

Usage (from the repo root):
  QH_ACCESS_CODE=... python eval/run_eval_online.py [--url https://quehelp-rag-demo.vercel.app]
The access code can also be read from web/.env (DEMO_ACCESS_CODE).
Requests are spaced out to stay under the per-IP rate limit.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def access_code():
    code = os.environ.get("QH_ACCESS_CODE")
    env_path = os.path.join(ROOT, "web", ".env")
    if not code and os.path.exists(env_path):
        for line in open(env_path, encoding="utf-8"):
            if line.startswith("DEMO_ACCESS_CODE="):
                code = line.split("=", 1)[1].strip()
    if not code:
        sys.exit("set QH_ACCESS_CODE or DEMO_ACCESS_CODE in web/.env")
    return code


def normalize(text):
    return re.sub(r"[\s,]", "", text)


def ask(url, code, question):
    req = urllib.request.Request(
        url.rstrip("/") + "/api/chat",
        data=json.dumps({"message": question}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Access-Code": code},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')}"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="https://quehelp-rag-demo.vercel.app")
    parser.add_argument("--delay", type=float, default=11, help="seconds between requests")
    args = parser.parse_args()

    code = access_code()
    with open(os.path.join(ROOT, "eval", "questions.jsonl"), encoding="utf-8") as f:
        questions = [json.loads(line) for line in f if line.strip()]

    hits = correct = 0
    failures = []
    for i, q in enumerate(questions):
        if i:
            time.sleep(args.delay)
        res = ask(args.url, code, q["question"])
        if "error" in res:
            failures.append((q["question"], res["error"]))
            continue
        sources = [s["source"] for s in res.get("sources", [])]
        hit = q["source"] in sources
        ok = any(normalize(k) in normalize(res["answer"]) for k in q["answer_keywords"])
        hits += hit
        correct += ok
        if not ok:
            failures.append((q["question"], res["answer"].replace("\n", " ")[:120]))
        print(f"{i + 1:2d} {'O' if hit else 'X'} {'O' if ok else 'X'} {q['question']}")

    n = len(questions)
    print(f"\nretrieval hit (top 4 chunks): {hits}/{n} = {hits / n:.0%}")
    print(f"answer contains key fact:     {correct}/{n} = {correct / n:.0%}")
    for question, answer in failures:
        print(f"  - {question}\n    {answer}")


if __name__ == "__main__":
    main()
