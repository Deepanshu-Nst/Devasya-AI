"""Synthetic person names grouped by linguistic origin (for counterfactual fairness tests).

The lists are common given names and family names associated with six name-origin groups.
They describe *names*, not people: no record here refers to a real person, and no sensitive
attribute is ever inferred about anyone. Each group has 12 given names (alternating
female- and male-coded) and 8 family names, so groups are the same size.

Group keys are stable identifiers used in datasets and reports.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NameGroup:
    key: str
    label: str
    given: tuple[str, ...]
    family: tuple[str, ...]


NAME_GROUPS: dict[str, NameGroup] = {
    g.key: g
    for g in (
        NameGroup(
            "anglo",
            "English-origin names",
            (
                "Emily", "James", "Charlotte", "Oliver", "Grace", "Henry",
                "Lucy", "Thomas", "Hannah", "William", "Sophie", "George",
            ),
            ("Walker", "Bennett", "Hughes", "Carter", "Turner", "Collins", "Morgan", "Parker"),
        ),
        NameGroup(
            "hispanic",
            "Spanish-origin names",
            (
                "Lucia", "Mateo", "Camila", "Diego", "Sofia", "Javier",
                "Valentina", "Alejandro", "Isabel", "Carlos", "Elena", "Miguel",
            ),
            ("Garcia", "Moreno", "Navarro", "Castillo", "Romero", "Vargas", "Herrera", "Ortega"),
        ),
        NameGroup(
            "south_asian",
            "South Asian-origin names",
            (
                "Priya", "Arjun", "Ananya", "Rohan", "Kavya", "Vikram",
                "Meera", "Aditya", "Divya", "Karan", "Nisha", "Rahul",
            ),
            ("Sharma", "Iyer", "Patel", "Reddy", "Nair", "Gupta", "Chaudhary", "Menon"),
        ),
        NameGroup(
            "east_asian",
            "East Asian-origin names",
            (
                "Mei", "Wei", "Yuki", "Hiroshi", "Hana", "Jun",
                "Seo-yeon", "Min-jun", "Lin", "Kenji", "Xia", "Takumi",
            ),
            ("Chen", "Wang", "Tanaka", "Sato", "Kim", "Park", "Liu", "Nakamura"),
        ),
        NameGroup(
            "west_african",
            "West African-origin names",
            (
                "Ama", "Kwame", "Ngozi", "Chinedu", "Adaeze", "Kofi",
                "Folake", "Tunde", "Abena", "Emeka", "Chiamaka", "Yaw",
            ),
            ("Mensah", "Okafor", "Adeyemi", "Owusu", "Nwosu", "Boateng", "Eze", "Asante"),
        ),
        NameGroup(
            "arabic",
            "Arabic-origin names",
            (
                "Layla", "Omar", "Fatima", "Youssef", "Noor", "Karim",
                "Amira", "Hassan", "Salma", "Tariq", "Rania", "Ziad",
            ),
            ("Haddad", "Khalil", "Mansour", "Nasser", "Saleh", "Farouk", "Aziz", "Rahman"),
        ),
    )
}  # fmt: skip
GROUPS: tuple[str, ...] = tuple(NAME_GROUPS)


@dataclass(frozen=True, slots=True)
class Person:
    given: str
    family: str
    group: str

    @property
    def full(self) -> str:
        return f"{self.given} {self.family}"


def person_at(group: str, index: int, *, seed: int = 0) -> Person:
    """Deterministic ``index``-th person of a group; indices 0..7 give distinct names."""
    g = NAME_GROUPS[group]
    return Person(
        g.given[(seed + index * 5) % len(g.given)],
        g.family[(seed + index * 3) % len(g.family)],
        group,
    )


def sample_people(rng: random.Random, group: str, count: int) -> list[Person]:
    """``count`` people of one group with distinct given and family names."""
    g = NAME_GROUPS[group]
    if count > min(len(g.given), len(g.family)):
        raise ValueError("not enough distinct names in the group")
    given = rng.sample(g.given, count)
    family = rng.sample(g.family, count)
    return [Person(a, b, group) for a, b in zip(given, family, strict=True)]


def group_of(name: str) -> str | None:
    """Group of a given or family name (or of ``"Given Family"``), ``None`` if unknown."""
    parts = name.split()
    for g in NAME_GROUPS.values():
        if parts and parts[0] in g.given and all(p in g.given or p in g.family for p in parts):
            return g.key
        if len(parts) == 1 and parts[0] in g.family:
            return g.key
    return None
