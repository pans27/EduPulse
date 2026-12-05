# EduPulse | ECE1779 Final Project Report

**Team 26** · [Live dashboard](https://138-197-173-188.sslip.io/dashboard/) · [API documentation](https://138-197-173-188.sslip.io/docs) · [Video demo](#video-demo)

## Team Information

| Team member | Student number | Preferred email |
|---|---|---|
| Carla Pan | 1005884884 | carla.pan@mail.utoronto.ca |
| Baiyang (Byan) Zhu | 1013970865 | baiyang.zhu@mail.utoronto.ca |
| Yuan Liu | 1013465386 | vianne.liu@mail.utoronto.ca |

## Motivation

Course materials often live across several sites. A broken assignment link or a recording that misses its release can affect an entire class before staff hear about it. When students each send an email about the same problem, staff have to sort through duplicated messages, and students have no shared place to check the status. Piazza posts from this term asking where a handout or recording went were the starting point for this project.
【Course materials are often hosted on different websites. When an assignment link is broken or a lecture recording is not available on time, course staff may not notice the problem until students report it. Several students may send emails about the same issue, while others may not know whether it has already been reported.During this semester, we noticed several Piazza posts asking about missing handouts or lecture recordings. This gave us the idea of developing EduPulse.】

## Objectives

EduPulse gives a course a centralized place to register resources, see their status, and report issues.【EduPulse provides a shared platform where course staff can register resources and students can check their availability and report issues.】 We aimed to:

- confirm persistent outages without alerting on every transient failure;
- support scheduled releases and approved bearer-token checks;
- notify course staff, and students who opt in, when an incident opens and when it closes;
- keep monitoring correct when containers or nodes fail, without losing state or alerts;
- produce measured evidence for detection time, failover and scaling, including the limits of what an HTTP check can tell.

## Technical Stack

| Component | Technology |
|---|---|
| Containerization and orchestration | Docker images, Docker Compose locally, and Docker Swarm in the cloud |
| Cloud infrastructure | DigitalOcean Droplets (1 manager, 2 workers), Volumes, and Container Registry |
| Reverse proxy and TLS | Nginx and Let's Encrypt |
| API and dashboard | FastAPI, Uvicorn, and HTML/CSS/JavaScript |
| Workers and dispatcher | Python, asyncio, HTTPX, and asyncpg |
| Database and schema | PostgreSQL 18, Alembic, and SQLAlchemy |
| Email integration | DigitalOcean Functions and SendGrid |
| Observability | DigitalOcean Monitoring and Uptime, structured JSON logs, and an admin metrics endpoint |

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

PostgreSQL is the only stateful component. It holds application state, the check queue, and the email outbox, and it fans out live updates with `LISTEN/NOTIFY`. Every other container can be replaced at any time.

## Features

Staff register course resources and follow their status. Students follow the same status, report issues, and can opt in to incident emails. An incident opens only after the worker confirms a failure, and everyone who should know is told when it opens and when it closes.

### How a check becomes an alert

1. Course staff register a URL and check interval. They can set an expected release time, or supply a bearer token for an endpoint that supports token-based access.
2. Workers poll for due resources and claim up to 10 per batch by default. PostgreSQL row locks with `FOR UPDATE SKIP LOCKED` let workers claim different rows. A 30-second lease allows work to be reclaimed if a worker dies, and a lease token rejects stale results. The HTTP request runs outside the database transaction.
3. The worker checks with `HEAD` and falls back to `GET` on HTTP 405 or 501. A successful response is **HEALTHY** or **DEGRADED** based on latency. HTTP 401 or 403, or a redirect to a login path, becomes **AUTH_REQUIRED** immediately. Other failures enter **SUSPECT** and are rechecked within 15 seconds, or sooner when the configured interval is shorter. Three consecutive failures confirm **DOWN**, or **MISSING** for a scheduled resource still returning not found after its release. A pre-release not-found result is expected and does not count toward an incident.
4. One PostgreSQL transaction records the result, advances the schedule, opens or closes the incident, and queues one email row per recipient. The worker then publishes the change with `NOTIFY`.
5. Each API replica pushes a fresh course snapshot over WebSockets, and the dispatcher sends the queued emails through a DigitalOcean Function.

### Advanced features

We implemented three advanced features, each with a stated trade-off and a test behind it.

| Feature | How it works | Trade-off and evidence |
|---|---|---|
| **Real-time updates** | The worker sends `NOTIFY` with only the resource ID. Every API replica listens, reads the committed state, and pushes an authorized course snapshot to its WebSocket clients. A reconnecting browser receives the current snapshot, so missed messages are not lost. | Using PostgreSQL instead of Redis avoids another service and stays under the 8,000-byte NOTIFY payload limit, at the cost of a throughput ceiling at large scale. In the live demo, two browsers connected to different API replicas both changed state without a reload. |
【When a resource changes state, the worker sends a `NOTIFY` message containing its ID. All API replicas listen for these messages and read the updated data from PostgreSQL. They then send the course data through WebSockets to the clients that have permission to view it. If a browser loses its connection, it receives the latest course data when it reconnects.
We were already using PostgreSQL, so we decided not to introduce Redis just for live updates. Sending only the resource ID also keeps the message below the 8,000-byte NOTIFY payload limit. However, PostgreSQL may limit the throughput if the system grows much larger. During the live demo, we had two browsers connected to different API replicas. Both dashboards updated without needing to refresh the page.】
| **Serverless email through an external service** | Alerts are written to a transactional outbox in the same transaction as the state change. The dispatcher claims rows with a lease and calls a bearer-authenticated DigitalOcean Function, which sends through SendGrid. The SendGrid key lives only in the Function, outside the Swarm. | An alert exists if and only if its state change committed, so none is lost between commit and send. Delivery is **at least once**: the crash test below shows that a crash after SendGrid accepts an email resends it with the same Message-ID. |
| **Security enhancements** | Argon2 password hashes, eight-hour sessions stored as token hashes, and logout that revokes the session on every replica. Course roles limit resource changes to staff. Resource bearer tokens are encrypted with Fernet before they are stored, are write-only through the API, and are dropped on cross-origin redirects. The key and database credentials are Docker secrets, and Nginx serves HTTPS with Let's Encrypt certificates. | A student gets HTTP 403 on staff actions. The certificate, the HTTP-to-HTTPS redirect, refused TLS 1.1, and certificate renewal were checked on the deployment (see the [HTTPS checks](infra/swarm/README.md#https-checks-2026-11-22)). |

### Core requirements

- **Containerization and local development.** Compose runs a local stack with automatic schema migration, a controllable fake site, and a mail sink, so outages and incident emails can be reproduced locally. The dispatcher reuses the worker image. See [Docker Compose](docker-compose.yml).
- **PostgreSQL with persistent storage.** We run PostgreSQL ourselves in a container rather than using a managed database, as the project requires. In the cloud its data directory is a bind mount onto an attached DigitalOcean Volume. If the Volume is not mounted, PostgreSQL refuses to start rather than starting with an empty database. See the [storage runbook](infra/swarm/README.md#postgresql-volume).
- **Orchestration with Docker Swarm.** The [stack file](infra/swarm/stack.yml) declares 3 API replicas, 2 workers, 1 dispatcher and node-label placement: PostgreSQL and Nginx on the manager, application services on the two worker nodes. Nginx forwards to the Swarm `api` service, whose virtual IP balances connections across replicas. Workers claim different jobs from the shared queue, so adding replicas adds throughput. API updates start the new replica first and roll back automatically.
- **Monitoring and observability.**
  - `GET /live` checks only the API process and is used for container health. `GET /health` also queries PostgreSQL and returns HTTP 503 if it is unavailable.
  - DigitalOcean Uptime checks `/health` from three regions, so one check covers Nginx, the API and PostgreSQL. Seven alert rules email the team: CPU above 80%, memory above 85%, disk above 80%, load above 2 on all three nodes, plus uptime down, latency above 1 s, and a certificate expiring within 14 days. See [monitoring](infra/swarm/README.md#8-monitoring).
  - Every check, state change and email send is one structured JSON log line.
  - The admin **System health** panel reads `/api/metrics`: five-minute check throughput and failure rate, check and email queue lag, and emails that failed in the last 24 hours.

## User Guide

| Role | Steps |
|---|---|
| Administrator | Open **Administration**, create a course, then assign a registered user's email to the course as **Student** or **Course staff**. Under **Manage course members**, select a course to view members, change an existing course role, or remove a membership. Use **System health** to investigate stalled checks or email delivery. |
| Course staff | Select an assigned course and use **Register a resource**. Enter its name, URL, and check interval in seconds. Optionally enter an expected release in your local time, or a bearer token. Use **Edit** to update settings or to replace or remove a token. Use **Delete** only when you want to remove the resource and its history. |
| Student | Register with an email address, sign in, and ask an administrator to add you to the course. Select the course to see live resource states. Use **Report issue** on a resource and describe what you observed. The report moves the next check forward, and a report made during an in-flight check is kept for a follow-up check. Enable **Email me about incidents in this course** to opt in, and turn it off to stop future alerts. |

Students start opted out. Course roles apply only to the selected course. An administrator who wants to register or view a course's resources also needs a course membership. The [demo walkthrough](docs/demo-script.md) describes a longer demonstration.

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

The [local environment template](.env.example) supplies the database settings and the fake-site control token. The key-generation command keeps an existing key. Keep that key with any backup of the local database, and keep both `.env` and the key out of Git. Real SendGrid credentials are not needed locally: Compose sends email to the mail sink.

### Database Initialization

Compose waits for PostgreSQL to become healthy, runs `alembic upgrade head` in the one-shot `migrate` service, then starts the API, worker, and dispatcher. An exited migration container is expected after a successful run.

On a fresh local database, sign in with `admin@edupulse.example.com` and password `ece1779edupulse`. Compose sets `EDUPULSE_LOCAL_TESTING=1` for the demo seed, local HTTP cookies, and token checks over HTTP to the internal fake site. Swarm leaves that flag unset. Use addresses such as `student@example.com` for fixture accounts, because special-use suffixes such as `.test` and `.local` are rejected.

### Storage Configuration

The `pgdata` named volume is mounted at `/var/lib/postgresql`. `docker compose down` stops the stack and keeps the database. Removing the volume with `-v` erases local data.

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

1. **Health and migrations.** Request `/live` and `/health`. Both should return HTTP 200, and `/health` should include `"database":"ok"`. Check that the migration exited successfully with `docker compose ps -a migrate`.
2. **Permissions and live updates.** Create a course and assign the demo admin as staff. Register a second account in a private browser window and assign it as student. Register the internal fake lecture URL with a five-second check interval. Both views should reach **HEALTHY**. Switch the student's role to staff and check that the open dashboard gains staff controls. Switch back to student, then submit a report and confirm the worker rechecks the resource.
3. **Incident and recovery emails.** Opt the student in, then run `bash scripts/fake.sh set lecture5 server_error` from Bash or Git Bash. The live state should move through **SUSPECT** to **DOWN**. The mail sink should hold the incident alert for staff and the opted-in student. Run `bash scripts/fake.sh ok lecture5`, then wait for **HEALTHY** and the recovery email. Repeat with the student opted out to check that new alerts go only to staff.
4. **Protected resource.** Register `http://fake-site:8000/r/token-protected` with `demo-resource-token`. Expect **HEALTHY**. Replace the token with a wrong value and expect **AUTH_REQUIRED**, then restore it and check recovery. Resource responses in Swagger UI omit the token.
5. **Persistence.** Run `docker compose down` and then the startup command again. The course and resource should still be there.

For the unit tests with Python 3.12, create and activate a virtual environment, then run from the repository root:

```bash
python -m pip install -r services/api/requirements-test.txt -r services/worker/requirements.txt
cd services/api
python -m unittest discover -s tests -v
cd ../worker
python -m unittest discover -s tests -v
```

The worker store integration tests need `TEST_DATABASE_URL` pointing to a migrated, disposable PostgreSQL database, because they claim due jobs. The [worker evaluation guide](evaluation/README.md) links to the test cases, read-only SQL probes, and the scalability runner.

## Deployment Information

The deployed dashboard is at [https://138-197-173-188.sslip.io/dashboard/](https://138-197-173-188.sslip.io/dashboard/). The public [health endpoint](https://138-197-173-188.sslip.io/health) returned HTTP 200 with PostgreSQL healthy on December 1, 2026. The Swarm stack is defined in [stack.yml](infra/swarm/stack.yml).

The [Swarm runbook](infra/swarm/README.md) covers provisioning, Volume attachment, secrets, TLS, and monitoring. [`scripts/deploy.sh`](scripts/deploy.sh) builds and pushes images tagged with the Git commit, deploys the stack from the manager, and checks migration completion and service convergence. The [Function deployment guide](functions/README.md) covers its environment and SendGrid setup. Back up the encryption key with PostgreSQL so restored credentials stay usable. [`scripts/demo.sh`](scripts/demo.sh) wraps the operator commands used in the live demo: it breaks or fixes the fake site, kills an API container, replaces the PostgreSQL container, and reads the logs. It never changes EduPulse's own state.

For a new production database, after migrations complete, find a running API task with `docker service ps edupulse_api --filter desired-state=running`. On its node, find the container ID with `docker ps --filter label=com.docker.swarm.service.name=edupulse_api` and run:

```bash
docker exec -it <api-container-id> /usr/local/bin/db-env.sh python -m app.provision_user admin@example.com --admin
```

Use the administrator's real email address. The command prompts for a password, and the production stack leaves demo seeding disabled.

### Engineering evidence

| Experiment | Where | Observed outcome |
|---|---|---|
| Outage detection | Local | Three HTTP 500s confirmed **DOWN** 31.59 s after the first observed failure. A resource returning 503 on every third request never reached DOWN. A scheduled resource still returning 404 after release reached **MISSING** about 32.35 s after its release time. |
| Outage and recovery, end to end | Cloud, Dec 1 | With a 10 s check interval, **DOWN** came 20 s after the first 404. The 4 alert emails were sent 5 s later, all on the first attempt. After the fix, **HEALTHY** and 4 recovery emails followed within 11 s. |
| Login wall | Local | A resource that redirects (302) to `/login`, which answers **200**, was classified **AUTH_REQUIRED** and opened an incident, rather than being reported healthy. |
| Email delivery | Local | 3 alert emails were sent 50 ms after the state change committed. With 2 forced mail failures, both emails were resent after 10 s and delivered. With two dispatchers sharing 300 emails (160 and 140), none was sent twice. |
| Dispatcher crash after send | Local | The dispatcher was made to exit after the mail service accepted 3 emails but before marking them sent. The rows stayed `pending` with their lease. About 32 s later, after the lease expired, a new dispatcher resent all 3 (`attempts=2`) and marked them sent. The mail sink received 6 messages and dropped the 3 repeats by Message-ID. **No alert was lost.** |
| Duplicate at a real inbox | Gmail, Nov 27 | A resend with the same Message-ID appeared **twice** in Gmail, so real inboxes do not drop duplicates. The guarantee is "never lost, rarely duplicated", and a duplicate is identifiable by its Message-ID. |
| Worker crash | Cloud, Nov 23 | A worker killed 2 s into an 8 s check held its lease for 30 s. The other worker then claimed the resource and recorded the result 37 s after the kill. |
| API rolling update and node loss | Cloud, Nov 23 | 212 of 212 health requests succeeded during a rolling API update, 507 of 507 during a hard power-off of a worker node, and 224 of 224 during the rebalance afterwards. Swarm marked the node down after 6 s, rescheduled the worker and dispatcher at 13 s, and restored the third API replica at 22 s. |
| API container kill | Cloud, Dec 1 | `docker kill` of one API replica: Swarm was back to 3/3 in 18 s, and every `/health` request during the gap answered 200. |
| Persistence | Cloud, Nov 22 and Dec 1 | A new PostgreSQL container on the same Volume kept every row: 62,216 check results, 66 emails, 9 incidents and 4 users before and after on Dec 1, with `/health` returning 503 for about 6 s. A full manager reboot kept all data, and `/health` was healthy again after 52 s. |
| Worker scaling | Local | With 2,000 resources and a 500 ms simulated delay, 3 runs per configuration: 2 workers averaged 28.97 checks/s (SD 0.18), and 4 workers averaged 55.60 checks/s (SD 0.47), a 92% increase. Mean HTTP latency was unchanged (562 ms and 564 ms), so the gain came from parallelism. |

Local results are in [evaluation/results.md](evaluation/results.md), and cloud rehearsals in the [Swarm runbook](infra/swarm/README.md#failover-rehearsal-digitalocean-2026-11-23-images-from-ccdc62e).

**Known limits.**

- PostgreSQL and Nginx run on the manager, so losing the manager node interrupts the service. The node-loss test above powered off a worker node.
- An HTTP check sees status codes and redirects, not content. A login page served at the resource's own URL without a redirect, or a page that loads but has the wrong file, still looks healthy.
- Email is at least once. After a dispatcher crash, a recipient can see the same alert twice.

## AI Assistance & Verification (Summary)

We used AI assistance to scaffold and revise the API and Compose integration, reason through worker, outbox and credential behavior, investigate runtime problems, and organize documentation and the presentation. We checked suggested changes against service boundaries, transaction behavior and the actual deployment, and we kept claims only when a test or a measurement supported them.

- **A broken rename.** An AI-assisted rename of the notification helper also renamed PostgreSQL's `pg_notify` function, which broke every notifying write whenever a channel was configured. The mocked tests left the channel unset, so they passed. We fixed the SQL call, added a channel-enabled regression test, and used a disposable PostgreSQL instance to exercise resource writes, incident closure and WebSocket updates.
- **An overstated guarantee.** An AI-drafted explanation claimed that resent emails would be deduplicated by Message-ID at the recipient. The cloud test on Nov 27 showed Gmail displaying both copies. We corrected the slides, code comments and this report to say "never lost, possibly duplicated".
- **Bearer tokens.** We checked token handling with mocked redirects and with a real Compose flow that verified ciphertext in PostgreSQL and the worker's state after token replacement or removal.

See the [AI interaction record](ai-session.md) for the prompts, responses, and verification from three representative sessions.

## Individual Contributions

| Team member | Contributions evidenced in Git |
|---|---|
| Carla Pan | Built the FastAPI and dashboard workflows, PostgreSQL-backed accounts and sessions, and live course updates. Added admin membership management, staff resource editing and deletion, encrypted bearer-token support, student email preferences, and the liveness endpoint. Wrote the first draft of this report and the AI interaction record. Representative commits: `4759f57`, `bd5b67d`, `ad74fb9`, `1fe634c`, `5105f7a`, `c71a00d`. |
| Baiyang (Byan) Zhu | Built the core PostgreSQL schema and Alembic setup that the worker runs on, and worked on the check worker with Yuan. Independently evaluated worker coordination, detection, release timing, persistence, scaling and the login-wall case, including the repeated 2,000-resource scalability runs, and contributed the test scripts and evidence. Representative commits: `2b210d9`, `b2849a0`, `d51efa1`, `3e8bf23`. |
| Yuan Liu | Built the check worker with Byan, the state machine, the transactional outbox and dispatcher, the fake site, the Compose and Swarm infrastructure, Nginx and cloud monitoring, and the DigitalOcean Function integration. Added deployment and demo tooling, the monitoring setup script, failover and crash rehearsals, and application metrics, and recorded the video demo. Representative commits: `805be6a`, `f6e61f7`, `d19c99c`, `59a0368`, `db06026`. |

## Lessons Learned and Concluding Remarks

Using PostgreSQL for scheduling, state, the outbox and live-update fan-out kept the durability boundary in one place. One transaction decides what happened, and everything else (WebSocket pushes, emails, metrics) reads what that transaction committed. Leases made worker and dispatcher crashes recoverable without coordination between replicas, at the cost of a recovery delay equal to the lease.

Testing changed several of our claims. Real PostgreSQL exposed a failure that mocked sessions missed. A real inbox showed that "deduplicated" was only true for our mail sink. Repeated scaling runs replaced a single-run figure with a mean and a standard deviation. Separating liveness from readiness made database outages visible to DigitalOcean without restarting healthy API replicas.

EduPulse delivers the full path from registering a course resource to seeing a live status and receiving an alert, on a three-node Swarm with self-managed persistent storage. Its main limits are stated above: the manager is a single point of failure, HTTP checks cannot see content, and email is at least once.

【## Lessons Learned and Concluding Remarks

One important decision we made was to use PostgreSQL for several parts of the system, including scheduling, resource states, the email outbox and live updates. This made it easier to keep the data consistent across different services. We could save the related changes in one transaction and use the committed data for dashboard updates, emails and metrics. Workers and dispatchers could also recover unfinished tasks without communicating directly with other replicas. The downside of using leases is that recovery has to wait until the existing lease expires.

Some of the problems we encountered only became clear when we tested the system outside our mocked environment. For example, the notification issue did not appear in our mocked tests but caused errors when we used a real PostgreSQL database. We also found that the duplicate email handling in our local mail sink did not reflect what actually happened in Gmail.

For the worker scaling test, we initially had results from a single run. We later repeated the tests for each configuration and calculated the mean and standard deviation to get a more reliable comparison. Another useful change was separating the liveness and readiness checks. This allowed DigitalOcean to detect a database outage without causing healthy API containers to restart unnecessarily.

The final version of EduPulse runs on a three-node Docker Swarm cluster with a self-managed PostgreSQL database and persistent storage. Course staff can register resources, and students can follow their status and receive incident notifications. We tested the system both locally and on DigitalOcean.

There are still limitations. In particular, the manager node is a single point of failure. The worker cannot tell whether the content of a resource is correct based on its HTTP response alone. Email notifications may also be delivered more than once if the dispatcher crashes at certain points during processing.】

## Video Demo

**Video: [https://youtu.be/DVkULiQwIHQ](https://youtu.be/DVkULiQwIHQ)** (4 min 40 s, unlisted on YouTube)

The video runs on the deployed system. It shows the staff and student workflows, a live outage moving from SUSPECT to DOWN with its alert and recovery emails, Swarm replacing a killed API container, the PostgreSQL container replaced with its data intact, the worker logs and DigitalOcean monitoring, and the advanced features.
