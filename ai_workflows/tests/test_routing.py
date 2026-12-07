from pathlib import Path

import pandas as pd
import pytest

from ai_workflows.tools.imports.services import parse_service_list
from ai_workflows.tools.routing.engine import RoutingError, plan_lane
from models.config.user_settings import RoutingSettings
from models.domain.enums import RoutePriority, Service
from models.domain.routing import Flight, LaneRequest

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"
S = Service


def f(o, d, days, *svc):
    return Flight(origin=o, destination=d, transit_days=days, services=frozenset(svc))


@pytest.fixture(scope="module")
def table() -> list[Flight]:
    df = pd.read_excel(DATA, sheet_name="Transit Table")
    out = []
    for row in df.itertuples(index=False):
        services, unknown = parse_service_list(row[3])
        assert not unknown, unknown
        out.append(Flight(origin=row[0], destination=row[1], transit_days=int(row[2]), services=frozenset(services)))
    return out


def lane(o, d, max_days, *svc):
    return LaneRequest(origin=o, destination=d, max_transit_days=max_days, required_services=list(svc))


DEFAULT = RoutingSettings()


def test_direct_flight_selected():
    plan = plan_lane([f("AAA", "BBB", 3)], lane("AAA", "BBB", 5), DEFAULT)
    assert plan.feasible and plan.selected.path == "AAA → BBB"


def test_two_leg_route_when_no_direct():
    plan = plan_lane([f("AAA", "CCC", 2), f("CCC", "BBB", 2)], lane("AAA", "BBB", 5), DEFAULT)
    assert plan.selected.path == "AAA → CCC → BBB" and plan.selected.total_transit_days == 4


def test_leg_limit_respected():
    flights = [f("A", "B", 1), f("B", "C", 1), f("C", "D", 1)]
    assert not plan_lane(flights, lane("A", "D", 10), DEFAULT).feasible
    assert plan_lane(flights, lane("A", "D", 10), RoutingSettings(max_legs=3)).feasible


def test_service_must_be_on_every_leg():
    flights = [f("A", "B", 1, S.DANGEROUS_GOODS), f("B", "C", 1)]
    plan = plan_lane(flights, lane("A", "C", 10, S.DANGEROUS_GOODS), DEFAULT)
    assert not plan.feasible
    assert plan.nearest_partial[0].services_unmet == [S.DANGEROUS_GOODS]
    assert "missing" in plan.infeasible_reason


def test_standard_cargo_needs_no_flight_service():
    plan = plan_lane([f("A", "B", 1)], lane("A", "B", 2, S.STANDARD_GENERAL_CARGO), DEFAULT)
    assert plan.feasible and plan.selected.services_met == [S.STANDARD_GENERAL_CARGO]


def test_max_transit_boundary():
    flights = [f("A", "B", 5)]
    assert plan_lane(flights, lane("A", "B", 5), DEFAULT).feasible
    plan = plan_lane(flights, lane("A", "B", 4), DEFAULT)
    assert not plan.feasible and "exceeds" in plan.infeasible_reason


def test_priority_settings_choose_differently():
    flights = [f("A", "B", 9), f("A", "C", 2), f("C", "B", 2)]
    fewest = plan_lane(flights, lane("A", "B", 20), RoutingSettings(priority=RoutePriority.FEWEST_LEGS_THEN_TRANSIT))
    fastest = plan_lane(flights, lane("A", "B", 20), RoutingSettings(priority=RoutePriority.TRANSIT_THEN_FEWEST_LEGS))
    assert fewest.selected.path == "A → B"
    assert fastest.selected.path == "A → C → B"
    assert "fewest legs" in fewest.rule_applied and "shortest total transit" in fastest.rule_applied


def test_lowest_cost_disabled():
    with pytest.raises(RoutingError):
        plan_lane([f("A", "B", 1)], lane("A", "B", 2), RoutingSettings(priority=RoutePriority.LOWEST_COST))


