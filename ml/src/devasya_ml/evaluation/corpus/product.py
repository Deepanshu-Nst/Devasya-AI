# ruff: noqa: E501
"""Synthetic company: product documents."""

from devasya_ml.evaluation.corpus.dsl import Q, page

PAGES = [
    page(
        "atlas-specs",
        "Atlas robot: technical specification",
        "product",
        """
# Atlas specification
Atlas is the full-size pallet robot, in production since 2022. {intro}
## Performance
| Property | Value |
| Maximum payload | 150 kilograms |
| Battery runtime | 8 hours with hot-swappable pack |
| Top speed | 2.0 metres per second | {performance}
## Sensors
- 270 degree lidar for navigation. {lidar}
- Four depth cameras for obstacle detection. {cameras}
## Environment
Ingress protection rating IP54; operating temperature from 0 to 40 degrees Celsius. {environment}
""",
    ),
    page(
        "atlas-lite-specs",
        "Atlas Lite robot: technical specification",
        "product",
        """
# Atlas Lite specification
Atlas Lite is the compact tote robot for e-commerce picking, launched in 2024. {intro}
## Performance
| Property | Value |
| Maximum payload | 60 kilograms |
| Battery runtime | 5 hours, fixed pack |
| Top speed | 1.5 metres per second | {performance}
## Sensors
- 180 degree lidar for navigation. {lidar}
- Two depth cameras for obstacle detection. {cameras}
## Environment
Ingress protection rating IP44; operating temperature from 5 to 35 degrees Celsius. {environment}
""",
    ),
    page(
        "warranty-atlas",
        "Warranty terms: Atlas",
        "product",
        """
# Atlas warranty
- The robot is covered for 24 months from delivery. {term}
- The battery pack is covered for 12 months. {battery}
- Damage from misuse or unapproved modifications is excluded. {exclusions}
## Claims
Report a fault through the support portal within 30 days of noticing it. {claims}
""",
    ),
    page(
        "warranty-atlas-lite",
        "Warranty terms: Atlas Lite",
        "product",
        """
# Atlas Lite warranty
- The robot is covered for 12 months from delivery. {term}
- The battery pack is covered for 6 months. {battery}
- Damage from misuse or unapproved modifications is excluded. {exclusions}
## Claims
Report a fault through the support portal within 14 days of noticing it. {claims}
""",
    ),
    page(
        "roadmap-2025-h1",
        "Product roadmap: first half of 2025",
        "product",
        """
# Roadmap H1 2025
## Shipped
- Beacon 4.0 with the auction scheduler shipped in February. {beacon4}
- Obstacle avoidance version 1 shipped in April. {oa1}
## Slipped
The Spanish language console slipped to the second half because of translation delays. {slipped}
""",
    ),
    page(
        "roadmap-2025-h2",
        "Product roadmap: second half of 2025",
        "product",
        """
# Roadmap H2 2025
## Planned
- Obstacle avoidance version 2 beta in July, general availability in September. {oa2}
- Multi-site map synchronisation in the fourth quarter. {mapsync}
- Atlas Lite 2 prototype in the fourth quarter. {lite2}
- NATS JetStream migration completed by 30 September. {nats}
## Dropped
In-house voice control was dropped from the roadmap in May. {voice-dropped}
""",
    ),
    page(
        "prd-obstacle-avoidance-v2",
        "PRD: obstacle avoidance v2",
        "product",
        """
# PRD: obstacle avoidance v2
Product manager: Priya Raman. {owner}
## Goal
Reduce unnecessary robot stops by 40 percent compared with version 1. {goal}
## Requirements
- Predict the path of moving people and forklifts. {req-predict}
  - Use the last 3 seconds of depth camera frames. {req-frames}
  - Keep a safety margin of 1.2 metres around people. {req-margin}
- Fall back to the version 1 behaviour if the camera feed is lost. {req-fallback}
## Non-goals
Outdoor operation and support for third-party robots. {non-goals}
## Success metric
Median stops per 1,000 robot hours drops from 25 to 15. {metric}
""",
    ),
    page(
        "release-notes-beacon-4",
        "Beacon 4 release notes",
        "product",
        """
# Beacon 4 release notes
## 4.0.0, February 2025
- New auction scheduler replaces the greedy queue. {r400}
- Gateway now requires device certificates. {r400-certs}
## 4.1.0, May 2025
- Map editor for no-go zones. {r410}
## 4.2.0, July 2025
- Fleet commands API accepts up to 50 robots per request. {r420}
## Known issues
The map editor cannot undo more than 20 steps. {known}
""",
    ),
]

