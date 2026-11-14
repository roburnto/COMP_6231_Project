"""Operations on trip counts between station pairs.

Flows are held as origin station ID, then destination station ID, then local
slot (weekday * 24 + hour of the trip start), then trip count. Nesting by
origin keeps a station's flows on the reducer that owns the station.
"""

from collections.abc import Iterable

PairFlows = dict[str, dict[str, dict[int, int]]]


def add_flow(flows: PairFlows, origin_id: str, destination_id: str, slot: int) -> None:
    """Count one trip between two stations.

    Args:
        flows: The flows to update.
        origin_id: The start station.
        destination_id: The end station.
        slot: Local weekday * 24 + hour of the trip start.
    """
    slots = flows.setdefault(origin_id, {}).setdefault(destination_id, {})
    slots[slot] = slots.get(slot, 0) + 1


def merge_flows(partials: Iterable[PairFlows]) -> PairFlows:
    """Add partial flows together.

    Args:
        partials: The flows from each map task.

    Returns:
        The combined flows.
    """
    merged: PairFlows = {}
    for partial in partials:
        for origin_id, destinations in partial.items():
            merged_destinations = merged.setdefault(origin_id, {})
            for destination_id, slots in destinations.items():
                merged_slots = merged_destinations.setdefault(destination_id, {})
                for slot, trips in slots.items():
                    merged_slots[slot] = merged_slots.get(slot, 0) + trips
    return merged
