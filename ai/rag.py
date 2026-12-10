"""Small RAG over docs/policies/*.md. Backends: MiniLM embeddings (when installed) or keywords with synonyms.

Fast path: one clearly best chunk is shown as it is, with its own file, and no LLM is called.
The LLM is used only to combine two close chunks. Nothing confident -> "not in the rule book".
"""
import math
import re
from pathlib import Path

from ai import guard, llm
from ai.guide_questions import GUIDE_QUESTIONS
from engine.errors import AIError

POLICY_DIR = Path(__file__).resolve().parent.parent / "docs" / "policies"
MODEL_NAME = "all-MiniLM-L6-v2"
TOP_K = 3
# Per backend: (minimum score to count as an answer, a second chunk this close to the top one is a "close" chunk).
# keywords: score = share of the question's weighted terms found in the chunk (0..1), best chunk = highest tf-idf rank;
# embeddings: cosine for both.
MIN_SCORE = {"keywords": 0.60, "embeddings": 0.50}
CLOSE_RATIO = {"keywords": 0.95, "embeddings": 0.95}
NOT_FOUND = ("Not in the rule book. Terms are in docs/policies/glossary.md and roles in docs/policies/roles.md. "
             "If you meant numbers, ask it as a data question, for example: How many visits were invalid in December?")
STOP = set("a an the is are was were be to of in on at for and or what how when why does do did it its this that with by "
           "as if from i my me we our you your can should must will than then happen happens mean means get gets so "
           "there their them they about any also have has had into out up doesn don t s isn who whom whose "
           "many much between difference need needs needed make makes each before today "
           "one someone anyone something anything please want able just really".split())
# Words that mean the same thing for matching; the first word of a group is the one kept.
SYNONYMS = [
    "absent absentee absentees absence leave leaves",
    "mock fake faked spoof spoofed",
    "invalid flagged bogus",
    "target goal",
    "approve approved approves approval approvals approver approving unapproved",
    "pending waiting awaiting wait",
    "escalate escalates escalated escalation escalations escalating",
    "nudge nudges nudged reminder remind",
    "duration long length minute minutes min last lasts lasting",
    "plan plans beat beats route",
    "cap capped limit maximum max",
    "distance far near close closer away metre metres meter meters proximity radius",
    "checkin checkins check-in check-ins",
    "bell notification notifications alert alerts icon",
    "todo to-do checklist",
    "chat message messages dm chats",
    "tab page screen section",
    "reply replies respond responds answer answers",
    "reach reaches arrive arrives appear appears",
    "evening night 19",
    "done finished finish finishes complete completes completed",
    "mark marks marked record records recorded register registers log logs logged tick ticks",
    "ask asks request requests",
    "day days hour hours",
    "advance advances forward",
    "unread unacknowledged acknowledged acknowledge",
    "visible see sees view views",
    "carry carryover carry-over carryovers",
    "outlet outlets shop shops store stores",
]
_CANON = {w: g.split()[0] for g in SYNONYMS for w in g.split()}

_cache = {"chunks": None, "emb": None, "model": None}


def _stem(word: str) -> str:
    """Crude suffix strip so visit / visits / visited match."""
    for tail in ("ations", "ation", "ating", "ated", "ates", "ate", "ing", "ed", "es", "s", "e"):
        if word.endswith(tail) and len(word) - len(tail) >= 4:
            return word[: -len(tail)]
    return word


def _tokens(text: str) -> list:
    """Lower-case terms: synonyms folded to one word, others stemmed; 'geo-fence' gives geo and fence; stop words dropped."""
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower().replace("carry-over", "carryover").replace("geofence", "geo-fence")):
        if w not in STOP:
            out.append(_CANON.get(w) or _stem(w))
    return out


def load_chunks() -> list:
    """Every '## heading' section of every policy file: {file, title, text}."""
    if _cache["chunks"] is None:
        chunks = []
        for path in sorted(POLICY_DIR.glob("*.md")):
            title, parts = path.stem, re.split(r"(?m)^## ", path.read_text(encoding="utf-8"))
            head = parts[0].lstrip("# ").splitlines()[0].strip() if parts[0].strip() else title
            for part in parts[1:]:
                lines = part.strip().splitlines()
                extra = " ".join(q for key, qs in GUIDE_QUESTIONS.get(path.name, {}).items()
                                 if key.lower() in lines[0].lower() for q in qs)       # matching hints, never shown
                chunks.append({"file": f"docs/policies/{path.name}", "title": f"{head} - {lines[0].strip()}",
                               "text": f"{head}. {lines[0].strip()}\n" + "\n".join(lines[1:]).strip(), "extra": extra})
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
    """Cosine similarity of the question to every chunk (MiniLM, normalised vectors)."""
    import numpy as np
    from sentence_transformers import SentenceTransformer
    if _cache["model"] is None:
        _cache["model"] = SentenceTransformer(MODEL_NAME)
        _cache["emb"] = _cache["model"].encode([c["text"] for c in chunks], normalize_embeddings=True)
    q = _cache["model"].encode([question], normalize_embeddings=True)[0]
    return [float(s) for s in np.asarray(_cache["emb"]) @ q]


def _keyword_search(question: str, chunks: list):
    """(ranking, coverage) per chunk. ranking = tf-idf overlap (the heading counts twice); coverage = share (0..1) of
    the question's idf-weighted terms the chunk has. A term no chunk has still counts in the total, so a question
    that is mostly unknown words never looks confident."""
    docs = [_tokens(c["text"] + " " + c["title"] + " " + c["title"] + " " + c["title"] + " " + c.get("extra", "") + " " + c.get("extra", "")) for c in chunks]
    df = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    q = set(_tokens(question))
    if not q:
        return [0.0] * len(chunks), [0.0] * len(chunks)
    weight = {t: math.log(1 + len(docs) / df[t]) if t in df else math.log(1 + len(docs)) for t in q}
    total = sum(weight.values())
    rank = [sum(weight[t] * (1 + math.log(d.count(t))) for t in q if t in d) for d in docs]
    cover = [sum(weight[t] for t in q if t in d) / total for d in docs]
    return rank, cover