QUERIES = [
    # keyword
    Q("keyword", "IP54 ingress protection", "atlas-specs.environment:2"),
    Q(
        "keyword",
        "obstacle avoidance 1.2 metres safety margin",
        "prd-obstacle-avoidance-v2.req-margin:2",
    ),
    Q("keyword", "multi-site map synchronisation", "roadmap-2025-h2.mapsync:2"),
    Q("keyword", "map editor undo limit", "release-notes-beacon-4.known:2"),
    # paraphrase
    Q("paraphrase", "How heavy a load can the big robot carry?", "atlas-specs.performance:2"),
    Q(
        "paraphrase",
        "How long can the small robot work before charging?",
        "atlas-lite-specs.performance:2",
    ),
    Q(
        "paraphrase",
        "What do we want to achieve with the new collision avoidance?",
        "prd-obstacle-avoidance-v2.goal:2 prd-obstacle-avoidance-v2.metric:1",
    ),
    Q(
        "paraphrase",
        "Which planned feature was cancelled in May?",
        "roadmap-2025-h2.voice-dropped:2",
    ),
    Q(
        "paraphrase",
        "When must I report a defect to keep the warranty claim valid for the pallet robot?",
        "warranty-atlas.claims:2",
    ),
    # entity
    Q(
        "entity",
        "Who is the product manager of obstacle avoidance v2?",
        "prd-obstacle-avoidance-v2.owner:2",
    ),
    Q("entity", "Atlas Lite 2", "roadmap-2025-h2.lite2:2"),
    # nested
    Q(
        "nested",
        "How many seconds of camera frames does the prediction use?",
        "prd-obstacle-avoidance-v2.req-frames:2 prd-obstacle-avoidance-v2.req-predict:1",
    ),
    Q(
        "nested",
        "What does the planner do around people?",
        "prd-obstacle-avoidance-v2.req-margin:2 prd-obstacle-avoidance-v2.req-predict:1",
    ),
    # historical
    Q(
        "historical",
        "What shipped in the first half of 2025?",
        "roadmap-2025-h1.beacon4:2 roadmap-2025-h1.oa1:2",
    ),
    Q(
        "historical",
        "What changed in Beacon version 4.0.0?",
        "release-notes-beacon-4.r400:2 release-notes-beacon-4.r400-certs:2",
    ),
    Q("historical", "What slipped from the first-half plan?", "roadmap-2025-h1.slipped:2"),
    # similar incorrect
    Q(
        "similar_incorrect",
        "Atlas Lite payload",
        "atlas-lite-specs.performance:2",
        "Atlas page has similar table",
    ),
    Q("similar_incorrect", "Atlas lidar field of view", "atlas-specs.lidar:2", "Lite has 180"),
    Q(
        "similar_incorrect",
        "How long is the battery warranty for Atlas Lite?",
        "warranty-atlas-lite.battery:2",
    ),
    Q("similar_incorrect", "Atlas warranty term in months", "warranty-atlas.term:2"),
    Q(
        "similar_incorrect",
        "How many days do I have to report a fault on an Atlas Lite?",
        "warranty-atlas-lite.claims:2",
    ),
    # multi page
    Q(
        "multi_page",
        "Compare the payload of Atlas and Atlas Lite",
        "atlas-specs.performance:2 atlas-lite-specs.performance:2",
    ),
    Q(
        "multi_page",
        "Which roadmap items depend on or relate to the obstacle avoidance work?",
        "roadmap-2025-h2.oa2:2 roadmap-2025-h1.oa1:2 prd-obstacle-avoidance-v2.goal:1",
    ),
    # contradiction
    Q(
        "contradiction",
        "When is obstacle avoidance v2 available?",
        "roadmap-2025-h2.oa2:2 roadmap-2025-h1.oa1:1",
        "v1 shipped, v2 planned",
    ),
    # no answer
    Q("no_answer", "What is the maximum speed of the Atlas robot in reverse?"),
    Q("no_answer", "What is the price of a replacement lidar sensor?"),
    Q("no_answer", "Does Atlas support outdoor operation in rain?"),
    Q("no_answer", "When will Beacon 5 be released?"),
]
