"""Writing truck plans to dispatch_plans."""

import uuid
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.zone_plan import ZonePlan

MONTREAL = ZoneInfo("America/Montreal")


class CassandraPlanSink:
    """Writes one row per move, in the zone's partition for the Montreal day."""

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statement.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each write.
        """
        self._reader = reader
        self._insert = session.prepare(
            "INSERT INTO dispatch_plans (zone, day, planned_at, move_id, from_station_id, "
            "to_station_id, bikes, reason, consistency, stale, truck, pickup_stop, drop_stop) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )

    def write(self, plan: ZonePlan) -> bool:
        """Store a plan's moves at the level its state was read at.

        Args:
            plan: The plan.

        Returns:
            Whether every move was stored.
        """
        day = plan.planned_at.astimezone(MONTREAL).date()
        rows = [
            (
                plan.zone,
                day,
                plan.planned_at,
                move.move_id or uuid.uuid4(),
                move.from_station_id,
                move.to_station_id,
                move.bikes,
                move.reason,
                plan.consistency,
                plan.stale,
                move.truck,
                move.pickup_stop,
                move.drop_stop,
            )
            for move in plan.moves
        ]
        results = self._reader.run_each(self._insert, rows, "write_plan", plan.consistency)
        return all(result is not None for result in results)
