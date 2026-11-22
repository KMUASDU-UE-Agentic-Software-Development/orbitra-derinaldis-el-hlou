"""In-memory stand-ins for Elasticsearch: the session-6 unit tests need no cluster and no network."""

from __future__ import annotations


def es_hit(chunk_id: str, source: str, score: float, text: str = "some text", section: str = "Section") -> dict:
    return {
        "_id": chunk_id,
        "_score": score,
        "_source": {"chunk_id": chunk_id, "source": source, "section": section, "text": text},
    }


class FakeIndices:
    def __init__(self):
        self.created: dict[str, dict] = {}
        self.aliases: dict[str, list[str]] = {}
        self.alias_calls: list[list[dict]] = []

    def create(self, index, settings=None, mappings=None):
        self.created[index] = {"settings": settings, "mappings": mappings}

    def get(self, index, **_):
        prefix = index.rstrip("*")
        return {name: {} for name in self.created if name.startswith(prefix)}

    def exists_alias(self, name):
        return bool(self.aliases.get(name))

    def get_alias(self, name):
        return {i: {} for i in self.aliases.get(name, [])}

    def update_aliases(self, actions):
        self.alias_calls.append(actions)
        for action in actions:
            ((op, spec),) = action.items()
            members = self.aliases.setdefault(spec["alias"], [])
            members.remove(spec["index"]) if op == "remove" else members.append(spec["index"])


class FakeES:
    def __init__(self, bm25_hits=None, knn_hits=None):
        self.bm25_hits, self.knn_hits = bm25_hits or [], knn_hits or []
        self.indices = FakeIndices()
        self.calls: list[str] = []

    def _answer(self, body: dict) -> dict:
        hits = self.knn_hits if "knn" in body else self.bm25_hits
        return {"hits": {"hits": hits[: body.get("size", 10)]}}

    def search(self, index, **body):
        self.calls.append("search")
        return self._answer(body)

    def options(self, **_):
        return self

    def index(self, index, document, op_type=None, **_):
        self.calls.append("index")
        self.indexed = getattr(self, "indexed", []) + [(index, op_type, document)]
        return {"result": "created"}

    def msearch(self, searches):
        self.calls.append("msearch")
        return {"responses": [self._answer(b) for b in searches[1::2]]}
