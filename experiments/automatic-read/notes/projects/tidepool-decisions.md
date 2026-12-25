# Tidepool Decisions
## Timestamps
All timestamps are stored as UTC microseconds. The first version used local time and lost an hour of data at the clock change.
## Testing
Integration tests run against a real Postgres in a container. We stopped mocking the database after a migration passed in tests and failed in production.
## Migrations
Migrations are additive only. Dropping a column waits two releases.
