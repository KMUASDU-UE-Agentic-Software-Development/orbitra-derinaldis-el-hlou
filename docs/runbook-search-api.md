# Runbook — Search API

Owner: Search team — Service tier: 2 — Dashboards: "Search / Overview" in Grafana

The Search API answers product searches from a dedicated Elasticsearch cluster of three nodes. The cluster is operated with the Monitoring Platform team. SLOs: 99.9% availability, p95 < 300 ms (see the SLO catalog). Search latency multiplied by five is a SEV-2 (see the incident response process).

## Error ORB-7001 — Cluster health yellow or red

- **Yellow**: every primary shard is allocated, but at least one replica is not. Searches work, the cluster has lost redundancy. Open a ticket; page only if it lasts more than 1 hour.
- **Red**: at least one primary shard is not allocated, some searches return partial results. Page the Search on-call.

First commands: `GET _cluster/health` then `GET _cluster/allocation/explain`.

## Error ORB-7010 — Disk flood stage, writes blocked

Elasticsearch stops allocating shards on a node above 85% disk usage, moves shards away above 90%, and blocks writes on the indices of a node above 95% (flood stage). Searches keep working; new products are no longer indexed.

1. Free disk space: delete expired indices, or add disk to the node.
2. The write block is lifted automatically once usage drops back under the 90% threshold.
3. Never raise the thresholds to make the alert disappear: it only moves the problem.

## Error ORB-7020 — JVM heap pressure

The alert `search_api_heap_pressure_page` fires when heap usage stays above 85% for 10 minutes. Usual causes: very large aggregations, too many shards, a mapping that loads text fields in memory. Check the circuit breakers with `GET _nodes/stats/breakers` before restarting anything.

## Reindexing without downtime

Products live in a versioned index (`products-v12`, `products-v13`…) behind the alias `products`. A full reindex builds the next version, checks the document count, then moves the alias in one atomic call. Rolling back is moving the alias back to the previous version, which is kept for 7 days.
