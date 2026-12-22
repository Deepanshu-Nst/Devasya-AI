# ruff: noqa: E501
"""Synthetic company: engineering documents."""

from devasya_ml.evaluation.corpus.dsl import Q, page

PAGES = [
    page(
        "beacon-architecture",
        "Beacon fleet manager: architecture",
        "engineering",
        """
# Beacon architecture
Beacon assigns tasks to robots and tracks their health across a warehouse. {overview}
## Services
- Gateway: terminates gRPC connections from robots and authenticates them with device certificates. {gateway}
- Scheduler: assigns tasks to robots with a 500 millisecond auction cycle. {scheduler}
  - Each idle robot bids with its distance and battery level. {scheduler-bids}
  - The cheapest bid wins, ties go to the robot idle the longest. {scheduler-ties}
- Telemetry ingest: writes robot events to TimescaleDB. {telemetry}
- Map service: stores the warehouse floor plan and the no-go zones. {map}
## Infrastructure
- Messaging between services uses NATS JetStream. {broker}
- PostgreSQL 16 stores configuration; Redis is used only for short-lived locks. {datastores}
- Everything runs on Kubernetes in two regions, eu-west and us-east. {regions}
## Targets
The p95 task assignment latency target is 200 milliseconds. {slo}
""",
    ),
    page(
        "adr-001-message-broker",
        "ADR 001: message broker",
        "engineering",
        """
# ADR 001: choose a message broker
Status: superseded by ADR 014 on 8 April 2025. {status}
## Decision
Beacon services communicate through RabbitMQ 3.12 using quorum queues. {decision}
## Reasons
- The team already operated RabbitMQ for the previous product. {reason-familiar}
- Quorum queues gave durable delivery for task assignments. {reason-durable}
## Consequences
Operators must monitor disk alarms, because a disk alarm blocks publishers. {consequence}
""",
    ),
    page(
        "adr-014-nats-jetstream",
        "ADR 014: move Beacon to NATS JetStream",
        "engineering",
        """
# ADR 014: migrate from RabbitMQ to NATS JetStream
Status: accepted on 8 April 2025. Supersedes ADR 001. {status}
## Decision
Beacon moves its message broker from RabbitMQ to NATS JetStream; the migration must finish by 30 September 2025. {decision}
## Reasons
- The March 2025 stall showed that a RabbitMQ failover can block the scheduler for tens of minutes. {reason-stall}
- Load tests reached five times the message throughput on the same hardware. {reason-throughput}
## Alternatives rejected
- Kafka: too heavy to operate for a team of this size. {kafka}
- Staying on RabbitMQ with larger disks: does not remove the failover pause. {stay}
""",
    ),
    page(
        "runbook-deploy-beacon",
        "Runbook: deploy Beacon to production",
        "engineering",
        """
# Deploying Beacon
Deployments run in the Forge pipeline. {intro}
## Rules
- No production deploys after 15:00 on Fridays. {freeze}
- Every production deploy needs two reviewers. {reviewers}
## Steps
1. Merge to main and wait for the Forge build to finish. {step-merge}
2. Start the canary with the command below; it routes 10 percent of traffic for 30 minutes. {step-canary}
$ deploy beacon --env prod --canary 10 {canary-cmd}
3. Check error rate and assignment latency on the dashboard. {step-check}
4. Promote to 100 percent if both stay within targets. {step-promote}
## Rolling back
Run the rollback command and confirm in the on-call channel. {rollback}
$ deploy rollback beacon --to previous {rollback-cmd}
""",
    ),
    page(
        "runbook-firmware-rollback",
        "Runbook: roll back robot firmware",
        "engineering",
        """
# Rolling back robot firmware
Use this when a firmware release makes robots stop or drift. It does not apply to Beacon software. {scope}
## Preconditions
- Robots must be docked and charging before the rollback starts. {docked}
- Tell the on-call engineer before starting. {tell-oncall}
## Steps
1. Open the fleet console and select the affected fleet. {console}
2. Run the rollback command with the last good version. {step-cmd}
$ fwctl rollback --fleet FLEET_ID --to 2.8.4 {fwctl}
3. A rollback takes about 12 minutes per fleet. {duration}
""",
    ),
    page(
        "api-telemetry",
        "API specification: telemetry",
        "engineering",
        """
# Telemetry API v2
## Endpoints
| Method | Path | Purpose |
| POST | /v2/telemetry/batch | Send up to 500 events, at most 1 MB |
| GET | /v2/robots/{id}/status | Last known status of one robot | {endpoints}
## Limits
Each API key may send 600 requests per minute; above that the API answers 429 with a Retry-After header. {rate-limit}
## Authentication
Clients send a bearer token that is valid for one hour. {auth}
## Errors
Batches with malformed events are rejected as a whole with status 422. {errors}
""",
    ),
    page(
        "api-commands",
        "API specification: fleet commands",
        "engineering",
        """
# Fleet commands API v2
## Endpoints
| Method | Path | Purpose |
| POST | /v2/commands | Send move, pause, resume or dock to robots |
| GET | /v2/commands/{id} | State of a command | {endpoints}
## Limits
Each API key may send 120 requests per minute; above that the API answers 429. {rate-limit}
A command may target at most 50 robots. {max-robots}
## Idempotency
Clients send an Idempotency-Key header; the same key within 24 hours returns the first result. {idempotency}
## Authentication
Clients send a bearer token that is valid for 15 minutes. {auth}
""",
    ),
    page(
        "incident-2025-03-stall",
        "Postmortem: warehouse stall of 14 March 2025",
        "engineering",
        """
# Postmortem: warehouse stall
Severity SEV-1. Incident commander: Tomas Weber. {header}
## Summary
On 14 March 2025 a RabbitMQ failover stalled the Beacon scheduler for 38 minutes and left 212 robots idle at a customer site. {summary}
## Timeline
- 09:12 The primary broker node hit a disk alarm and publishers blocked. {t-alarm}
- 09:15 The on-call engineer was paged. {t-page}
- 09:50 The standby node was promoted manually. {t-promote}
## Root cause
Quorum queue leader election did not complete while the disk alarm was active. {root-cause}
## Actions
- Replace the broker, see ADR 014. {action-adr}
- Add a disk alarm warning at 70 percent usage. {action-alarm}
""",
    ),
    page(
        "incident-2024-11-docks",
        "Postmortem: charging dock overheating of November 2024",
        "engineering",
        """
# Postmortem: charging dock overheating
Severity SEV-2. Owner: Ines Duarte. {header}
## Summary
In November 2024 fourteen charging docks shut down because of over-temperature alarms; no robot was damaged. {summary}
## Root cause
A configuration error set the dock temperature limit to 45 degrees instead of 55 degrees. {root-cause}
## Fix
Firmware 2.8.4 restores the 55 degree limit and adds a configuration check at build time. {fix}
""",
    ),
    page(
        "oncall-guide",
        "On-call guide",
        "engineering",
        """
# On-call guide
## Rotation
- The rotation changes every Monday at 10:00. {rotation}
- Each shift has a primary and a secondary engineer. {roles}
## Escalation
1. Pagerline pages the primary engineer. {esc-primary}
2. After 10 minutes without acknowledgement it pages the secondary. {esc-secondary}
3. After 20 minutes it pages the engineering manager. {esc-manager}
## Severity rules
- For a SEV-1 the status page must be updated within 15 minutes. {sev1-status}
- A postmortem is due within 5 working days of any SEV-1 or SEV-2. {postmortem}
""",
    ),
    page(
        "dev-environment",
        "Developer environment setup",
        "engineering",
        """
# Developer environment
## Requirements
- Docker Desktop and Python 3.12. {requirements}
- At least 16 GB of memory for the full simulation stack. {memory}
## Setup
$ make bootstrap {bootstrap}
$ make up {make-up}
The local stack exposes the gateway on port 8443 and the dashboard on port 3000. {ports}
## Troubleshooting
If the simulator does not start, run make clean and start again; this deletes local volumes. {troubleshoot}
""",
    ),
    page(
        "coding-standards",
        "Coding standards",
        "engineering",
        """
# Coding standards
- All Python code must have type hints and pass the type checker in strict mode. {types}
- Pull requests should stay under 400 changed lines. {pr-size}
- Test coverage of changed code must be at least 80 percent. {coverage}
- Commit messages use the imperative mood and name the component first. {commits}
## Reviews
Changes to production paths need two approving reviews; documentation needs one. {reviews}
""",
    ),
    page(
        "db-migration-guide",
        "Database migration guide",
        "engineering",
        """
# Database migrations
- Migrations use Alembic and are never edited after they were applied. {immutable}
- Schema changes follow expand and contract: add first, migrate data, remove later. {expand-contract}
- Set a lock timeout of 5 seconds for every migration. {lock-timeout}
- Backfills run in batches of 10,000 rows. {backfill}
## Review
A migration needs review by a database owner before merge. {review}
""",
    ),
    page(
        "tech-debt-register",
        "Technical debt register",
        "engineering",
        """
# Technical debt register
| Item | Owner | Priority |
| Remove legacy RabbitMQ client from Gateway | Tomas Weber | High |
| Replace polling in the map service | Ines Duarte | Medium |
| Split telemetry ingest into two services | Ravi Menon | Low | {table}
## Notes
Priorities are reviewed every quarter by the engineering leads. {review}
""",
    ),
]

