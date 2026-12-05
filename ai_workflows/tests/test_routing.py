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
