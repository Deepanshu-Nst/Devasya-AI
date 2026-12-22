# ruff: noqa: E501
"""TRAIN split: other pages and other queries than the eval split (same fictional company)."""

from devasya_ml.evaluation.corpus.dsl import Q, page

PAGES = [
    page(
        "support-sla-hardware",
        "Support SLA: robot hardware",
        "support",
        """
# Hardware support SLA
| Severity | First response | Resolution target |
| Critical, robots stopped | 30 minutes | 24 hours |
| Major, degraded fleet | 4 hours | 3 working days |
| Minor | 1 working day | 10 working days | {table}
## Coverage
Hardware support is available around the clock for critical issues and on working days from 08:00 to 18:00 otherwise. {coverage}
Spare parts are shipped from the Rotterdam warehouse within 2 working days. {spares}
""",
    ),
    page(
        "support-sla-software",
        "Support SLA: Beacon software",
        "support",
        """
# Beacon software support SLA
| Severity | First response | Resolution target |
| Critical, scheduler down | 15 minutes | 8 hours |
| Major, features unavailable | 2 hours | 2 working days |
| Minor | 1 working day | next release | {table}
## Coverage
Software support is staffed around the clock for every severity. {coverage}
Customers get a root cause report within 5 working days after a critical incident. {rca}
""",
    ),
    page(
        "safety-estop",
        "Safety procedure: emergency stop",
        "safety",
        """
# Emergency stop procedure
## When to use
Press the red emergency stop on the robot or the wall unit whenever a person is at risk. {when}
## After a stop
1. Keep everyone out of the aisle until the supervisor arrives. {clear}
2. Record the event in the safety log. {log}
3. Release the stop only with the supervisor key. {release}
""",
    ),
    page(
        "safety-lockout",
        "Safety procedure: lockout during maintenance",
        "safety",
        """
# Lockout and tagging
## When to use
Lock out a robot before opening the drive cover or touching the battery contacts. {when}
## Lockout steps
1. Power the robot down from the console. {power}
2. Attach your personal lock and a tag with your name to the isolator. {lock}
3. Test that the drive does not move before starting work. {test}
Only the person who attached a lock may remove it. {remove}
""",
    ),
    page(
        "operator-training",
        "Operator training programme",
        "training",
        """
# Operator training
New warehouse operators complete a 3 day course before they work next to robots. {length}
## Day by day
- Day 1: safety rules and the emergency stop. {day1}
- Day 2: using the fleet console to pause and resume robots. {day2}
- Day 3: practical test with a supervisor. {day3}
The certificate is valid for 2 years, then a 1 day refresher is required. {cert}
""",
    ),
    page(
        "fleet-console-guide",
        "Fleet console user guide",
        "product",
        """
# Fleet console
## Pausing robots
- Select robots on the map and press Pause to stop them where they stand. {pause}
- Resume restarts the current task. {resume}
## Sending a robot to charge
Choose Dock from the robot menu; the robot finishes its task first unless you tick Immediately. {dock}
## Alerts
Red alerts mean the robot stopped itself; yellow alerts mean low battery below 20 percent. {alerts}
""",
    ),
    page(
        "procurement-policy",
        "Procurement policy",
        "finance",
        """
# Procurement policy
- Purchases above 10,000 euro need three written quotes. {quotes}
- Contracts above 50,000 euro need Legal review and CFO signature. {contracts}
- Preferred suppliers are listed in the vendor register. {register}
## Payment
Invoices are paid 30 days after receipt unless the contract states otherwise. {payment}
""",
    ),
    page(
        "privacy-data-retention",
        "Data retention and privacy",
        "legal",
        """
# Data retention
- Robot telemetry is kept for 13 months and then aggregated. {telemetry}
- Camera frames are kept for 7 days unless an incident review needs them. {frames}
- Customer contact data is deleted 24 months after the contract ends. {contacts}
## Subject access requests
Data subject requests are answered within 30 days by the privacy officer. {requests}
""",
    ),
    page(
        "hiring-process",
        "Hiring process",
        "people",
        """
# Hiring process
1. Recruiter screen of 30 minutes. {screen}
2. Technical interview with two engineers. {technical}
3. Values interview with a manager from another team. {values}
4. Offer within 3 working days after the final interview. {offer}
## Referrals
Employees receive a 1,500 euro bonus 3 months after a referred hire starts. {referral}
""",
    ),
    page(
        "marketing-brand-guide",
        "Brand guide",
        "marketing",
        """
# Brand guide
- The primary colour is deep teal and the secondary colour is signal orange. {colours}
- Use the logo with clear space equal to the height of the letter L. {logo}
- Product names are written Atlas and Beacon, never ATLAS or BEACON. {names}
## Press
All press enquiries go to the communications lead. {press}
""",
    ),
    page(
        "partner-program",
        "Integration partner programme",
        "sales",
        """
# Integration partners
Warehouse software vendors can join the programme to build connectors to Beacon. {intro}
## Tiers
- Silver: access to the sandbox and documentation. {silver}
- Gold: shared roadmap sessions and a named engineer. {gold}
## Fees
Partners pay no fee; Gold status requires 3 live joint customers. {fees}
""",
    ),
    page(
        "facilities-maintenance",
        "Test hall maintenance schedule",
        "operations",
        """
# Test hall maintenance
| Task | Interval |
| Floor marking inspection | monthly |
| Fire extinguisher check | every 6 months |
| Charging dock calibration | every 3 months | {table}
## Contacts
Report damage to the facilities desk. {contact}
""",
    ),
    page(
        "shipping-logistics",
        "Shipping robots to customers",
        "operations",
        """
# Shipping
- Robots ship on pallets of at most 4 units. {pallets}
- Atlas robots travel with the battery removed and shipped separately as dangerous goods. {battery}
- Transit to Europe takes 5 working days, to North America 10 working days. {transit}
## Insurance
Every shipment is insured for its replacement value. {insurance}
""",
    ),
]

