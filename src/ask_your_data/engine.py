from dataclasses import dataclass
from datetime import date

import duckdb

from .semantic import Query, compile_sql, layer
from .translate import Translator


@dataclass(frozen=True)
class Answer:
    query: Query
    sql: str
    columns: list[str]
    rows: list[tuple]
    explanation: str


class Engine:
    def __init__(self, con: duckdb.DuckDBPyConnection, translator: Translator, role: str):
        self.con, self.translator, self.role = con, translator, role

    def ask(self, question: str, today: date | None = None) -> Answer:
        return self.run(self.translator.translate(question, today or date.today()))

    def run(self, q: Query) -> Answer:
        sql, params = compile_sql(q, self.role)
        cursor = self.con.execute(sql, params)
        return Answer(q, sql, [c[0] for c in cursor.description], cursor.fetchall(),
                      self._explain(q))

    def _explain(self, q: Query) -> str:
        """Says how the question was understood, so a wrong reading is noticed."""
        model = layer()
        parts = [f"{m} = {model['metrics'][m]['description']}" for m in q.metrics]
        parts += [f"{d}: {', '.join(v)}" for d, v in q.filters.items()]
        if q.start or q.end:
            parts.append(f"period: {q.start or 'start'} to {q.end or 'today'}")
        parts += [f"your role only sees {d}: {', '.join(v)}"
                  for d, v in model["roles"][self.role].get("rows", {}).items()]
        return "; ".join(parts)
