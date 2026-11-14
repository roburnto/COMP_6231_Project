"""Operations on tallies of the arrondissement recorded at each station.

Tallies are held as station ID, then arrondissement name, then endpoint count.
"""

from collections.abc import Iterable, Mapping

ArrondissementCounts = dict[str, dict[str, int]]


def add_arrondissement(counts: ArrondissementCounts, station_id: str, name: str) -> None:
    """Count one matched endpoint's arrondissement.

    Args:
        counts: The tallies to update.
        station_id: The matched station.
        name: Arrondissement from the CSV. Blank names are ignored.
    """
    name = name.strip()
    if not name:
        return
    names = counts.setdefault(station_id, {})
    names[name] = names.get(name, 0) + 1


def merge_arrondissements(partials: Iterable[ArrondissementCounts]) -> ArrondissementCounts:
    """Add partial tallies together.

    Args:
        partials: The tallies from each map task.

    Returns:
        The combined tallies.
    """
    merged: ArrondissementCounts = {}
    for partial in partials:
        for station_id, names in partial.items():
            merged_names = merged.setdefault(station_id, {})
            for name, endpoints in names.items():
                merged_names[name] = merged_names.get(name, 0) + endpoints
    return merged


def most_frequent(names: Mapping[str, int]) -> str:
    """Choose a station's arrondissement.

    Args:
        names: Endpoint count per arrondissement name, with at least one entry.

    Returns:
        The most frequent name, taking the alphabetically first one on a tie.
    """
    return min(names.items(), key=lambda item: (-item[1], item[0]))[0]
