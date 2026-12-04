# EduPulse AI Interaction Record

## Choosing revocable sessions for a replicated API

### Prompt

> why do we need signing key for auth, the mentioned api token that are encrypted are user provide api token for connecting to resource

### AI Response

Yes, the proposal’s encrypted API tokens are staff-provided credentials for monitored resources. The worker would decrypt one when it needs to authenticate to an external service.

The session signing key serves a different purpose. After EduPulse verifies a user’s Argon2 password, it issues a cookie containing the user’s ID and signs it. On later requests, the API verifies the signature so it can detect a forged or modified cookie, then reads the user’s current roles from PostgreSQL. Every Swarm API replica needs the same signing key so it can verify cookies issued by any replica.

We need the signing key because we chose signed cookies. An alternative is to put a random session ID in the cookie and look it up in a PostgreSQL sessions table. That would remove the need for a session signing key and let logout invalidate the session server-side. Either approach keeps resource API token encryption separate.

### What Your Team Did With It

We questioned the earlier signing-key design because we wanted immediate revocation across replicas. A shared session table met that requirement using PostgreSQL, which the API already depended on. The accepted trade-off was a database lookup for authenticated requests.

## AI review on PR branch

### Prompt

> check on the deploy script in infra/deploy-script branch, are there any problem or comment on the script

### AI Response

I reviewed `infra/deploy-script` at `55530b0`. I’d fix three issues before relying on it for the demo deployment.

1. **Build failures don’t stop deployment** (`scripts/deploy.sh:27–33`). The script launches builds in the background and calls `wait` without PIDs. I reproduced that Bash can return success even when a background job fails. There’s already a concrete failure on this branch: it tries to build `services/mail-sink`, which exists on `feat/worker` but is absent from `infra/deploy-script`, and the current Swarm stack doesn’t use it. Build only the images the stack uses and check each build’s exit status before contacting the manager.

2. **The script can report success after a failed or incomplete rollout** (`scripts/deploy.sh:41–54`). Both polling loops continue after their deadlines. The replica count can look healthy while old tasks are still serving or after an automatic rollback. The final `/health` check only confirms database connectivity. Exit nonzero if the migration job fails or times out, and verify that the requested image is running on the expected replicas before declaring success.

3. **The migration runs alongside the rollout** (`scripts/deploy.sh:37–47`). The script submits the entire stack before waiting for Alembic, so new API and worker tasks can start against the old schema. Run and verify the migration before updating those services, or explicitly require migrations to be compatible with both versions during rollout. The documented image rollback also leaves the database at its migrated revision.

One smaller fix: make the final health URL configurable. `MANAGER` can point to another host, but the script still probes the hardcoded demo hostname.

This was a source review and local Bash check. I didn’t run the deployment or change the branch.

### What Your Team Did With It

- All suggestions are valid, We fixed the major issues mentioned, failed build should stop the script, and migration should run before other services starts.

## Separating liveness from database readiness

### Prompt

> While the database is down, `/health` returns 503, so Swarm restarts all 3 API replicas. They recover on their own, but the restarts aren't needed. Would a liveness-only healthcheck for the container, with the database check kept on `/health` (or a `/ready` endpoint) be a good choice?

### AI Response

The AI added `/live` as a process-only probe for the API container and kept `/health` as the database-aware endpoint. This gave Swarm a way to detect an unresponsive API process while preserving visibility into database outages for external monitoring.

### What Your Team Did With It

- We kept both endpoints because the restart decision and the public health signal answer different questions. A probe that checks PostgreSQL can flag a service outage, but restarting a working API replica cannot restore its database.
- We tested the distinction by simulating a database connection failure. `/live` returned HTTP 200 without opening a database connection, and `/health` returned HTTP 503. We also checked that the API image uses `/live` for its container health check and the DigitalOcean uptime configuration documents `/health`.
