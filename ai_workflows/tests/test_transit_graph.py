"""The in-memory transit graph: newest upload wins, additive uploads, invalidation, rebuild from the DB."""

from sqlmodel import Session, select

from ai_workflows.tools.imports.service import create_import, load_transit_table
from ai_workflows.tools.routing.engine import route_lane
from ai_workflows.tools.routing.graph import merge_tables
from ai_workflows.tools.routing.transit import (
    current_graph,
    load_graph_from_db,
    set_transit_table_valid,
    transit_graph,
)
from models.config.user_settings import RoutingSettings
from models.db.tables import Flight as FlightRow
from models.domain.enums import ImportDataset, ImportSource
from models.domain.routing import Flight, LaneRequest


def f(o: str, d: str, days: int, table: int) -> Flight:
    return Flight(origin=o, destination=d, transit_days=days, table_id=table)


def upload(csv: str, name: str = "transit.csv") -> int:
    job = create_import(csv.encode(), name, ImportDataset.TRANSIT_TABLE, ImportSource.TRANSIT_TABLE)
    load_transit_table(job.id)
    return job.id


HEADER = "origin,destination,transit_days,services\n"


def test_newest_table_wins_per_airport_pair():
    snap = merge_tables({1: [f("AAA", "BBB", 5, 1), f("AAA", "CCC", 2, 1)], 2: [f("AAA", "BBB", 3, 2)]})
    assert snap.tables == (2, 1)
    assert [x.transit_days for x in snap.adjacency["AAA"] if x.destination == "BBB"] == [3]
    assert snap.in_use == {2: 1, 1: 1} and snap.overridden == 1 and snap.flight_count == 2


def test_duplicates_within_one_table_are_kept():
    snap = merge_tables({1: [f("AAA", "BBB", 5, 1), f("AAA", "BBB", 4, 1)]})
    assert len(snap.adjacency["AAA"]) == 2


def test_uploads_are_additive_and_invalidation_restores_older_pair(sqlite_db):
    first = upload(HEADER + "AAA,BBB,5,\nBBB,CCC,1,\n", "q1.csv")
    second = upload(HEADER + "AAA,BBB,2,\n", "q2.csv")
    snap = current_graph()
    assert snap.tables == (second, first) and snap.flight_count == 2  # AAA→BBB from q2, BBB→CCC from q1
    lane = LaneRequest(origin="AAA", destination="CCC", max_transit_days=10, required_services=[])
    assert route_lane(snap.adjacency, lane, RoutingSettings()).selected.total_transit_days == 3

    snap = set_transit_table_valid(second, False, "alex")
    assert snap.tables == (first,)
    assert route_lane(snap.adjacency, lane, RoutingSettings()).selected.total_transit_days == 6
    with Session(sqlite_db) as s:
        assert not any(r.active for r in s.exec(select(FlightRow).where(FlightRow.import_job_id == second)))

    snap = set_transit_table_valid(second, True, "alex")
    assert snap.tables == (second, first)


def test_graph_is_rebuilt_from_db_and_not_reread_per_lane(sqlite_db, monkeypatch):
    job = upload(HEADER + "AAA,BBB,5,\n")
    transit_graph.reset()  # as after an app restart
    assert load_graph_from_db().tables == (job,)

    import ai_workflows.tools.routing.transit as transit

    def boom(*_a, **_k):
        raise AssertionError("routing must use the in-memory graph")

    monkeypatch.setattr(transit, "active_flights_by_table", boom)
    assert current_graph().flight_count == 1


def test_loading_the_same_import_twice_adds_nothing(sqlite_db):
    job = upload(HEADER + "AAA,BBB,5,\n")
    load_transit_table(job)
    with Session(sqlite_db) as s:
        assert len(s.exec(select(FlightRow)).all()) == 1
    assert current_graph().flight_count == 1
