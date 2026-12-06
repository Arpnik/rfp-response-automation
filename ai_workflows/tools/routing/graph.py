"""The in-memory transit graph (design §7.5). Pure: no database, no I/O.

It holds the flights of every *valid* transit-table upload, keyed by the upload (import job id).
Routing reads an immutable snapshot; writers swap in a new snapshot under a lock, so a lane being
routed never sees a half-applied change.

Newest file wins: when several valid uploads have a flight for the same origin→destination pair,
only the flights from the most recent upload (highest import job id) are used for that pair.
Invalidate that upload and the older file's flights for the pair come back.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from threading import RLock

from ai_workflows.tools.routing.engine import build_graph
from models.domain.routing import Flight


@dataclass(frozen=True)
class GraphSnapshot:
    adjacency: Mapping[str, Sequence[Flight]] = field(default_factory=dict)
    tables: tuple[int, ...] = ()  # valid uploads, newest first
    in_use: Mapping[int, int] = field(default_factory=dict)  # upload id -> flights used for routing
    total: Mapping[int, int] = field(default_factory=dict)  # upload id -> flights in the upload

    @property
    def flight_count(self) -> int:
        return sum(self.in_use.values())

    @property
    def empty(self) -> bool:
        return self.flight_count == 0

    @property
    def overridden(self) -> int:
        """Flights hidden because a newer upload covers the same origin→destination pair."""
        return sum(self.total.values()) - self.flight_count


def merge_tables(tables: Mapping[int, Sequence[Flight]]) -> GraphSnapshot:
    """Build the routing graph from valid uploads, newest upload winning per origin→destination pair."""
    order = sorted(tables, reverse=True)
    covered: set[tuple[str, str]] = set()
    used: list[Flight] = []
    in_use: Counter[int] = Counter()
    for table_id in order:
        flights = tables[table_id]
        for f in flights:
            if (f.origin, f.destination) not in covered:
                used.append(f)
                in_use[table_id] += 1
        covered |= {(f.origin, f.destination) for f in flights}
    return GraphSnapshot(
        adjacency=dict(build_graph(used)),
        tables=tuple(order),
        in_use={t: in_use[t] for t in order},
        total={t: len(tables[t]) for t in order},
    )


class TransitGraph:
    """Process-wide holder of the current snapshot. `loaded` is False until filled from the database."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._tables: dict[int, tuple[Flight, ...]] = {}
        self._snapshot: GraphSnapshot | None = None

    @property
    def lock(self) -> RLock:
        return self._lock

    @property
    def loaded(self) -> bool:
        return self._snapshot is not None

    def snapshot(self) -> GraphSnapshot | None:
        return self._snapshot

    def replace_all(self, tables: Mapping[int, Iterable[Flight]]) -> GraphSnapshot:
        with self._lock:
            self._tables = {t: tuple(fs) for t, fs in tables.items()}
            return self._rebuild()

    def add_table(self, table_id: int, flights: Iterable[Flight]) -> GraphSnapshot:
        with self._lock:
            self._tables[table_id] = tuple(flights)
            return self._rebuild()

    def remove_table(self, table_id: int) -> GraphSnapshot:
        with self._lock:
            self._tables.pop(table_id, None)
            return self._rebuild()

    def reset(self) -> None:
        """Forget everything; the next read loads from the database again (tests, DB switch)."""
        with self._lock:
            self._tables = {}
            self._snapshot = None

    def _rebuild(self) -> GraphSnapshot:
        self._snapshot = merge_tables(self._tables)
        return self._snapshot