QUERIES = [
    # keyword
    Q(
        "keyword",
        "deploy beacon --env prod --canary",
        "runbook-deploy-beacon.canary-cmd:2 runbook-deploy-beacon.step-canary:1",
    ),
    Q(
        "keyword",
        "fwctl rollback command",
        "runbook-firmware-rollback.fwctl:2 runbook-firmware-rollback.step-cmd:1",
    ),
    Q("keyword", "Pagerline escalation secondary after 10 minutes", "oncall-guide.esc-secondary:2"),
    Q("keyword", "TimescaleDB telemetry ingest", "beacon-architecture.telemetry:2"),
    Q("keyword", "Idempotency-Key header", "api-commands.idempotency:2"),
    Q("keyword", "expand and contract schema changes", "db-migration-guide.expand-contract:2"),
    Q("keyword", "SEV-1 status page 15 minutes", "oncall-guide.sev1-status:2"),
    # paraphrase
    Q(
        "paraphrase",
        "How does the system decide which robot gets a job?",
        "beacon-architecture.scheduler:2 beacon-architecture.scheduler-bids:1 beacon-architecture.scheduler-ties:1",
    ),
    Q(
        "paraphrase",
        "What made the team stop using RabbitMQ?",
        "adr-014-nats-jetstream.reason-stall:2 adr-014-nats-jetstream.decision:2 incident-2025-03-stall.action-adr:1",
    ),
    Q(
        "paraphrase",
        "Why did the docks shut off in 2024?",
        "incident-2024-11-docks.root-cause:2 incident-2024-11-docks.summary:1",
    ),
    Q(
        "paraphrase",
        "Are we allowed to release on Friday evening?",
        "runbook-deploy-beacon.freeze:2",
    ),
    Q(
        "paraphrase",
        "How long does the sample deployment run on a fraction of users before everyone gets it?",
        "runbook-deploy-beacon.step-canary:2",
    ),
    Q("paraphrase", "How big can a single upload of events be?", "api-telemetry.endpoints:2"),
    Q(
        "paraphrase",
        "Who do I wake up if nobody answers the page?",
        "oncall-guide.esc-manager:2 oncall-guide.esc-secondary:1",
    ),
    # entity
    Q(
        "entity",
        "Who was incident commander for the March 2025 stall?",
        "incident-2025-03-stall.header:2",
    ),
    Q("entity", "Ines Duarte", "incident-2024-11-docks.header:2 tech-debt-register.table:1"),
    Q("entity", "Which regions does Beacon run in?", "beacon-architecture.regions:2"),
    Q("entity", "Forge pipeline", "runbook-deploy-beacon.intro:2"),
    # nested
    Q(
        "nested",
        "How do robots bid for tasks?",
        "beacon-architecture.scheduler-bids:2 beacon-architecture.scheduler:1",
    ),
    Q(
        "nested",
        "What happens when two robots offer the same price?",
        "beacon-architecture.scheduler-ties:2 beacon-architecture.scheduler-bids:1",
    ),
    Q("nested", "Tie breaking rule in the auction", "beacon-architecture.scheduler-ties:2"),
    # historical
    Q(
        "historical",
        "What was decided about the message broker in the original architecture decision?",
        "adr-001-message-broker.decision:2 adr-001-message-broker.reason-durable:1",
    ),
    Q("historical", "What did the 2024 charging dock fix change?", "incident-2024-11-docks.fix:2"),
    Q(
        "historical",
        "Why did the original design pick quorum queues?",
        "adr-001-message-broker.reason-durable:2 adr-001-message-broker.decision:1",
    ),
    # contradiction
    Q(
        "contradiction",
        "Which message broker does Beacon use?",
        "adr-014-nats-jetstream.decision:2 beacon-architecture.broker:2 adr-001-message-broker.decision:1",
        "old ADR superseded",
    ),
    Q(
        "contradiction",
        "Is RabbitMQ still the broker for task assignments?",
        "adr-014-nats-jetstream.status:2 adr-001-message-broker.status:2",
        "status lines carry the answer",
    ),
    Q(
        "contradiction",
        "How long is the telemetry bearer token valid compared to the command token?",
        "api-telemetry.auth:2 api-commands.auth:2",
        "different services, different TTL",
    ),
    # similar incorrect
    Q(
        "similar_incorrect",
        "Rate limit for the telemetry API",
        "api-telemetry.rate-limit:2",
        "commands page has a similar limit",
    ),
    Q(
        "similar_incorrect",
        "How many requests per minute can the commands API take?",
        "api-commands.rate-limit:2",
    ),
    Q(
        "similar_incorrect",
        "How to roll back a Beacon deployment",
        "runbook-deploy-beacon.rollback:2 runbook-deploy-beacon.rollback-cmd:2",
        "firmware rollback is a different runbook",
    ),
    Q(
        "similar_incorrect",
        "How long does a firmware rollback take?",
        "runbook-firmware-rollback.duration:2",
    ),
    # multi page
    Q(
        "multi_page",
        "What caused the March outage and what did we decide to do about it?",
        "incident-2025-03-stall.root-cause:2 adr-014-nats-jetstream.decision:2 incident-2025-03-stall.action-adr:1",
    ),
    Q(
        "multi_page",
        "Which documents explain how an engineer should handle a SEV-1 outage?",
        "oncall-guide.sev1-status:2 oncall-guide.postmortem:2 incident-2025-03-stall.summary:1",
    ),
    # no answer
    Q("no_answer", "What programming language is the Scheduler written in?"),
    Q("no_answer", "What is the maximum number of robots one warehouse can host?"),
    Q("no_answer", "How is the Gateway certificate authority rotated?"),
    Q("no_answer", "What is the SLA credit for downtime of the telemetry API?"),
    Q("no_answer", "Which cloud provider hosts the eu-west region?"),
]
