"""Transit tables: the database rows and the in-memory routing graph, kept in step (design §7.5).

The database is the source of truth: `flight` rows with `active` = the upload is valid. The graph is
built from it once (app start, or the first read) and then updated in place on every upload,
invalidation, or re-validation, so routing never re-reads the flights table.
"""

from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import active_flights_by_table, flights_of_table, set_table_active
from ai_workflows.tools.routing.graph import GraphSnapshot, TransitGraph
from models.domain.enums import Actor

transit_graph = TransitGraph()


def load_graph_from_db() -> GraphSnapshot:
    """(Re)build the graph from every valid upload in the database. Called at app start."""
    with transit_graph.lock:
        with session_scope() as s:
            tables = active_flights_by_table(s)
        return transit_graph.replace_all(tables)


def current_graph() -> GraphSnapshot:
    snap = transit_graph.snapshot()
    return snap if snap is not None else load_graph_from_db()


def add_transit_table(table_id: int) -> GraphSnapshot:
    """Add an upload that was just written to the database (its rows active) to the graph."""
    with transit_graph.lock:
        if not transit_graph.loaded:
            return load_graph_from_db()
        with session_scope() as s:
            flights = flights_of_table(s, table_id)
        return transit_graph.add_table(table_id, flights)


def set_transit_table_valid(table_id: int, valid: bool, reviewer: str) -> GraphSnapshot:
    """Invalidate (or re-validate) a whole upload: database first, then the graph."""
    with transit_graph.lock:
        current_graph()  # make sure the graph is loaded before changing it
        with session_scope() as s:
            changed, file_name = set_table_active(s, table_id, valid)
            flights = flights_of_table(s, table_id) if valid else []
        snap = transit_graph.add_table(table_id, flights) if valid else transit_graph.remove_table(table_id)
    verb = "re-validated" if valid else "invalidated"
    record_step(
        "settings",
        "transit_table_validated" if valid else "transit_table_invalidated",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref="inbox",
        import_job_id=table_id,
        reasoning=(
            f"{reviewer} {verb} transit table '{file_name}' (import #{table_id}, {changed} flight row(s)). "
            f"Routing graph now has {snap.flight_count} flights from {len(snap.tables)} valid table(s). "
            "Routes already chosen are unchanged; new routing and re-plans use the updated graph."
        ),
        output={"valid": valid, "flights_in_graph": snap.flight_count, "valid_tables": list(snap.tables)},
    )
    return snap
