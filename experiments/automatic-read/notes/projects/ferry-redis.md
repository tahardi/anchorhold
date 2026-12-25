# Ferry Redis Example
Runs Redis inside an enclave as a cache with sealed snapshots.
## Persistence
Snapshots are encrypted with a KMS key that is only released to the expected PCR values. AOF is off because the enclave has no disk.
