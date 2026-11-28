# Data

Raw data only. Files here are unmodified source data and are not tracked by git.

|Folder|Contents|Source|
|-|-|-|
|`raw/gbfs/`|Live feed snapshots, written by the `gbfs-feed-collector` container|<https://gbfs.velobixi.com/gbfs/2-2/gbfs.json>|
|`raw/trip_history/`|BIXI trip archive, placed here by hand: `DonneesOuvertes2026_0102030405060708.zip`, with its CSV extracted beside it|<https://bixi.com/en/open-data/>|

## GBFS Snapshot Format

Files are stored as `raw/gbfs/<feed>/date=YYYY-MM-DD/hour=HH.jsonl.gz`, with dates and hours in UTC. A collector on a cluster node adds its node, as `hour=HH.node=node-N.jsonl.gz`, so an hour recorded partly on two nodes keeps both parts. Readers merge the parts of an hour in fetch order.

Each line is one snapshot, written only when the feed's `data` object has changed:

|Field|Meaning|
|-|-|
|`fetched_at`|UTC time the collector received the response|
|`feed`|Feed name from the GBFS manifest|
|`last_updated`|The feed's own `last_updated` value|
|`ttl`|The feed's own `ttl` value|
|`payload`|The complete feed response, unmodified|
