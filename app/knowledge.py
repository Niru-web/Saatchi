"""Knowledge store: the worker's services, prices, policies and FAQs.

Markdown files in data/knowledge/ are split into chunks at '## ' headings and
searched with a simple keyword score (TF-IDF style). This can later be swapped
for MongoDB Atlas Vector Search without changing the rest of the app.
"""
import math
import re
from collections import Counter

from . import config

_WORD = re.compile(r"[a-z0-9\u0B80-\u0BFF]+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class KnowledgeStore:
    def __init__(self, folder=None):
        self.folder = folder or (config.DATA_DIR / "knowledge")
        self.chunks: list[dict] = []
        self._load()

    def _load(self):
        for path in sorted(self.folder.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for part in re.split(r"\n(?=## )", text):
                part = part.strip()
                if part:
                    self.chunks.append({"source": path.name, "text": part, "tokens": Counter(_tokens(part))})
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