def _scores(question: str, chunks: list, backend: str):
    """(ranking, score, method): 'auto' = MiniLM when installed and loadable, else keywords. For MiniLM both are the cosine."""
    if backend not in ("auto", "keywords", "embeddings"):
        raise AIError(f"Unknown backend {backend}")
    if backend != "keywords" and embeddings_available():
        try:
            cos = _embed_search(question, chunks)
            return cos, cos, "embeddings"
        except (OSError, RuntimeError, ValueError):     # model download blocked, offline, etc.
            if backend == "embeddings":
                raise AIError("The MiniLM model could not be loaded")
    elif backend == "embeddings":
        raise AIError("sentence-transformers is not installed")
    rank, cover = _keyword_search(question, chunks)
    return rank, cover, "keywords"


def search(question: str, k: int = TOP_K, backend: str = "auto", only=None, floor=None) -> list:
    """Up to k chunks {file, title, text, score, method, confident}, best first; zero-score chunks are never returned.

    `only`: a file-name prefix (for example "guide-"); only the chunks of those files are considered. Without it the app
    guide (guide-*.md) is left out, so a rule question is never answered from a how-to page."""
    chunks = load_chunks()
    if not chunks:
        raise AIError("No policy files found in docs/policies")
    rank, score, method = _scores(question, chunks, backend)
    name = lambda c: c["file"].rsplit("/", 1)[-1]
    keep = [name(c).startswith(only) if only else not name(c).startswith("guide-") for c in chunks]    # the app guide only on request
    order = sorted((i for i in range(len(chunks)) if rank[i] > 0 and keep[i]), key=lambda i: rank[i], reverse=True)[:k]
    return [dict(chunks[i], score=round(score[i], 3), rank=round(rank[i], 3), method=method,
                 confident=score[i] >= (MIN_SCORE[method] if floor is None else floor)) for i in order]


def _close(hits: list) -> list:
    """The top chunk plus every confident chunk of ANOTHER file within CLOSE_RATIO of it (top first).
    A second chunk of the same file is the same source, not a second opinion."""
    top = hits[0]
    return [top] + [h for h in hits[1:] if h["confident"] and h["file"] != top["file"]
                    and h["rank"] >= top["rank"] * CLOSE_RATIO[top["method"]]]


def _prompt(question: str, hits: list) -> str:
    sources = "\n\n".join(f"[{h['file']}]\n{h['text']}" for h in hits)
    return ("Answer the question using ONLY the policy text below. Be short (1 to 3 sentences). "
            "Finish with the one file you used in brackets, for example [docs/policies/geofence.md]. "
            "If the text does not answer the question, say so.\n\n"
            f"POLICY TEXT:\n{sources}\n\nQUESTION: {question}")


REFUSAL = re.compile(r"\b(does not|doesn'?t|do not|don'?t|did not|cannot|can'?t|could not|couldn'?t|is not|isn'?t|are not|aren'?t)\b"
                     r".{0,30}\b(answer|provide[sd]?|contain\w*|mention\w*|specif\w+|state[sd]?|cover\w*|include[sd]?|address\w*|"
                     r"information|details?)\b|\b(not enough|insufficient) (information|text|detail)|\bno (information|details?|mention)\b", re.I)
REFUSED = object()                     # the model said the passages do not answer the question


def _combine(question: str, close: list):
    """One LLM call over the close chunks -> (text, file); None when it fails, adds a new number or cites no given file."""
    try:
        text = llm.complete(_prompt(question, close), "You answer questions about a sales-force rule book.")
    except AIError:
        return None
    allowed = guard.numbers_in_text(" ".join(h["text"] for h in close) + " " + question)
    cited = [f for f in re.findall(r"\[(docs/policies/[\w.\-]+\.md)\]", text) if f in {h["file"] for h in close}]
    if text and REFUSAL.search(text):
        return REFUSED                 # a non-answer must not pass the citation check
    if not text or guard.unknown_numbers(text, allowed) or not cited:
        return None
    return text, cited[0]


def answer(question: str, backend: str = "auto", only=None, floor=None, combine: bool = True) -> dict:
    """Answer a rule question. Returns {answer, source, files, method, confident, llm_used}.

    One clear best chunk: shown as it is, no LLM call. Two close chunks: one LLM call to combine them, and the
    chunk shown instead if the LLM is down, adds a number, or cites no given file. Nothing confident: NOT_FOUND
    with source None. `source` is always the file of the text that is shown. combine=False: never call the LLM,
    the best chunk is shown (the app guide: a how-to step is one section).
    """
    hits = search(question, backend=backend, only=only, floor=floor)
    if not hits or not hits[0]["confident"]:
        return {"answer": NOT_FOUND, "source": None, "files": [], "method": hits[0]["method"] if hits else None,
                "confident": False, "llm_used": False}
    close = _close(hits) if combine else hits[:1]
    combined = _combine(question, close) if len(close) > 1 else None
    if combined is REFUSED:
        return {"answer": NOT_FOUND, "source": None, "files": [], "method": hits[0]["method"], "confident": False, "llm_used": True}
    text, file = combined or (f"{hits[0]['text']}\n[{hits[0]['file']}]", hits[0]["file"])
    return {"answer": text, "source": f"rag:{file}", "files": [h["file"] for h in close], "method": hits[0]["method"],
            "confident": True, "llm_used": len(close) > 1}
