# Postgres Replication

Setup for the database pair at the club's booking site: one primary, one hot standby in another region.

## Streaming Replication

The standby connects to the primary with a replication user and streams the write-ahead log. On the primary set `wal_level = replica`, `max_wal_senders = 5`, and add a `pg_hba.conf` line for the standby's address with the replication database. Create a physical replication slot so the primary keeps WAL until the standby has it.

## Building the Standby

Stop the standby, empty its data directory, then run `pg_basebackup -h primary -D /var/lib/postgresql/16/main -U replicator -R -X stream -S standby1`. The `-R` flag writes `standby.signal` and the connection settings. Start it and check `pg_stat_replication` on the primary.

## Lag

Watch `replay_lag` in `pg_stat_replication`. Normal lag is under a second. Long reports on the standby can conflict with vacuum on the primary; `hot_standby_feedback = on` stops the cancellations but lets the primary bloat a little.

## Failover

Promote with `pg_ctl promote` or `SELECT pg_promote()`. Then point the app's connection string at the new primary and rebuild the old one as a standby. Never let both accept writes. We do failover by hand twice a year to make sure the steps still work.

## Backups Are Separate

A replica is not a backup: a bad DELETE replicates in under a second. Nightly base backups and WAL archiving to object storage still run.
