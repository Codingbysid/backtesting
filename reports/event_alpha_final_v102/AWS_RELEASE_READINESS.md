# AWS release readiness

No AWS resources were created and no schedules were enabled.

Local runtime bundle: `outputs/event_alpha_final/release_bundle.tar.xz`
Archive size: 45,972,032 bytes
SHA-256: `2c3205c777d2739d3d78ba1dabadc157defb4da116abd7aabfd0c70492c1217f`

The bundle restored the paper account with the original activation timestamp and $100,000 cash. Required warmup artifacts were present.

Scheduling configuration is in `deploy/event_alpha_final/schedules.json` with `America/New_York` and disabled phases at 09:45, 10:15, 16:35, and 17:00.

Docker is installed, but a container build was not required for the local filesystem restore check. Deployment remains blocked until full-pipeline parity passes and schedules are enabled in a separate step.
