# ruff: noqa: E501
"""Synthetic company: sales, customers, meetings, decisions and suppliers."""

from devasya_ml.evaluation.corpus.dsl import Q, page

PAGES = [
    page(
        "pricing-2025",
        "Pricing (2025)",
        "sales",
        """
# Pricing, valid from 1 January 2025
| Product | Price |
| Atlas lease, 36 month term | 2,400 US dollars per robot per month |
| Atlas Lite lease, 36 month term | 1,100 US dollars per robot per month |
| Beacon subscription | 150 US dollars per robot per month | {table}
## Discounts and fees
- Orders above 50 robots receive a 10 percent volume discount. {discount}
- The one-time implementation fee is 15,000 US dollars per site. {implementation}
""",
    ),
    page(
        "pricing-2024",
        "Pricing (2024, superseded)",
        "sales",
        """
# Pricing, valid during 2024
Replaced by the 2025 price list on 1 January 2025. {status}
| Product | Price |
| Atlas lease, 36 month term | 2,900 US dollars per robot per month |
| Atlas Lite lease, 36 month term | 1,300 US dollars per robot per month |
| Beacon subscription | 120 US dollars per robot per month | {table}
## Discounts and fees
- Orders above 100 robots received a 5 percent volume discount. {discount}
- The one-time implementation fee was 12,000 US dollars per site. {implementation}
""",
    ),
    page(
        "customer-harborline",
        "Customer: Harborline Freight",
        "sales",
        """
# Harborline Freight
Third-party logistics provider with distribution centres around Rotterdam. {profile}
## Deployment
- 240 Atlas robots at the Rotterdam distribution centre. {fleet}
- Operations director: Elena Marsh. {contact}
## Contract
The contract renews on 1 December 2025; the customer asked for a service credit after the March stall. {renewal}
## Open requests
Beta access to obstacle avoidance v2 in July. {beta}
""",
    ),
    page(
        "customer-brightmart",
        "Customer: Brightmart Retail",
        "sales",
        """
# Brightmart Retail
Online retailer piloting robots for tote picking in Austin. {profile}
## Deployment
- 35 Atlas Lite robots in one fulfilment centre. {fleet}
- Main contact: Samir Haddad, head of fulfilment. {contact}
## Requests
Brightmart wants night shift support with an on-site technician between 22:00 and 06:00. {night-shift}
""",
    ),
    page(
        "sales-playbook",
        "Sales playbook",
        "sales",
        """
# Sales playbook
## Qualification
Qualify every lead on budget, authority, need and timeline. {qualification}
## Discounts
- Sales representatives may grant up to 10 percent discount. {rep-discount}
- Anything above 10 percent needs approval from the VP Sales. {vp-approval}
## Cycle
A typical enterprise sales cycle lasts 5 months from first call to signed contract. {cycle}
## Discovery questions
- How many pallet moves per shift do you handle today? {q-moves}
- Which warehouse management system do you use? {q-wms}
""",
    ),
    page(
        "competitor-analysis",
        "Competitor analysis",
        "sales",
        """
# Competitor analysis
## Gridlane Systems
- Lease from 2,100 US dollars per month, lower than Atlas. {gridlane-price}
- Maximum payload of 100 kilograms. {gridlane-payload}
## Pallexa
Strong in cold storage, with robots rated for minus 25 degrees; weaker software integration. {pallexa}
""",
    ),
    page(
        "meeting-2025-02-18-vendors",
        "Meeting notes: battery vendor selection, 18 February 2025",
        "meetings",
        """
# Battery vendor selection
Attendees: Ravi Menon, Ines Duarte, Joaquin Pereira. {attendees}
## Decision
- Switch the battery cell supplier from VoltCore to Nordcell, effective with the order of 1 April 2025. {decision}
- The VoltCore agreement will not be renewed after 31 March 2025. {voltcore-end}
## Reasoning
- Nordcell cells had a lower failure rate in the 6,000 cycle test. {reason-failure}
- The Nordcell price per cell is 7 percent lower. {reason-price}
## Action items
- Ines Duarte drafts the Nordcell supply contract by 7 March. {action-contract}
""",
    ),
    page(
        "supplier-voltcore",
        "Supplier agreement: VoltCore cells (2023)",
        "operations",
        """
# VoltCore battery cell agreement
Signed in 2023 for three years; VoltCore is the sole supplier of battery cells for Atlas. {summary}
## Terms
- Minimum order of 5,000 cells per quarter. {min-order}
- Delivery within 8 weeks of the order. {delivery}
- Warranty on cells: 18 months. {warranty}
""",
    ),
    page(
        "meeting-2025-05-12-product-sync",
        "Meeting notes: product sync, 12 May 2025",
        "meetings",
        """
# Product sync
Attendees: Priya Raman, Ravi Menon, Dana Okafor. {attendees}
## Decisions
- Ship the obstacle avoidance v2 beta to Harborline Freight in July. {beta}
- Drop in-house voice control and evaluate a partner solution instead. {voice}
## Action items
- Priya Raman writes the beta test plan. {action-plan}
  - The plan must include a rollback path to version 1. {action-rollback}
- Dana Okafor asks Harborline Freight for three test lanes. {action-lanes}
""",
    ),
    page(
        "meeting-2025-06-03-security-review",
        "Meeting notes: security review, 3 June 2025",
        "meetings",
        """
# Security review
Attendees: Ravi Menon, the on-call security engineer, Joaquin Pereira. {attendees}
## Decisions
- Hardware security keys become mandatory for all administrators by 1 July 2025. {keys}
- A company-wide phishing drill will run in September. {drill}
## Findings
Three contractor accounts had no multi-factor authentication and were disabled. {findings}
""",
    ),
    page(
        "decision-log-2025",
        "Decision log 2025",
        "meetings",
        """
# Decision log 2025
| Date | Decision | Source |
| 2025-02-18 | Move battery supplier to Nordcell | Meeting vendors |
| 2025-04-08 | Adopt NATS JetStream | ADR 014 |
| 2025-05-12 | Drop in-house voice control | Product sync |
| 2025-06-03 | Hardware keys for administrators | Security review | {table}
## Process
Every decision with company-wide impact is added to this log within 3 working days. {process}
""",
    ),
]

