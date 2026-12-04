"""Small RAG over docs/policies/*.md: top-3 chunks, embeddings when sentence-transformers is installed, else keywords."""
import math
import re
from pathlib import Path

from ai import guard, llm
from engine.errors import AIError

POLICY_DIR = Path(__file__).resolve().parent.parent / "docs" / "policies"
MODEL_NAME = "all-MiniLM-L6-v2"
TOP_K = 3
STOP = set("a an the is are was were be to of in on at for and or what how when why does do did it its this that with by "
           "as if from i my me we our you your can should must will than then".split())

_cache = {"chunks": None, "emb": None, "model": None}


def _stem(word: str) -> str:
    """Crude suffix strip so escalate / escalates / escalation all match."""
    for tail in ("ations", "ation", "ates", "ate", "ing", "ed", "es", "s", "e"):
        if word.endswith(tail) and len(word) - len(tail) >= 4:
            return word[: -len(tail)]
    return word


def _tokens(text: str) -> list:
    """Lower-case word stems; 'geo-fence' becomes 'geo' and 'fence'; stop words dropped."""
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def load_chunks() -> list:
    """Every '## heading' section of every policy file: {file, title, text}."""
    if _cache["chunks"] is None:
        chunks = []
        for path in sorted(POLICY_DIR.glob("*.md")):
            title, parts = path.stem, re.split(r"(?m)^## ", path.read_text(encoding="utf-8"))
            head = parts[0].lstrip("# ").splitlines()[0].strip() if parts[0].strip() else title
            for part in parts[1:]:
                lines = part.strip().splitlines()
                chunks.append({"file": f"docs/policies/{path.name}", "title": f"{head} - {lines[0].strip()}",
                               "text": f"{head}. {lines[0].strip()}\n" + "\n".join(lines[1:]).strip()})
        _cache["chunks"] = chunks
    return _cache["chunks"]


def embeddings_available() -> bool:
    """True when sentence-transformers can be imported (it is optional, see requirements-ai.txt)."""
    try:
        import sentence_transformers  # noqa: F401
        return True
    except ImportError:
        return False


def _embed_search(question: str, chunks: list) -> list:
    import numpy as np
    from sentence_transformers import SentenceTransformer
    if _cache["model"] is None:
        _cache["model"] = SentenceTransformer(MODEL_NAME)
        _cache["emb"] = _cache["model"].encode([c["text"] for c in chunks], normalize_embeddings=True)
    q = _cache["model"].encode([question], normalize_embeddings=True)[0]
    scores = np.asarray(_cache["emb"]) @ q
    return [float(s) for s in scores]


def _keyword_search(question: str, chunks: list) -> list:
    """TF-IDF style overlap of stems between the question and each chunk."""
    docs = [_tokens(c["text"] + " " + c["title"]) for c in chunks]
    df = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    q = set(_tokens(question))
    return [sum(math.log(1 + len(docs) / df[t]) * (1 + math.log(d.count(t))) for t in q if t in df and t in d)
            for d in docs]


def search(question: str, k: int = TOP_K) -> list:
    """Top-k chunks {file, title, text, score, method}; method is 'embeddings' or 'keywords'."""
    chunks = load_chunks()
    if not chunks:
        raise AIError("No policy files found in docs/policies")
    method = "keywords"
    scores = None
    if embeddings_available():
        try:
            scores, method = _embed_search(question, chunks), "embeddings"
        except (OSError, RuntimeError, ValueError):     # model download blocked, offline, etc.
            scores = None
    if scores is None:
        scores = _keyword_search(question, chunks)
    order = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:k]
    return [dict(chunks[i], score=round(scores[i], 3), method=method) for i in order]


def _prompt(question: str, hits: list) -> str:
    sources = "\n\n".join(f"[{h['file']}]\n{h['text']}" for h in hits)
    return ("Answer the question using ONLY the policy text below. Be short (1 to 3 sentences). "
            "Finish with the file you used in brackets, for example [docs/policies/geofence.md]. "
            "If the text does not answer the question, say so.\n\n"
            f"POLICY TEXT:\n{sources}\n\nQUESTION: {question}")


def answer(question: str) -> dict:
    """Answer a rule question from the top-3 chunks. Returns {answer, source, files, method}; source cites the top file.

    If the LLM is unavailable or adds a number that is not in the policy text, the best chunk is shown as it is.
    """
    hits = search(question)
    source = f"rag:{hits[0]['file']}"
    try:
        text = llm.complete(_prompt(question, hits), "You answer questions about a sales-force rule book.")
        allowed = guard.numbers_in_text(" ".join(h["text"] for h in hits) + " " + question)
        if guard.unknown_numbers(text, allowed):
            text = ""
    except AIError:
        text = ""
    if not text:
        text = hits[0]["text"] + f"\n[{hits[0]['file']}]"
    return {"answer": text, "source": source, "files": [h["file"] for h in hits], "method": hits[0]["method"]}

