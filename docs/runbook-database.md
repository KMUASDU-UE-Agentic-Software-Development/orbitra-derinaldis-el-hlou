# Runbook — PostgreSQL databases

Owner: Platform Engineering — Dashboards: "Databases / Overview" in Grafana

Each Tier-1 service has its own PostgreSQL cluster: `payments-ledger`, `checkout`, `identity`. Each cluster has one primary and two replicas in different zones. Read-only queries may go to the replicas; every write goes to the primary.

## Error ORB-9001 — Replication lag

Symptom: a replica is more than 30 seconds behind its primary; alert `db_replication_lag_page`.

1. The service stops sending reads to the lagging replica automatically. Check that it did in the "Read routing" panel.
2. Look for a long-running transaction or a large batch on the primary.
3. Never promote a lagging replica by hand: the data it misses would be lost.

## Error ORB-9010 — Primary failover

When the primary is unhealthy for 30 seconds, the cluster manager promotes a healthy replica automatically. Applications reconnect within about one minute.

After a failover on `payments-ledger`, watch the Payments API dashboard for `ORB-5002` ledger write conflicts for 30 minutes (see the Payments API runbook). A manual failover (`dbctl failover <cluster>`) is only done by Platform Engineering.

## Error ORB-9020 — Connection pool exhausted

Symptom: requests wait for a database connection; alert `db_pool_exhausted_page`. The usual cause is a deployment that opened more connections than planned. Roll back the last deployment before raising the pool size.

## Backups

Full backups run every night, plus continuous archiving of the transaction log. A restore test is run every quarter on each Tier-1 cluster. Restore requests go through a ticket to Platform Engineering.