QUERIES = [
    # keyword
    Q(
        "keyword",
        "Nordcell supply contract",
        "meeting-2025-02-18-vendors.action-contract:2 meeting-2025-02-18-vendors.decision:1",
    ),
    Q("keyword", "phishing drill September", "meeting-2025-06-03-security-review.drill:2"),
    Q("keyword", "Gridlane Systems lease", "competitor-analysis.gridlane-price:2"),
    Q("keyword", "decision log entry within 3 working days", "decision-log-2025.process:2"),
    # paraphrase
    Q(
        "paraphrase",
        "Why did we change the company that makes our battery cells?",
        "meeting-2025-02-18-vendors.reason-failure:2 meeting-2025-02-18-vendors.reason-price:2 meeting-2025-02-18-vendors.decision:1",
    ),
    Q(
        "paraphrase",
        "How much of a markdown can a salesperson offer without asking anyone?",
        "sales-playbook.rep-discount:2",
    ),
    Q(
        "paraphrase",
        "Which customer wants staff on site overnight?",
        "customer-brightmart.night-shift:2",
    ),
    Q(
        "paraphrase",
        "How long does it take from the first conversation to a signed deal?",
        "sales-playbook.cycle:2",
    ),
    Q("paraphrase", "Which rival company is better for freezers?", "competitor-analysis.pallexa:2"),
    # entity
    Q(
        "entity",
        "Who is the operations director at Harborline Freight?",
        "customer-harborline.contact:2",
    ),
    Q("entity", "Samir Haddad", "customer-brightmart.contact:2"),
    Q("entity", "How many robots does Brightmart Retail run?", "customer-brightmart.fleet:2"),
    Q(
        "entity",
        "VoltCore",
        "supplier-voltcore.summary:2 meeting-2025-02-18-vendors.voltcore-end:2",
    ),
    # nested
    Q(
        "nested",
        "What must the beta test plan include?",
        "meeting-2025-05-12-product-sync.action-rollback:2 meeting-2025-05-12-product-sync.action-plan:1",
    ),
    Q(
        "nested",
        "What is the action item for Priya Raman after the product sync?",
        "meeting-2025-05-12-product-sync.action-plan:2 meeting-2025-05-12-product-sync.action-rollback:1",
    ),
    # historical
    Q(
        "historical",
        "What did the February 2025 vendor meeting decide?",
        "meeting-2025-02-18-vendors.decision:2",
    ),
    Q(
        "historical",
        "How long was the original battery cell agreement?",
        "supplier-voltcore.summary:2",
    ),
    Q(
        "historical",
        "What did Harborline Freight ask for after the March stall?",
        "customer-harborline.renewal:2",
    ),
    # contradiction
    Q(
        "contradiction",
        "Who supplies our battery cells?",
        "meeting-2025-02-18-vendors.decision:2 supplier-voltcore.summary:1",
        "old sole-supplier page vs switch",
    ),
    Q(
        "contradiction",
        "What does an Atlas lease cost per month?",
        "pricing-2025.table:2 pricing-2024.table:1",
        "2025 vs 2024",
    ),
    Q(
        "contradiction",
        "What volume discount applies to large orders?",
        "pricing-2025.discount:2 pricing-2024.discount:1",
    ),
    Q(
        "contradiction",
        "What is the one-time implementation fee?",
        "pricing-2025.implementation:2 pricing-2024.implementation:1",
    ),
    # similar incorrect
    Q(
        "similar_incorrect",
        "Atlas Lite lease price in 2025",
        "pricing-2025.table:2",
        "2024 table similar",
    ),
    Q("similar_incorrect", "Beacon subscription price before 2025", "pricing-2024.table:2"),
    # multi page
    Q(
        "multi_page",
        "Which decisions were made about suppliers and where were they recorded?",
        "meeting-2025-02-18-vendors.decision:2 decision-log-2025.table:2",
    ),
    Q(
        "multi_page",
        "What security changes were agreed for administrators and for contractors?",
        "meeting-2025-06-03-security-review.keys:2 meeting-2025-06-03-security-review.findings:2 security-policy.mfa:1",
    ),
    Q(
        "multi_page",
        "Everything about Harborline Freight and the beta of obstacle avoidance",
        "customer-harborline.beta:2 meeting-2025-05-12-product-sync.beta:2",
    ),
    # no answer
    Q("no_answer", "What is the revenue of Lumora Robotics in 2024?"),
    Q("no_answer", "Who is the CEO of Gridlane Systems?"),
    Q("no_answer", "What discount did Brightmart Retail negotiate?"),
    Q("no_answer", "How many employees work at the Austin office?"),
    Q("no_answer", "What is the payment term for Nordcell invoices?"),
]
