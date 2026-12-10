-- Draft table definitions.
-- All day, weekday and hour values use America/Montreal local time.

CREATE KEYSPACE IF NOT EXISTS bixi
  WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};

USE bixi;

-- Each trip is stored twice, once as a departure and once as an arrival, so one read returns a station's full day.
CREATE TABLE IF NOT EXISTS station_trips_by_day (
  station_id text,
  day date,
  event_time timestamp,
  trip_id uuid,
  direction text,
  other_station_id text,
  duration_sec int,
  PRIMARY KEY ((station_id, day), event_time, trip_id)
);

CREATE TABLE IF NOT EXISTS stations (
  station_id text PRIMARY KEY,
  name text,
  latitude double,
  longitude double,
  capacity int,
  arrondissement text
);

-- Stores each reported change. reported_at is the feed's per-station last_reported time, so repeated polls overwrite the same row.
CREATE TABLE IF NOT EXISTS station_status_history (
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
CREATE TABLE IF NOT EXISTS station_status_latest (
  station_id text PRIMARY KEY,
  reported_at timestamp,
  last_seen_at timestamp,
  bikes_available int,
  docks_available int,
  is_installed boolean,
  is_renting boolean,
  is_returning boolean
);

-- The alerts in the newest system_alerts snapshot, in one partition. Each changed snapshot
-- deletes the partition one microsecond before writing its own alerts at the fetch time, so
-- the table holds exactly one snapshot's list and replaying an older one changes nothing.
CREATE TABLE IF NOT EXISTS system_alerts (
  feed text,
  alert_id text,
  type text,
  station_ids set<text>,
  summary text,
  description text,
  starts_at timestamp,
  ends_at timestamp,
  last_updated timestamp,
  PRIMARY KEY ((feed), alert_id)
);

-- Departures and arrivals per station and hour, from both trip years, used to train the shared model.
CREATE TABLE IF NOT EXISTS station_hourly_counts (
  station_id text,
  hour_start timestamp,
  departures int,
  arrivals int,
  PRIMARY KEY (station_id, hour_start)
);

-- Average departures and arrivals computed from station_hourly_counts, used as model input and as the baseline to beat.
CREATE TABLE IF NOT EXISTS station_hourly_demand (
  station_id text,
  weekday tinyint,
  hour tinyint,
  avg_departures double,
  avg_arrivals double,
  PRIMARY KEY (station_id, weekday, hour)
);

-- Predictions from the shared model, read by the dispatch board.
CREATE TABLE IF NOT EXISTS station_demand_forecast (
  station_id text,
  forecast_hour timestamp,
  predicted_departures double,
  predicted_arrivals double,
  PRIMARY KEY (station_id, forecast_hour)
) WITH CLUSTERING ORDER BY (forecast_hour DESC);

-- Average trips from one station to another by weekday and hour, from both trip years, so the planner reads one partition per origin.
CREATE TABLE IF NOT EXISTS station_pair_flows (
  origin_station_id text,
  weekday tinyint,
  hour tinyint,
  destination_station_id text,
  avg_trips double,
  PRIMARY KEY ((origin_station_id), weekday, hour, destination_station_id)
);

-- Truck moves planned by the dispatch agents, one partition per zone and day.
-- A model reviews each zone's plan after it is stored, and adds to each move's row whether it
-- keeps the move (review_verdict keep or drop), its order (review_rank, from 1, null when
-- dropped), a plain-language reason, the model ("rules" when none answered and the solver's
-- order stands) and the level the review was written at. They stay null until a review lands.
-- A keyspace created earlier gets them from the ALTER TABLE after this table.
CREATE TABLE IF NOT EXISTS dispatch_plans (
  zone text,
  day date,
  planned_at timestamp,
  move_id uuid,
  from_station_id text,
  to_station_id text,
  bikes int,
  reason text,
  consistency text,
  stale boolean,
  review_verdict text,
  review_rank int,
  review_reason text,
  review_model text,
  reviewed_at timestamp,
  review_consistency text,
  truck int,
  pickup_stop int,
  drop_stop int,
  PRIMARY KEY ((zone, day), planned_at, move_id)
) WITH CLUSTERING ORDER BY (planned_at DESC, move_id ASC);

-- Adds the review columns to a table created before they existed.
ALTER TABLE dispatch_plans ADD IF NOT EXISTS (review_verdict text, review_rank int,
  review_reason text, review_model text, reviewed_at timestamp, review_consistency text);

-- Adds each move's truck and the positions of its pickup and drop in that truck's route, from
-- the router shared by the live agents and the replay. Empty for awarded contract-net moves.
ALTER TABLE dispatch_plans ADD IF NOT EXISTS (truck int, pickup_stop int, drop_stop int);

-- Stations the anomaly agent flags as broken rather than busy. llm is false when the rules
-- alone reported it, and model names the model that decided and where it ran, local or hosted.
-- On a keyspace created earlier, add them with ALTER TABLE ... ADD llm boolean and ADD model text.
CREATE TABLE IF NOT EXISTS station_anomalies (
  day date,
  detected_at timestamp,
  station_id text,
  kind text,
  reason text,
  llm boolean,
  model text,
  PRIMARY KEY ((day), detected_at, station_id)
) WITH CLUSTERING ORDER BY (detected_at DESC, station_id ASC);

-- Zone leases for the agents and single-holder role leases, such as role:collector, for any
-- node's services. Every lease write is a lightweight
-- transaction (IF NOT EXISTS to claim, IF holder = ? to renew or release), and the TTL on
-- each write sets expiry. Rows named agent:<id> are plain TTL heartbeats, one per live agent,
-- written only by that agent and counted to share the zones fairly.
CREATE TABLE IF NOT EXISTS agent_leases (
  lease text PRIMARY KEY,
  holder text,
  acquired_at timestamp
);

-- Every node advertises the roles running on it and what it offers, such as a local model's
-- URL. Each role's process adds itself with a TTL, and each set or map element keeps its own
-- TTL, so a stopped role drops out on its own and a node with no live role disappears.
CREATE TABLE IF NOT EXISTS node_registry (
  node_id text PRIMARY KEY,
  roles set<text>,
  capabilities map<text, text>,
  seen_at timestamp
);

-- Contract-net tenders between zones. The call is the row with an empty bidder: posted_by is
-- the zone short at station_id, kind is "bikes" or "docks", and awarded_to and awarded_at are
-- set by a lightweight transaction, with award_reason saying why that bid won and award_model
-- naming the model that chose it, or "rules" if the nearest-bid rule chose. Each other row is one zone's bid from bid_station_id, with
-- bid_cost in metres, and bid_reason and bid_model saying why it offers that much and who set
-- it. Every row expires with the tender TTL.
-- Partitions are a Montreal day and a 10-minute bucket of that day (0 to 143) from posted_at,
-- and agents read only the buckets a live tender can be in. One partition per day collected
-- more tombstones from expired rows than Cassandra lets one read scan (100,000), so every read
-- failed. Short gc_grace_seconds and time-window compaction purge the expired rows sooner; the
-- rows are short-lived and written again each cycle, so a missed repair cannot lose anything.
-- On a keyspace created earlier, DROP TABLE dispatch_tenders first, since a primary key cannot
-- be altered and the tenders are throwaway.
CREATE TABLE IF NOT EXISTS dispatch_tenders (
  day date,
  bucket int,
  tender_id uuid,
  bidder text,
  posted_by text,
  kind text,
  station_id text,
  bikes int,
  posted_at timestamp,
  bid_station_id text,
  bid_bikes int,
  bid_cost double,
  bid_spare_trips int,
  bid_source_bikes int,
  bid_source_docks int,
  bid_source_net double,
  bid_reason text,
  bid_model text,
  awarded_to text,
  awarded_at timestamp,
  award_reason text,
  award_model text,
  PRIMARY KEY ((day, bucket), tender_id, bidder)
) WITH gc_grace_seconds = 3600
  AND compaction = {'class': 'TimeWindowCompactionStrategy',
    'compaction_window_unit': 'HOURS', 'compaction_window_size': 1};

-- Adds the award's reason and model to a table created before they existed.
ALTER TABLE dispatch_tenders ADD IF NOT EXISTS (award_reason text, award_model text);

-- Adds what a bid tells the awarding agent: its zone's truck trips left, and its station's
-- bikes, free docks and forecast net change this hour, to a table created before them.
ALTER TABLE dispatch_tenders ADD IF NOT EXISTS (bid_spare_trips int, bid_source_bikes int,
  bid_source_docks int, bid_source_net double);

-- Adds why a bidder offered what it did, and the model that set its offer, or "rules" for the
-- hold-back rule, to a table created before them.
ALTER TABLE dispatch_tenders ADD IF NOT EXISTS (bid_reason text, bid_model text);

-- Each agent's use of the model on one Montreal day, rewritten every few seconds, so any
-- node's board can show calls per minute, tokens, latency, cost and how often the rules
-- answered instead. Written at QUORUM, or at ONE when QUORUM fails, and consistency says
-- which. A restarted agent continues its counters, and its daily cost cap, from its row.
CREATE TABLE IF NOT EXISTS agent_ai_metrics (
  day date,
  agent text,
  updated_at timestamp,
  model text,
  consistency text,
  calls int,
  failures int,
  asks int,
  fallbacks int,
  prompt_tokens bigint,
  completion_tokens bigint,
  cost_usd double,
  calls_last_minute int,
  tokens_last_minute int,
  p50_ms double,
  p95_ms double,
  breaker_open boolean,
  calls_by_task map<text, int>,
  fallback_reasons map<text, int>,
  PRIMARY KEY ((day), agent)
);

-- Truck loans between zones, one row per truck lent for one UTC hour. A loan is claimed with a
-- lightweight transaction (INSERT ... IF NOT EXISTS) on (hour, lender, slot), so the same
-- truck is never lent twice. A lender with N trucks lends at most slots 0 to N - 2, so it
-- always keeps one. borrower is the zone that uses the truck until the hour ends, reason says
-- why, and model names the model that chose the lender, or "rules". Every row expires with the
-- hour, so the partition is read only while the hour lasts and is then dropped whole.
CREATE TABLE IF NOT EXISTS truck_loans (
  hour timestamp,
  lender text,
  slot int,
  borrower text,
  reason text,
  model text,
  loaned_at timestamp,
  PRIMARY KEY ((hour), lender, slot)
) WITH gc_grace_seconds = 3600
  AND compaction = {'class': 'TimeWindowCompactionStrategy',
    'compaction_window_unit': 'HOURS', 'compaction_window_size': 1};

-- What each zone's holder last saw of its zone in one UTC hour, rewritten every cycle, so the
-- holder of another zone short of trucks can pick a lender: the zone's trucks this hour, its
-- stations at risk, and the stations its own moves left short (unserved). Expires with the hour.
CREATE TABLE IF NOT EXISTS zone_needs (
  hour timestamp,
  zone text,
  trucks int,
  at_risk int,
  unserved int,
  reported_at timestamp,
  PRIMARY KEY ((hour), zone)
) WITH gc_grace_seconds = 3600
  AND compaction = {'class': 'TimeWindowCompactionStrategy',
    'compaction_window_unit': 'HOURS', 'compaction_window_size': 1};
