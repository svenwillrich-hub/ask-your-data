"""Semantic layer: a question becomes a Query, a Query becomes SQL.

The language model only fills in a Query. It never writes SQL, so it cannot invent a table,
redefine revenue or skip a row filter.
"""

from datetime import date
from functools import lru_cache
from importlib.resources import files
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class NotAllowed(Exception):
    """The role may not see this."""


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metrics: list[str] = Field(min_length=1, max_length=4)
    dimensions: list[str] = Field(default=[], max_length=3)
    grain: Literal["month", "quarter", "year"] | None = Field(
        None, description="Adds a time column. Only for trends or comparisons over time.")
    filters: dict[str, list[str]] = Field(
        default={}, description="Dimension -> allowed values, e.g. {'region': ['North']}")
    start: date | None = Field(None, description="First day, inclusive")
    end: date | None = Field(None, description="Last day, inclusive")
    order: Literal["desc", "asc"] = Field("desc", description="By first metric, if no grain is set")
    limit: int = Field(100, ge=1, le=1000)


@lru_cache
def layer() -> dict:
    return yaml.safe_load(files(__package__).joinpath("semantic.yaml").read_text("utf-8"))


def compile_sql(q: Query, role: str) -> tuple[str, list]:
    """Parameterised SQL for a query, with the restrictions of the role built in."""
    model = layer()
    if role not in model["roles"]:
        raise NotAllowed(f"Unknown role '{role}'")
    rules = model["roles"][role]
    for name in q.metrics:
        if name not in model["metrics"]:
            raise ValueError(f"Unknown metric '{name}'")
        if name in rules.get("denied_metrics", []):
            raise NotAllowed(f"Role '{role}' may not see '{name}'")
    for name in [*q.dimensions, *q.filters]:
        if name not in model["dimensions"]:
            raise ValueError(f"Unknown dimension '{name}'")

    columns, where, params = [], [], []
    if q.grain:
        columns.append((q.grain, f"date_trunc('{q.grain}', {model['time']})::date"))
    columns += [(d, model["dimensions"][d]["sql"]) for d in dict.fromkeys(q.dimensions)]
    keys = len(columns)
    columns += [(m, model["metrics"][m]["sql"]) for m in dict.fromkeys(q.metrics)]

    # Role filters are added to the filters of the question, never replaced by them.
    for conditions in (q.filters, rules.get("rows", {})):
        for name, values in conditions.items():
            allowed = model["dimensions"][name].get("values")
            if allowed and (wrong := set(values) - set(allowed)):
                raise ValueError(f"Unknown {name}: {sorted(wrong)}. Known: {allowed}")
            where.append(f"list_contains(?, {model['dimensions'][name]['sql']})")
            params.append(list(values))
    for bound, operator in ((q.start, ">="), (q.end, "<=")):
        if bound:
            where.append(f"{model['time']} {operator} ?")
            params.append(bound)

    sql = "SELECT " + ",\n       ".join(f"{expr} AS {name}" for name, expr in columns)
    sql += f"\nFROM {model['from']}"
    if where:
        sql += "\nWHERE " + "\n  AND ".join(where)
    if keys:
        sql += "\nGROUP BY " + ", ".join(str(i + 1) for i in range(keys))
        tie_break = ", ".join(str(i + 1) for i in range(keys))
        first = tie_break if q.grain else f"{keys + 1} {q.order} NULLS LAST, {tie_break}"
        sql += f"\nORDER BY {first}"
    return sql + f"\nLIMIT {q.limit}", params