def test_no_cycles():
    flights = [f("A", "B", 1), f("B", "A", 1), f("B", "C", 1)]
    plan = plan_lane(flights, lane("A", "C", 10), RoutingSettings(max_legs=4))
    assert [c.path for c in plan.candidates] == ["A → B → C"]


# --- Against the client's transit table ---


def test_transit_table_loads(table):
    assert len(table) == 100


def test_fai_anc_component_is_disconnected(table):
    plan = plan_lane(table, lane("FAI", "SIN", 20), RoutingSettings(max_legs=4))
    assert not plan.feasible and not plan.candidates
    assert "No route" in plan.infeasible_reason
    assert plan_lane(table, lane("FAI", "ANC", 20), DEFAULT).feasible


def test_sample_rfp_feasibility_counts(table):
    rfp = pd.read_excel(DATA, sheet_name="Shipper RFP")
    reachable = sum(
        bool(plan_lane(table, lane(r[0], r[1], 10_000), DEFAULT).candidates) for r in rfp.itertuples(index=False)
    )
    assert reachable == 88  # measured: 88/100 lanes reachable within two legs


# --- Leg limit 1..15 ---


def test_every_leg_limit_from_1_to_15_routes_quickly(table):
    import time

    for legs in range(1, 16):
        t = time.time()
        plan = plan_lane(table, lane("MEX", "CDG", 11, Service.DANGEROUS_GOODS), RoutingSettings(max_legs=legs))
        assert plan.feasible and plan.selected.path == "MEX → CDG"  # the direct flight still wins
        assert all(len(c.legs) <= legs for c in plan.candidates)
        assert time.time() - t < 2, legs
    with pytest.raises(ValueError):
        RoutingSettings(max_legs=16)
    with pytest.raises(ValueError):
        RoutingSettings(max_legs=0)


def test_a_long_chain_needs_many_legs():
    chain = [f(a, b, 1) for a, b in zip("ABCDEFGHIJKLMNOP", "BCDEFGHIJKLMNOP", strict=False)]  # A→…→P: 15 legs
    assert not plan_lane(chain, lane("A", "P", 30), RoutingSettings(max_legs=14)).feasible
    plan = plan_lane(chain, lane("A", "P", 30), RoutingSettings(max_legs=15))
    assert plan.feasible and len(plan.selected.legs) == 15


def test_routes_over_the_day_limit_are_cut_but_the_fastest_is_kept_for_the_reason():
    flights = [f("A", "B", 5), f("B", "C", 5), f("A", "C", 20), f("A", "D", 1), f("D", "C", 30)]
    plan = plan_lane(flights, lane("A", "C", 8), RoutingSettings(max_legs=15))
    assert not plan.feasible
    assert "fastest takes 10 days" in plan.infeasible_reason  # A→B→C, kept although it is over the limit
    assert plan.nearest_partial and plan.nearest_partial[0].path == "A → B → C"
    assert "A → D → C" not in [c.path for c in plan.candidates]  # slower and over the limit: not listed


def test_too_slow_route_with_every_service_is_shown_as_nearest():
    flights = [f("A", "C", 3), f("A", "B", 4, Service.DANGEROUS_GOODS), f("B", "C", 4, Service.DANGEROUS_GOODS)]
    plan = plan_lane(flights, lane("A", "C", 5, Service.DANGEROUS_GOODS), RoutingSettings(max_legs=15))
    assert not plan.feasible
    assert "A → B → C" in [c.path for c in plan.candidates]  # meets DG but takes 8 days: still offered


def test_candidate_cap_keeps_the_shortest_routes():
    from ai_workflows.tools.routing.engine import build_graph, enumerate_paths

    # A dense graph: every airport flies to every other one.
    nodes = "ABCDEFGHIJ"
    g = build_graph([f(a, b, 1) for a in nodes for b in nodes if a != b])
    paths = enumerate_paths(g, "A", "J", 15, max_days=100, limit=500)
    assert len(paths) == 500
    assert len(paths[0]) == 1 and [len(p) for p in paths] == sorted(len(p) for p in paths)  # fewest legs first