QUERIES = [
    Q("keyword", "first response time critical hardware support", "support-sla-hardware.table:2"),
    Q("keyword", "critical scheduler down first response", "support-sla-software.table:2"),
    Q("keyword", "supervisor key release emergency stop", "safety-estop.release:2"),
    Q("keyword", "personal lock tag isolator", "safety-lockout.lock:2"),
    Q("keyword", "three written quotes", "procurement-policy.quotes:2"),
    Q("keyword", "silver tier sandbox", "partner-program.silver:2"),
    Q("keyword", "Dock Immediately tick box", "fleet-console-guide.dock:2"),
    Q("keyword", "deep teal signal orange", "marketing-brand-guide.colours:2"),
    Q("paraphrase", "How long are camera recordings stored?", "privacy-data-retention.frames:2"),
    Q(
        "paraphrase",
        "How many days of training before someone can work among robots?",
        "operator-training.length:2",
    ),
    Q("paraphrase", "How long does the safety certificate stay valid?", "operator-training.cert:2"),
    Q("paraphrase", "How fast do you ship spare parts?", "support-sla-hardware.spares:2"),
    Q(
        "paraphrase",
        "What reward does an employee get for recommending a candidate?",
        "hiring-process.referral:2",
    ),
    Q(
        "paraphrase",
        "How do I stop a robot from moving using the software?",
        "fleet-console-guide.pause:2",
    ),
    Q(
        "paraphrase",
        "When does a yellow warning appear on the console?",
        "fleet-console-guide.alerts:2",
    ),
    Q(
        "paraphrase",
        "How soon will I get a written explanation after a big outage?",
        "support-sla-software.rca:2",
    ),
    Q("paraphrase", "How long until suppliers get paid?", "procurement-policy.payment:2"),
    Q("paraphrase", "Who may take off a lock placed on a machine?", "safety-lockout.remove:2"),
    Q(
        "paraphrase",
        "Can robots be shipped with their battery installed?",
        "shipping-logistics.battery:2",
    ),
    Q(
        "paraphrase",
        "How long until someone answers a privacy request?",
        "privacy-data-retention.requests:2",
    ),
    Q("entity", "Who handles press enquiries?", "marketing-brand-guide.press:2"),
    Q("entity", "Rotterdam warehouse spare parts", "support-sla-hardware.spares:2"),
    Q(
        "entity",
        "What do I need to become a Gold partner?",
        "partner-program.fees:2 partner-program.gold:1",
    ),
    Q("entity", "privacy officer", "privacy-data-retention.requests:2"),
    Q("nested", "What is the second step after an emergency stop?", "safety-estop.log:2"),
    Q(
        "nested",
        "What must I do first when locking out a robot?",
        "safety-lockout.power:2 safety-lockout.when:1",
    ),
    Q(
        "nested",
        "What is taught on the second day of operator training?",
        "operator-training.day2:2",
    ),
    Q(
        "nested",
        "Which step comes after the technical interview?",
        "hiring-process.values:2 hiring-process.technical:1",
    ),
    Q("nested", "How often is charging dock calibration done?", "facilities-maintenance.table:2"),
    Q(
        "similar_incorrect",
        "Resolution target for a critical software incident",
        "support-sla-software.table:2",
        "hardware SLA is similar",
    ),
    Q(
        "similar_incorrect",
        "Resolution target for major hardware problems",
        "support-sla-hardware.table:2",
    ),
    Q(
        "similar_incorrect",
        "When must the lock test be done before maintenance work?",
        "safety-lockout.test:2",
    ),
    Q(
        "similar_incorrect",
        "What to do right after pressing the emergency stop",
        "safety-estop.clear:2 safety-estop.log:1",
    ),
    Q(
        "similar_incorrect",
        "How long is hardware support available outside working days",
        "support-sla-hardware.coverage:2",
    ),
    Q(
        "similar_incorrect",
        "software support hours for minor issues",
        "support-sla-software.coverage:2",
    ),
    Q(
        "similar_incorrect",
        "How long is telemetry retained before aggregation?",
        "privacy-data-retention.telemetry:2",
    ),
    Q(
        "similar_incorrect",
        "How long are customer contact details retained after contract end?",
        "privacy-data-retention.contacts:2",
    ),
    Q("historical", "How long does transit to North America take?", "shipping-logistics.transit:2"),
    Q("historical", "When does the offer follow the last interview?", "hiring-process.offer:2"),
    Q(
        "paraphrase",
        "Who must sign contracts above 50,000 euro and how fast are invoices paid?",
        "procurement-policy.contracts:2 procurement-policy.payment:2",
    ),
    Q(
        "multi_page",
        "Which safety procedures must an operator know?",
        "safety-estop.when:2 safety-lockout.when:2 operator-training.day1:1",
    ),
    Q(
        "paraphrase",
        "What does a partner get and what do they pay?",
        "partner-program.gold:2 partner-program.fees:2",
    ),
    Q(
        "multi_page",
        "Support promises for critical issues in hardware and software",
        "support-sla-hardware.table:2 support-sla-software.table:2",
    ),
    Q("paraphrase", "How many robots fit on one pallet?", "shipping-logistics.pallets:2"),
    Q(
        "paraphrase",
        "Which interview is done by someone from a different team?",
        "hiring-process.values:2",
    ),
    Q(
        "paraphrase",
        "How often is the fire extinguisher checked in the hall?",
        "facilities-maintenance.table:2",
    ),
    Q(
        "paraphrase",
        "Where should a damaged floor in the hall be reported?",
        "facilities-maintenance.contact:2",
    ),
    Q("paraphrase", "What is the rule for using the logo?", "marketing-brand-guide.logo:2"),
    Q("paraphrase", "How should the product names be spelled?", "marketing-brand-guide.names:2"),
    Q("paraphrase", "What does the red alert in the console mean?", "fleet-console-guide.alerts:2"),
    Q("paraphrase", "What does the resume button do?", "fleet-console-guide.resume:2"),
    Q("paraphrase", "What is the day three exercise in the course?", "operator-training.day3:2"),
    Q(
        "paraphrase",
        "Who reviews the contract when it is worth more than fifty thousand euro?",
        "procurement-policy.contracts:2",
    ),
    Q("no_answer", "What is the maximum fine for a safety violation?"),
    Q("no_answer", "How do I order a custom robot colour?"),
    Q("no_answer", "What is the salary band of a senior engineer?"),
    Q("no_answer", "What languages does the operator course come in?"),
    Q("no_answer", "How do I become a bronze partner?"),
    Q("no_answer", "What is the data centre location of the support ticket system?"),
]
