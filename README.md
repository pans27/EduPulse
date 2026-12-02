# EduPulse | ECE1779 Final Project Report

**Team 26** · [Live dashboard](https://138-197-173-188.sslip.io/dashboard/) · [API documentation](https://138-197-173-188.sslip.io/docs) · [Video demo](#video-demo)

## Team Information

| Team member | Student number | Preferred email |
|---|---|---|
| Carla Pan | 1005884884 | carla.pan@mail.utoronto.ca |
| Byan Zhu | 1013970865 | baiyang.zhu@mail.utoronto.ca |
| Yuan Liu | 1013465386 | vianne.liu@mail.utoronto.ca |

## Motivation

Course materials often live across several sites. A broken assignment link or a recording that misses its release can affect an entire class before staff hear about it. When students each send an email about the same problem, staff have to sort through duplicated messages and students have no shared place to check the status.

## Objectives

EduPulse gives a course centralized place to register resources, see their status, and report issues. We aimed to confirm persistent outages without alerting on every transient failure, support scheduled releases and approved bearer-token checks, and notify stakeholders. We also aimed to make monitoring survive container restarts, and produce evidence that explains delays and outages.

## Technical Stack


| Component | Technology |
|---|---|
| Containerization and orchestration | Docker images, Docker Compose locally, and Docker Swarm in the cloud |
| Cloud infrastructure | DigitalOcean Droplets, Volumes, and Container Registry |
| Reverse proxy and TLS | Nginx and Let's Encrypt |
| API and dashboard | FastAPI, Uvicorn, and HTML/CSS/JavaScript |
| Workers and dispatcher | Python, asyncio, HTTPX, and asyncpg |
| Database and schema | PostgreSQL 18, Alembic, and SQLAlchemy |
| Email integration | DigitalOcean Functions and SendGrid |
| Observability | DigitalOcean Monitoring and Uptime |

```mermaid
flowchart LR
    Staff("Course staff")
    Students("Students")
    Uptime("DigitalOcean Uptime")

    subgraph Swarm["Docker Swarm · 3 DigitalOcean Droplets"]
        Nginx("Nginx<br/>HTTPS and WebSockets")
        API1("FastAPI 1")
        API2("FastAPI 2")
        API3("FastAPI 3")
        DB[("PostgreSQL 18<br/>Application state and queues")]
        Worker1("Check worker 1")
        Worker2("Check worker 2")
        Fake("Fake course site")
        Dispatcher("Email dispatcher")

        Nginx <--> API1
        Nginx <--> API2
        Nginx <--> API3
        API1 <--> DB
        API2 <--> DB
        API3 <--> DB
        DB <--> Worker1
        DB <--> Worker2
        Worker1 --> Fake
        Worker2 --> Fake
        DB <-->|Outbox| Dispatcher
    end

    Staff <--> Nginx
    Students <--> Nginx
    Uptime -.->|/health| Nginx
    DB --- Volume("DigitalOcean Volume")
    Worker1 -->|HEAD or GET| Sites("External course sites")
    Worker2 --> Sites
    Dispatcher --> Function("DigitalOcean Function") --> SendGrid("SendGrid")
    SendGrid --> Inbox("Email inboxes")

    classDef storage fill:#cdf7ee,stroke:#11756c,color:#124b48
    class DB,Volume storage
    style Swarm stroke-dasharray: 6 4
```

## Features

Students can report an issue from the course dashboard to request a recheck. Staff can follow the same resource status and receive an alert when the worker confirms an incident.

### How a check becomes an alert

1. Course staff register a URL and check interval. They can set an expected release time, or supply a bearer token for an endpoint that supports token-based access.
2. Workers poll for due resources and claim up to 10 per batch by default. PostgreSQL row locks with `FOR UPDATE SKIP LOCKED` let workers claim different rows. A 30-second lease allows work to be reclaimed if a worker dies, and a lease token rejects stale results. The HTTP request runs outside the database transaction.
3. The worker checks with `HEAD` and falls back to `GET` on HTTP 405 or 501. A successful response is **HEALTHY** or **DEGRADED** based on latency. Authentication failures can become **AUTH_REQUIRED** immediately. Other failures generally enter **SUSPECT** and are rechecked within 15 seconds or sooner when the configured interval is shorter. Three consecutive failures confirm **DOWN**, or **MISSING** for a scheduled resource still returning not found after release. A pre-release not-found result is expected and does not count toward an incident.
4. One PostgreSQL transaction records the result, advances the schedule, updates any incident, and queues recipient-specific email rows when needed. For **real-time updates**, the worker publishes state changes with `NOTIFY`. Each API replica sends fresh, authorized course snapshots over WebSockets, so reconnecting users can see the current status. The dashboard shows the check interval because live updates do not carry every change to the next scheduled check.
5. For **serverless email delivery**, the dispatcher claims outbox rows and invokes a bearer-authenticated DigitalOcean Function that calls SendGrid. The Function keeps the SendGrid key outside Swarm. Active course staff receive incident emails, and active students receive them if they opted in. The dispatcher retries transient failures with backoff. Delivery is **at least once**, so a crash after provider acceptance can result in another email with the same Message-ID.

### Course requirements and operational features

- **Containerization and local development.** Compose runs a local stack with automatic schema initialization, a controllable fake site, and a mail sink. This lets the team reproduce outages and inspect incident emails locally. The dispatcher reuses the worker image. See [Docker Compose](docker-compose.yml).
- **Cloud orchestration and load balancing.** Nginx forwards requests to the Swarm `api` service, whose virtual IP balances connections across API replicas. Workers claim different jobs from the shared queue, so increasing replicas can increase throughput. See the [Swarm stack](infra/swarm/stack.yml).
- **Persistent state.** The local named volume and the attached DigitalOcean Volume let EduPulse retain its PostgreSQL data when containers are replaced. The cloud bind mount prevents PostgreSQL from starting with an empty database on the Droplet if the Volume is unavailable. PostgreSQL and Nginx run on the manager, so losing that node still interrupts public access. See the [storage runbook](infra/swarm/README.md#postgresql-volume).
- **Security enhancements.** Course roles limit resource changes to authorized staff.
- Accounts use Argon2 password hashes and eight-hour sessions. PostgreSQL stores session token hashes, and logout revokes the session across API replicas. The cloud stack uses secure cookies over HTTPS.
- The API encrypts resource tokens with Fernet before writing to the credentials table. The API and worker share a Docker secret for the key. Tokens are write-only. A same-origin redirect can keep its bearer token, while a cross-origin HTTPS redirect drops it. Changing a resource URL clears the saved token unless staff supply a replacement.
- `GET /live` checks the API process for container health. `GET /health` also checks PostgreSQL and returns HTTP 503 if it is unavailable. This lets DigitalOcean Uptime detect dependency outages without making the container health check restart API replicas solely because PostgreSQL is unavailable.
- Operators can inspect worker and dispatcher JSON logs. The System health panel reads the admin-only `/api/metrics` endpoint for five-minute check throughput and failure rate, check and email queue lag, and recent terminal email failures. Check failure rate counts HTTP outcomes classified as errors, not found, or authentication failures. Incident rules apply separately. DigitalOcean monitors Droplet CPU, memory, disk and load, plus public uptime, latency, and certificate expiry. See the [monitoring setup and rehearsals](infra/swarm/README.md).

## User Guide

| Role | Steps |
|---|---|
| Administrator | Open **Administration**, create a course, then assign a registered user's email to the course as **Student** or **Course staff**. Under **Manage course members**, select a course to view members, change an existing course role, or remove a membership. Use **System health** to investigate stalled checks or email delivery. |
| Course staff | Select an assigned course and use **Register a resource**. Enter its name, URL, and check interval in seconds. Optionally enter an expected release using your local time or a bearer token. Use **Edit** to update settings or replace or remove a token. Use **Delete** only when you want to remove the resource and its associated history. |
| Student | Register with an email address, sign in, and ask an administrator to add you to the course. Select the course to see live resource states. Use **Report issue** on a resource and describe what you observed. The report advances the next check, and a request made during an in-flight check is retained for a follow-up. Enable **Email me about incidents in this course** to opt in. You can turn it off for future alerts. |

Students start opted out. Course roles apply only to the selected course. An administrator who wants to register or view a course's resources also needs the appropriate course membership. The [demo walkthrough](docs/demo-script.md) describes a longer demonstration of the system.

## Development Guide

### Environment Setup and Configuration

Install Docker Desktop or Docker Engine with Compose v2, plus Python 3 for generating the local encryption key. Run the following from the repository root. In PowerShell, use `if (!(Test-Path .env)) { Copy-Item .env.example .env }` for the first line, and use `py` in place of `python` if that is your launcher.

```bash
test -f .env || cp .env.example .env
python -c "from pathlib import Path; import base64, secrets; key = Path('secrets/resource_token_key'); key.parent.mkdir(exist_ok=True); key.exists() or key.open('xb').write(base64.urlsafe_b64encode(secrets.token_bytes(32)))"
docker compose up -d --build --wait
docker compose ps
docker compose logs migrate
```

The [local environment template](.env.example) supplies the database settings and fake-site control token. The key-generation command preserves an existing key. Keep that key with any backups of the local database, and keep both `.env` and the key out of Git. Real SendGrid credentials are unnecessary for local testing. **Credentials sent to TA** is a submission item awaiting team confirmation.

### Database Initialization

Compose waits for PostgreSQL to become healthy, runs `alembic upgrade head` in the one-shot `migrate` service, then starts the API, worker, and dispatcher. An exited migration container is expected after a successful run.

On a fresh local database, sign in with `admin@edupulse.example.com` and password `ece1779edupulse`. Compose sets `EDUPULSE_LOCAL_TESTING=1` for the demo seed, local HTTP cookies, and token checks over HTTP to the internal fake site. Swarm leaves that flag unset. Use addresses such as `student@example.com` for fixture accounts because special-use suffixes such as `.test` and `.local` are rejected.

### Storage Configuration

The `pgdata` named volume is mounted at `/var/lib/postgresql`. `docker compose down` stops the stack and retains the database. Removing the volume with `-v` erases local database data.

### Local Development and Testing

| Local service | URL |
|---|---|
| Dashboard | [http://localhost/dashboard/](http://localhost/dashboard/) |
| Administration | [http://localhost/dashboard/admin/](http://localhost/dashboard/admin/) |
| API health and Swagger UI | [http://localhost/health](http://localhost/health) and [http://localhost/docs](http://localhost/docs) |
| Fake site from the host | [http://localhost:8001/r/lecture5](http://localhost:8001/r/lecture5) |
| Local email sink | [http://localhost:8003/messages](http://localhost:8003/messages) |

Use `http://fake-site:8000/r/lecture5` when registering the URL in EduPulse. The worker resolves the Compose service name on its Docker network.

#### Verify the main workflows

1. **Health and migrations.** Request `/live` and `/health`. Expect both to return HTTP 200, and `/health` to include `"database":"ok"`. Check that the migration exited successfully with `docker compose ps -a migrate`.
2. **Permissions and live updates.** Create a course and assign the demo admin as staff. Register a second account in a private browser window and assign it as student. Register the internal fake lecture URL with a five-second check interval. Both views should reach **HEALTHY**. Switch the student's role to staff and check that the open dashboard gains staff controls. Switch back to student, then submit a report and confirm the worker rechecks the resource.
3. **Incident and recovery emails.** Opt the student in, then run `bash scripts/fake.sh set lecture5 server_error` from Bash or Git Bash. Expect the live state to progress through **SUSPECT** to **DOWN**. Inspect the mail sink for the incident alert to staff and the opted-in student. Run `bash scripts/fake.sh ok lecture5`, then wait for **HEALTHY** and the recovery email. Repeat with the student opted out to verify that newly queued alerts go only to staff. Track the specific resource and recipients if the sink already contains messages.
4. **Protected resource.** Register `http://fake-site:8000/r/token-protected` with `demo-resource-token`. Expect **HEALTHY**. Replace the token with a wrong value and expect **AUTH_REQUIRED**, then restore it and verify recovery. Resource responses in Swagger UI omit the token.
5. **Persistence.** Run `docker compose down` and then the startup command again. The course and resource should still be available. This verifies reuse of the local volume.

For automated unit tests with Python 3.12, create and activate a virtual environment, then run from the repository root:

```bash
python -m pip install -r services/api/requirements-test.txt -r services/worker/requirements.txt
cd services/api
python -m unittest discover -s tests -v
cd ../worker
python -m unittest discover -s tests -v
```

The worker store integration tests require `TEST_DATABASE_URL` pointing to a migrated, disposable PostgreSQL database. They claim due jobs and should be run against a dedicated test database. The [worker evaluation guide](evaluation/README.md) links to test cases, read-only SQL probes, and the scalability runner.

## Deployment Information

The deployed dashboard is at [https://138-197-173-188.sslip.io/dashboard/](https://138-197-173-188.sslip.io/dashboard/). The public [health endpoint](https://138-197-173-188.sslip.io/health) returned HTTP 200 with PostgreSQL healthy when checked on December 1, 2026. The Swarm stack is specified in [stack.yml](infra/swarm/stack.yml).

The [Swarm runbook](infra/swarm/README.md) covers provisioning, Volume attachment, secrets, TLS, and monitoring. [`scripts/deploy.sh`](scripts/deploy.sh) builds and pushes tagged images, deploys the stack from the manager, and checks migration completion and service convergence. The [Function deployment guide](functions/README.md) covers its environment and SendGrid setup. Back up the encryption key alongside PostgreSQL so restored credentials remain usable.

For a new production database, after migrations complete, find a running API task with `docker service ps edupulse_api --filter desired-state=running`. On its node, find the container ID with `docker ps --filter label=com.docker.swarm.service.name=edupulse_api` and run:

```bash
docker exec -it <api-container-id> /usr/local/bin/db-env.sh python -m app.provision_user admin@example.com --admin
```

Use the administrator's actual email address. The command prompts for a password, and the production stack leaves demo seeding disabled.

### Engineering evidence

| Experiment | Observed outcome and scope |
|---|---|
| Local outage and release checks | Three HTTP 500s confirmed **DOWN** in 31.59 seconds from the first observed failure. A scheduled resource with repeated 404s reached **MISSING** about 32.35 seconds after release. The tested intermittent 503 sequence produced no DOWN incidents. |
| Local scaling | With 200 resources and a configured 500 ms target delay, two workers completed in 8.79 s (22.74 checks/s) and four in 6.34 s (31.54 checks/s). These were single runs on local Compose. |
| Persistent state | After PostgreSQL container recreation with its volume, the test still had 203 check results, 3 incidents, and 25 resources. This verified container-level persistence. |
| Cloud rollout and worker-node loss | The Swarm rehearsal recorded 212 successful health requests during an API rolling update and 507 successful requests during a hard power-off of a worker node. The database and ingress remained on the manager during the worker-node test. |

See the [local evaluation results](evaluation/results.md) and [Swarm rehearsal results](infra/swarm/README.md#failover-rehearsal-digitalocean-2026-11-23) for methodology and limitations.

## AI Assistance & Verification (Summary)

We used AI assistance to scaffold and revise API and Compose integration, reason through worker and credential behavior, investigate runtime problems, and organize technical documentation. We reviewed the suggested changes against service boundaries, transaction behavior, and actual deployment configuration.

One representative mistake occurred during an AI-assisted rename of the notification helper. The replacement also changed PostgreSQL's `pg_notify` function name, which broke notifying writes whenever a channel was configured. The original mocked tests left the channel unset. We corrected the SQL call, added a channel-enabled regression test, and used a disposable PostgreSQL instance to exercise resource writes, incident closure, and WebSocket updates. We also checked bearer-token handling with mocked redirects and a real Compose flow that verified ciphertext in PostgreSQL and worker state changes after token replacement or removal.

The required AI interaction record belongs in `ai-session.md`. The team still needs to add the representative interaction excerpts before submission.

## Individual Contributions

| Team member | Contributions evidenced in Git |
|---|---|
| Carla Pan | Built the FastAPI and dashboard workflows, PostgreSQL-backed email accounts and sessions, and live course updates. Added admin membership management, staff resource editing and deletion, encrypted bearer-token support, student email preferences, and the liveness endpoint. Representative commits include `4759f57`, `bd5b67d`, `ad74fb9`, and `1fe634c`. |
| Byan Zhu | Built the core PostgreSQL schema and Alembic setup. Independently evaluated worker coordination, detection, release timing, persistence, and scaling, and contributed test scripts and evidence. See `2b210d9`, `b2849a0`, and `d51efa1`. |
| Yuan Liu | Built the monitoring worker and state machine, transactional outbox and dispatcher, fake site, Compose and Swarm infrastructure, Nginx and cloud monitoring, and DigitalOcean Function integration. Added deployment tooling, failover rehearsals, and application metrics. See `805be6a`, `f6e61f7`, `d19c99c`, `59a0368`, and `db06026`. |

## Lessons Learned and Concluding Remarks

Using PostgreSQL for scheduling, state, and the outbox kept the durability boundary clear. Leases made worker restarts recoverable, but the evidence also showed why scaling and recovery claims need precise measurements. The local benchmark improved with four workers, and the cloud worker-node rehearsal showed service recovery while the manager remained available.

Separating liveness from readiness made database interruptions visible without unnecessary API restarts. Testing against real PostgreSQL exposed a failure that mocked sessions missed. The project delivers a complete flow from registering a course resource to seeing a live status and receiving an incident alert, with clear limits around manager availability and email delivery.

## Video Demo

The 2–5 minute video URL is pending. The recording should show the deployed dashboard, the staff and student workflows, one incident and its email, and evidence from the Swarm services or PostgreSQL. Use the team's own narration and make the video accessible to the course staff.
