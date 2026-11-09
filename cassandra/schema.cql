-- Draft table definitions moved from the proposal, not yet run on a Cassandra node.
-- All day, weekday and hour values use America/Montreal local time.

-- Each trip is stored twice, once as a departure and once as an arrival, so one read returns a station's full day.
CREATE TABLE station_trips_by_day (
  station_id text,
  day date,
  event_time timestamp,
  trip_id uuid,
  direction text,
  other_station_id text,
  duration_sec int,
  PRIMARY KEY ((station_id, day), event_time, trip_id)
);

CREATE TABLE stations (
  station_id text PRIMARY KEY,
  name text,
  latitude double,
  longitude double,
  capacity int
);

-- Stores each reported change. reported_at is the feed's per-station last_reported time, so repeated polls overwrite the same row.
CREATE TABLE station_status_history (
  station_id text,
  day date,
  reported_at timestamp,
  bikes_available int,
  docks_available int,
  is_installed boolean,
  is_renting boolean,
  is_returning boolean,
  PRIMARY KEY ((station_id, day), reported_at)
) WITH CLUSTERING ORDER BY (reported_at DESC);

-- Updated on every poll, so the board reads one row per station. last_seen_at stops quiet stations from looking stale.
CREATE TABLE station_status_latest (
  station_id text PRIMARY KEY,
  reported_at timestamp,
  last_seen_at timestamp,
  bikes_available int,
  docks_available int,
  is_installed boolean,
  is_renting boolean,
  is_returning boolean
);

-- Average departures and arrivals computed from station_trips_by_day, used as model input and as the baseline to beat.
CREATE TABLE station_hourly_demand (
  station_id text,
  weekday tinyint,
  hour tinyint,
  avg_departures double,
  avg_arrivals double,
  PRIMARY KEY (station_id, weekday, hour)
);

-- Predictions from the per-station models, read by the dispatch board.
CREATE TABLE station_demand_forecast (
  station_id text,
  forecast_hour timestamp,
  predicted_departures double,
  predicted_arrivals double,
  PRIMARY KEY (station_id, forecast_hour)
) WITH CLUSTERING ORDER BY (forecast_hour DESC);
