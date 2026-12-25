# Orchard Release Process
Tag from main, wait for the signing job, then publish the draft release.
## Signing
The macOS build is notarized with the team key. The key expires every March and the job fails with error 65 when it has.
## Rollback
Delete the update manifest first, otherwise clients keep downloading the bad build.
