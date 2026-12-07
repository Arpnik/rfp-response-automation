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


# Safety cap on routes listed (and stored) per lane. Real lanes stay far below it; it only matters for a very
# loose day limit with many legs allowed. The best route is never lost to it (see route_lane).
MAX_CANDIDATES = 500


def enumerate_paths(
    graph: Graph,
    origin: str,
    destination: str,
    max_legs: int,
    max_days: int | None = None,
    limit: int = MAX_CANDIDATES,
) -> list[list[Flight]]:
    """Simple paths (no repeated airport) from origin to destination with at most max_legs legs.

    The number of paths grows quickly with the leg limit (about 3.5x per extra leg on the mock table), so:
    a path is dropped as soon as its transit days exceed max_days (it can never qualify), and paths are found
    by leg count (1 leg, then 2, ...) up to `limit`, so the routes the ranking prefers come first.
    """
    out: list[list[Flight]] = []
    if origin == destination:
        return out

    def walk(node: str, path: list[Flight], visited: set[str], days: int, legs: int) -> None:
        for f in graph.get(node, []):
            if len(out) >= limit:
                return
            if f.destination in visited or (max_days is not None and days + f.transit_days > max_days):
                continue
            nxt = [*path, f]
            if len(nxt) == legs:
                if f.destination == destination:
                    out.append(nxt)
            elif f.destination != destination:
                walk(f.destination, nxt, visited | {f.destination}, days + f.transit_days, legs)

    for legs in range(1, max_legs + 1):  # shortest routes first
        walk(origin, [], {origin}, 0, legs)
        if len(out) >= limit:
            break
    return out


def fastest_path(
    graph: Graph, origin: str, destination: str, max_legs: int, services: Iterable[Service] = ()
) -> list[Flight] | None:
    """The quickest route within max_legs, ignoring the lane's day limit (and only over flights offering
    every given service). Used to explain an infeasible lane: "the fastest route takes N days"."""
    need = set(services) - BASELINE_SERVICES
    frontier: dict[str, tuple[int, list[Flight]]] = {origin: (0, [])}
    best: tuple[int, list[Flight]] | None = None
    for _ in range(max_legs):
        nxt: dict[str, tuple[int, list[Flight]]] = {}
        for node, (days, path) in frontier.items():
            seen = {origin, *(f.destination for f in path)}
            for f in graph.get(node, []):
                if f.destination in seen or not need <= set(f.services):
                    continue
                d = days + f.transit_days
                if f.destination == destination:
                    if best is None or d < best[0]:
                        best = (d, [*path, f])
                elif f.destination not in nxt or d < nxt[f.destination][0]:
                    nxt[f.destination] = (d, [*path, f])
        frontier = nxt
        if not frontier:
            break
    return best[1] if best else None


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
    o, d, legs, days = lane.origin, lane.destination, settings.max_legs, lane.max_transit_days
    need = set(lane.required_services) - BASELINE_SERVICES
    # Routes using only flights that offer every requested service come first, so the candidate cap can never
    # crowd out a route that qualifies; then the other routes within the day limit (the near misses).
    usable = {a: [f for f in fs if need <= set(f.services)] for a, fs in graph.items()} if need else graph
    paths = enumerate_paths(usable, o, d, legs, max_days=days)
    if need:
        paths += [p for p in enumerate_paths(graph, o, d, legs, max_days=days) if p not in paths]
    # Always kept: the quickest route, and the quickest offering every service. They make "shortest transit
    # first" exact whatever the cap, and show an infeasible lane how close it came (even over the day limit).
    for extra in (fastest_path(graph, o, d, legs), fastest_path(graph, o, d, legs, need)):
        if extra and extra not in paths:
            paths.append(extra)
    candidates = [evaluate_path(p, lane) for p in paths]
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
