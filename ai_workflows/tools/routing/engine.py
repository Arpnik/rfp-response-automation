"""Deterministic routing engine (design §7.5). No LLM, no I/O.

Inputs: the transit graph (origin -> flights leaving it), a lane, and the routing settings.
Outputs: every candidate route within the leg limit, and the selected route.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

from models.config.user_settings import RoutingSettings
from models.domain.enums import RoutePriority, Service
from models.domain.routing import Flight, LaneRequest, Route, RouteLeg, RoutePlan

# Standard general cargo is the baseline, not a special service; every flight carries it.
BASELINE_SERVICES = frozenset({Service.STANDARD_GENERAL_CARGO})

RULE_TEXT = {
    RoutePriority.FEWEST_LEGS_THEN_TRANSIT: "fewest legs, then shortest total transit time",
    RoutePriority.TRANSIT_THEN_FEWEST_LEGS: "shortest total transit time, then fewest legs",
}


class RoutingError(ValueError):
    pass


Graph = Mapping[str, Sequence[Flight]]


def build_graph(flights: Iterable[Flight]) -> dict[str, list[Flight]]:
    graph: dict[str, list[Flight]] = defaultdict(list)
    for f in flights:
        graph[f.origin].append(f)
    return graph


def enumerate_paths(graph: Graph, origin: str, destination: str, max_legs: int) -> list[list[Flight]]:
    """All simple paths (no repeated airport) from origin to destination with at most max_legs legs."""
    out: list[list[Flight]] = []

    def walk(node: str, path: list[Flight], visited: set[str]) -> None:
        if len(path) >= max_legs:
            return
        for f in graph.get(node, []):
            if f.destination in visited:
                continue
            nxt = [*path, f]
            if f.destination == destination:
                out.append(nxt)
            else:
                walk(f.destination, nxt, visited | {f.destination})

    if origin != destination:
        walk(origin, [], {origin})
    return out


def evaluate_path(path: list[Flight], lane: LaneRequest) -> Route:
    required = [s for s in dict.fromkeys(lane.required_services) if s not in BASELINE_SERVICES]
    met = [s for s in required if all(s in leg.services for leg in path)]
    unmet = [s for s in required if s not in met]
    total = sum(leg.transit_days for leg in path)
    baseline_requested = [s for s in lane.required_services if s in BASELINE_SERVICES]
    return Route(
        legs=[
            RouteLeg(
                origin=f.origin, destination=f.destination, transit_days=f.transit_days, services=sorted(f.services)
            )
            for f in path
        ],
        total_transit_days=total,
        services_met=[*baseline_requested, *met],
        services_unmet=unmet,
        within_max_transit=total <= lane.max_transit_days,
    )


def _sort_key(priority: RoutePriority):
    if priority == RoutePriority.FEWEST_LEGS_THEN_TRANSIT:
        return lambda r: (len(r.legs), r.total_transit_days, r.path)
    if priority == RoutePriority.TRANSIT_THEN_FEWEST_LEGS:
        return lambda r: (r.total_transit_days, len(r.legs), r.path)
    raise RoutingError("Lowest-cost priority is disabled until cost data is imported (A5).")


def plan_lane(flights: Iterable[Flight], lane: LaneRequest, settings: RoutingSettings) -> RoutePlan:
    """Route one lane over a plain list of flights (builds a throwaway graph; tests and tools)."""
    return route_lane(build_graph(flights), lane, settings)


def route_lane(graph: Graph, lane: LaneRequest, settings: RoutingSettings) -> RoutePlan:
    """Route one lane over a prebuilt adjacency map (the app passes the in-memory transit graph)."""
    key = _sort_key(settings.priority)
    candidates = [
        evaluate_path(p, lane) for p in enumerate_paths(graph, lane.origin, lane.destination, settings.max_legs)
    ]
    candidates.sort(key=key)
    feasible = [r for r in candidates if r.feasible]
    rule = f"{RULE_TEXT[settings.priority]}; at most {settings.max_legs} leg(s); every requested service on every leg"

    if feasible:
        return RoutePlan(
            lane=lane,
            candidates=candidates,
            selected=feasible[0],
            feasible=True,
            rule_applied=rule,
            priority=settings.priority,
            max_legs=settings.max_legs,
        )

    if not candidates:
        reason = (
            f"No route from {lane.origin} to {lane.destination} within {settings.max_legs} leg(s) in the transit table."
        )
    elif not any(r.within_max_transit for r in candidates):
        fastest = min(r.total_transit_days for r in candidates)
        reason = f"Every route exceeds the {lane.max_transit_days}-day maximum; the fastest takes {fastest} days."
    else:
        timely = [r for r in candidates if r.within_max_transit]
        missing = sorted({s.value for r in timely for s in r.services_unmet})
        reason = "No route within the time limit offers every requested service on every leg; missing: " + ", ".join(
            missing
        )

    # Nearest partial routes: fewest unmet services, then smallest overrun, then the priority order.
    def partial_key(r: Route):
        overrun = max(0, r.total_transit_days - lane.max_transit_days)
        return (len(r.services_unmet), overrun, key(r))

    nearest = sorted(candidates, key=partial_key)[:3]
    return RoutePlan(
        lane=lane,
        candidates=candidates,
        selected=None,
        feasible=False,
        infeasible_reason=reason,
        nearest_partial=nearest,
        rule_applied=rule,
        priority=settings.priority,
        max_legs=settings.max_legs,
    )
