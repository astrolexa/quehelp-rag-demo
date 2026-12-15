"""在本機把知識庫切塊、轉成向量，寫入 Neon（pgvector）。線上版只做查詢。

用法：
    pip install -r web/scripts/requirements.txt
    set GEMINI_API_KEY=...   # 或寫在 web/.env
    set DATABASE_URL=...
    python web/scripts/build_index.py
"""
import os
import re
import sys
import time
from pathlib import Path

import psycopg
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parents[2]
KB_DIR = ROOT / "backend" / "knowledge_base"
EMBED_MODEL = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")
EMBED_DIM = 768
CHUNK_CHARS = 500
OVERLAP = 80


def load_env():
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def read_file(path: Path) -> str:
    if path.suffix == ".md":
        return path.read_text(encoding="utf-8")
    if path.suffix == ".pdf":
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    if path.suffix == ".docx":
        import docx
        d = docx.Document(path)
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            parts += [" | ".join(c.text for c in row.cells) for row in t.rows]
        return "\n".join(parts)
    return ""


def split(text: str) -> list[str]:
    """先依 Markdown 標題分段，段落過長再以固定字數＋重疊切開。"""
    sections = [s.strip() for s in re.split(r"\n(?=#{1,3} )", text) if s.strip()]
    chunks = []
    for sec in sections:
        if len(sec) <= CHUNK_CHARS:
            chunks.append(sec)
            continue
        start = 0
        while start < len(sec):
            chunks.append(sec[start:start + CHUNK_CHARS])
            start += CHUNK_CHARS - OVERLAP
    return chunks


def main():
    load_env()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    rows = []
    for path in sorted(KB_DIR.iterdir()):
        for chunk in split(read_file(path)):
            rows.append((path.name, chunk))
    print(f"{len(rows)} chunks from {KB_DIR}")

    vectors = []
    for i in range(0, len(rows), 20):
        batch = rows[i:i + 20]
        res = client.models.embed_content(
            model=EMBED_MODEL,
            contents=[c for _, c in batch],
            config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT", output_dimensionality=EMBED_DIM),
        )
        vectors += [e.values for e in res.embeddings]
        time.sleep(1)

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute(f"CREATE TABLE IF NOT EXISTS kb_chunks (id serial PRIMARY KEY, source text NOT NULL, "
                    f"content text NOT NULL, embedding vector({EMBED_DIM}) NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS api_usage (bucket text PRIMARY KEY, n int NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS answer_cache (qhash text PRIMARY KEY, answer text NOT NULL, "
                    "sources jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now())")
        cur.execute("CREATE TABLE IF NOT EXISTS api_state (key text PRIMARY KEY, until timestamptz NOT NULL)")
        cur.execute("TRUNCATE kb_chunks")
        cur.execute("TRUNCATE answer_cache")  # 知識庫更新後，舊答案作廢
        for (src, content), vec in zip(rows, vectors):
            cur.execute("INSERT INTO kb_chunks (source, content, embedding) VALUES (%s, %s, %s::vector)",
                        (src, content, "[" + ",".join(f"{v:.6f}" for v in vec) + "]"))
        conn.commit()
    print(f"indexed {len(rows)} chunks into Neon")


if __name__ == "__main__":
    sys.exit(main())
