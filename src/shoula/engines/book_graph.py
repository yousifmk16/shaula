"""Phase 3: Whole-Book Temporal Knowledge Graph (`book_graph.json`).

Tracks chapter-stamped entity states and temporal relationship edges across an
entire novel so character allegiance, injuries, disguises, and interpersonal
states stay consistent from chapter to chapter without leaking future spoilers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class BookKnowledgeGraph:
    """Chapter-aware entity state & relationship ledger persisted as JSON."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entities: dict[str, dict[str, Any]] = {}
        self.edges: list[dict[str, Any]] = []
        if path.exists():
            self.load()

    def load(self) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.entities = dict(data.get("entities") or {})
        self.edges = list(data.get("edges") or [])

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"entities": self.entities, "edges": self.edges}
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.path

    def set_entity_state(
        self,
        name: str,
        chapter: int,
        status: str,
        *,
        note: str = "",
        role: str = "",
    ) -> None:
        """Record a chapter-stamped state transition for an entity."""
        key = name.strip()
        if not key:
            raise ValueError("Entity name must be non-empty.")
        entry = self.entities.setdefault(key, {"name": key, "role": role, "states": []})
        if role:
            entry["role"] = role
        states: list[dict[str, Any]] = entry["states"]
        # Replace existing record for the same chapter if updated
        states[:] = [s for s in states if int(s.get("chapter", -1)) != int(chapter)]
        states.append(
            {
                "chapter": int(chapter),
                "status": status.strip(),
                "note": note.strip(),
            }
        )
        states.sort(key=lambda s: int(s.get("chapter", 0)))

    def set_relationship(
        self,
        source: str,
        relation: str,
        target: str,
        from_chapter: int,
        *,
        note: str = "",
    ) -> None:
        """Add a directed relationship edge and close any prior active edge on `(source, target)`."""
        src = source.strip()
        tgt = target.strip()
        rel = relation.strip()
        ch = int(from_chapter)
        if not src or not tgt or not rel:
            raise ValueError("source, relation, and target must all be non-empty.")

        # Temporal invalidation: close prior open edge between same entities
        for edge in self.edges:
            if (
                edge.get("source") == src
                and edge.get("target") == tgt
                and edge.get("to_chapter") is None
                and int(edge.get("from_chapter", 0)) < ch
            ):
                edge["to_chapter"] = ch - 1

        self.edges.append(
            {
                "source": src,
                "relation": rel,
                "target": tgt,
                "from_chapter": ch,
                "to_chapter": None,
                "note": note.strip(),
            }
        )

    def query_for_chapter(
        self,
        chapter: int,
        *,
        entities: set[str] | None = None,
    ) -> dict[str, Any]:
        """Return active entity states and active relationship edges as of `chapter`."""
        ch = int(chapter)
        filter_low = {e.strip().lower() for e in entities} if entities else None

        active_states: dict[str, dict[str, Any]] = {}
        for name, entry in self.entities.items():
            if filter_low is not None and name.lower() not in filter_low:
                continue
            candidates = [s for s in entry.get("states", []) if int(s.get("chapter", 0)) <= ch]
            if candidates:
                latest = max(candidates, key=lambda s: int(s.get("chapter", 0)))
                active_states[name] = {
                    "role": entry.get("role", ""),
                    **latest,
                }

        active_edges: list[dict[str, Any]] = []
        for edge in self.edges:
            start = int(edge.get("from_chapter", 0))
            end = edge.get("to_chapter")
            if start > ch:
                continue
            if end is not None and int(end) < ch:
                continue
            if filter_low is not None and (
                str(edge.get("source", "")).lower() not in filter_low
                and str(edge.get("target", "")).lower() not in filter_low
            ):
                continue
            active_edges.append(dict(edge))

        return {
            "chapter": ch,
            "states": active_states,
            "edges": active_edges,
        }

    def format_context(self, chapter: int, *, entities: set[str] | None = None) -> str:
        """Render a compact chapter-scoped knowledge brief for prompt injection."""
        snap = self.query_for_chapter(chapter, entities=entities)
        lines: list[str] = []
        for name, st in sorted(snap["states"].items()):
            note_part = f" — {st['note']}" if st.get("note") else ""
            lines.append(f"- {name}: {st['status']} (ch {st['chapter']}){note_part}")
        for ed in snap["edges"]:
            lines.append(
                f"- {ed['source']} → [{ed['relation']}] → {ed['target']} (from ch {ed['from_chapter']})"
            )
        return "\n".join(lines).strip()
