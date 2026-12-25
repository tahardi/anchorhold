# Ferry Build Workflow
Enclave images must be reproducible or the measurements change on every build.
## Reproducible images
Pin the base image by digest, set SOURCE_DATE_EPOCH, and strip Go build ids with -trimpath and -buildid=.
## CI
The runner needs the nitro-cli allocator configured with 2 CPUs and 4096 MB, or build-enclave hangs.
