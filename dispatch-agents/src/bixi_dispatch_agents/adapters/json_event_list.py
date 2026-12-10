"""Reading the list of known events from a JSON file."""

import json
from datetime import UTC, date, datetime, time, timedelta
from importlib import resources
from pathlib import Path
from zoneinfo import ZoneInfo

from bixi_dispatch_agents.domain.city_event import CityEvent

MONTREAL = ZoneInfo("America/Montreal")
BUILT_IN = "montreal-2026.json"


class JsonEventList:
    """Loads events listed by day and local hours, as in the built-in 2026 list."""

    @staticmethod
    def load(path: Path | None = None) -> tuple[CityEvent, ...]:
        """Read every occurrence of every event.

        Args:
            path: A JSON file in the built-in list's format, or None for the built-in list.

        Returns:
            One event per listed day, in time order.

        Raises:
            ValueError: If an entry is missing a field or has an invalid value.
        """
        if path is None:
            text = (
                resources.files("bixi_dispatch_agents.events")
                .joinpath(BUILT_IN)
                .read_text(encoding="utf-8")
            )
        else:
            text = path.read_text(encoding="utf-8")
        events: list[CityEvent] = []
        for entry in json.loads(text)["events"]:
            start, end = time.fromisoformat(entry["start"]), time.fromisoformat(entry["end"])
            for day in entry["days"]:
                local_day = date.fromisoformat(day)
                starts_at = datetime.combine(local_day, start, MONTREAL)
                ends_at = datetime.combine(local_day, end, MONTREAL)
                # A window that ends before it starts runs past midnight.
                if ends_at <= starts_at:
                    ends_at += timedelta(days=1)
                events.append(
                    CityEvent(
                        name=entry["name"],
                        starts_at=starts_at.astimezone(UTC),
                        ends_at=ends_at.astimezone(UTC),
                        latitude=float(entry["latitude"]),
                        longitude=float(entry["longitude"]),
                        radius_m=int(entry["radius_m"]),
                    )
                )
        events.sort(key=lambda e: (e.starts_at, e.name))
        return tuple(events)
