"""Synthetic demo content for the sample workspace (M9).

Everything here is fictional and labelled as demo content on every page. It is written only
into a dedicated sample workspace (``workspaces.is_sample``), never into a user's own one.
"""

from __future__ import annotations

from dataclasses import dataclass

DEMO_NOTICE = "Demo content: this page is synthetic sample data created by Devasya."


@dataclass(frozen=True, slots=True)
class SamplePage:
    title: str
    markdown: str


SAMPLE_PAGES: tuple[SamplePage, ...] = (
    SamplePage(
        "Start here: how to use this sample",
        f"""> {DEMO_NOTICE}

# Welcome to the sample workspace

This workspace is filled with a small, made-up project so you can try Devasya before adding
your own notes. Nothing here is real.

## Things to try

- Ask: "Why did we choose Postgres for Atlas?" and open the cited source.
- Ask: "What is the office wifi password?" and see Devasya say it does not know.
- Delegate: "Add a task to the Atlas launch plan to confirm the venue" and review the proposed change.
- Capture a quick note on Home and find it again with Cmd+K.

When you are done, go back to your own workspace from the banner at the top.
""",
    ),
    SamplePage(
        "Project Atlas",
        f"""> {DEMO_NOTICE}

# Project Atlas

Atlas is a fictional mobile app for booking community workshops. It is led by Maya Chen at the
fictional company Lumen Labs.

## Current state

- Public launch is planned for 14 March.
- The beta has 120 testers.
- Payments integration is two weeks behind schedule.

## Decisions

- We chose Postgres for Atlas because it gives us row-level security and full-text search in one database.
- We will launch in two cities first: Lisbon and Porto.

## Open risks

- Payments integration may slip the launch date.
- The venue for the launch event is not confirmed.
""",
    ),
    SamplePage(
        "Meeting notes: Atlas planning",
        f"""> {DEMO_NOTICE}

# Meeting notes: Atlas planning

Attendees: Maya Chen, Leo Park, Ana Ribeiro (all fictional).

## Discussed

- Leo reported that the payments provider needs another review cycle.
- Ana proposed a soft launch for beta testers one week before the public launch.

## Decisions

- Decision: keep the public launch on 14 March unless payments slip by more than one week.
- Decision: Ana owns the soft-launch plan.

## Action items

- [ ] Leo: send the payments review checklist by Friday.
- [ ] Ana: draft the soft-launch email.
- [ ] Maya: confirm the launch venue.
""",
    ),
    SamplePage(
        "Atlas launch plan",
        f"""> {DEMO_NOTICE}

# Atlas launch plan

## Timeline

1. 7 March: soft launch for beta testers.
2. 14 March: public launch in Lisbon and Porto.
3. 28 March: review launch metrics.

## Tasks

- [x] Finalise the pricing page.
- [ ] Prepare app store screenshots.
- [ ] Write the launch announcement.
""",
    ),
)
