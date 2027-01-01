"""Knowledge store: the worker's services, prices, policies and FAQs.

Markdown files in data/knowledge/ are split into chunks at '## ' headings and
searched with a simple keyword score (TF-IDF style). This can later be swapped
for MongoDB Atlas Vector Search without changing the rest of the app.
"""
import math
import re
from collections import Counter

from . import config, workers

_WORD = re.compile(r"[a-z0-9\u0B80-\u0BFF]+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class KnowledgeStore:
    def __init__(self, folder=None, texts: dict[str, str] | None = None):
        """texts: {name: Markdown}, used instead of the files in the folder."""
        self.folder = folder or (config.DATA_DIR / "knowledge")
        self.chunks: list[dict] = []
        self._load({p.name: p.read_text(encoding="utf-8") for p in sorted(self.folder.glob("*.md"))} if texts is None else texts)

    def _load(self, texts: dict[str, str]):
        for name, text in texts.items():
            for part in re.split(r"\n(?=## )", text):
                part = part.strip()
                if part:
                    self.chunks.append({"source": name, "text": part, "tokens": Counter(_tokens(part))})
        n = len(self.chunks) or 1
        df = Counter()
        for c in self.chunks:
            df.update(set(c["tokens"]))
        self.idf = {w: math.log(1 + n / d) for w, d in df.items()}

    def search(self, query: str, k: int = config.KNOWLEDGE_TOP_K) -> list[dict]:
        q = _tokens(query)
        scored = []
        for c in self.chunks:
            score = sum(self.idf.get(w, 0) * (1 + math.log(c["tokens"][w])) for w in q if c["tokens"][w])
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"source": c["source"], "text": c["text"]} for _, c in scored[:k]]


def for_worker(worker: dict) -> KnowledgeStore:
    """The files in data/knowledge/ are Ravi's: his warranty and charges must never be promised for somebody else."""
    return KnowledgeStore() if worker["id"] == workers.RAVI else KnowledgeStore(texts={"profile": worker.get("knowledge") or ""})
