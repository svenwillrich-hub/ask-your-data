"""From question to Query. Two translators with the same interface.

``KeywordTranslator`` needs no key and is the baseline a language model has to beat.
``ClaudeTranslator`` sends only the question and the semantic layer, never any data.
"""

import os
import re
from calendar import monthrange
from datetime import date
from typing import Protocol

from pydantic import ValidationError

from .semantic import Query, layer

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]


class CannotAnswer(Exception):
    """The question is outside of what the semantic layer covers."""


class Translator(Protocol):
    def translate(self, question: str, today: date) -> Query: ...


class KeywordTranslator:
    def translate(self, question: str, today: date) -> Query:
        text = question.lower()
        metrics = [m for m, d in layer()["metrics"].items() if self._hit(text, d["synonyms"])]
        if not metrics:
            raise CannotAnswer("No known metric in this question.")
        dimensions, filters = [], {}
        for name, d in layer()["dimensions"].items():
            found = [v for v in d.get("values", []) if re.search(rf"\b{v.lower()}\b", text)]
            if found:
                filters[name] = found
            elif self._hit(text, d["synonyms"]):
                dimensions.append(name)
        grain = next((g for g in ("month", "quarter", "year")
                      if re.search(rf"\b(per|by|each) {g}\b|\b{g}ly\b", text)), None)
        top = re.search(r"\b(?:top|best|bottom|worst) (\d+)\b", text)
        start, end = self._period(text, today)
        return Query(
            metrics=metrics, dimensions=dimensions, filters=filters, grain=grain,
            start=start, end=end, limit=int(top[1]) if top else 100,
            order="asc" if re.search(r"\b(lowest|worst|bottom|least)\b", text) else "desc",
        )

    @staticmethod
    def _hit(text: str, words: list[str]) -> bool:
        return any(re.search(rf"\b{re.escape(w)}s?\b", text) for w in words)

    @staticmethod
    def _period(text: str, today: date) -> tuple[date | None, date | None]:
        year = re.search(r"\b(20\d\d)\b", text)
        y = int(year[1]) if year else today.year
        if "last year" in text:
            return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
        if q := re.search(r"\bq([1-4])\b", text):
            last = int(q[1]) * 3
            return date(y, last - 2, 1), date(y, last, monthrange(y, last)[1])
        for i, month in enumerate(MONTHS, 1):
            if re.search(rf"\bin {month}\b", text):
                return date(y, i, 1), date(y, i, monthrange(y, i)[1])
        return (date(y, 1, 1), date(y, 12, 31)) if year or "this year" in text else (None, None)


class ClaudeTranslator:
    def __init__(self, client=None, model: str | None = None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client, self.model = client, model or os.environ.get("ASK_MODEL", "claude-sonnet-5-6")

    def translate(self, question: str, today: date) -> Query:
        messages = [{"role": "user", "content": question}]
        for attempt in range(2):
            reply = self.client.messages.create(
                model=self.model, max_tokens=2000, system=self._system(today), messages=messages,
                tools=[{
                    "name": "run_query",
                    "description": "Answer the question from the semantic layer.",
                    "input_schema": Query.model_json_schema(),
                }],
            )
            call = next((b for b in reply.content if b.type == "tool_use"), None)
            if call is None:
                text = " ".join(b.text for b in reply.content if b.type == "text")
                raise CannotAnswer(text or "The model gave no answer.")
            try:
                q = Query.model_validate(call.input)
                self._check_names(q)
                return q
            except (ValidationError, ValueError) as e:
                if attempt:
                    raise CannotAnswer(f"No valid query after two attempts: {e}") from e
                messages += [
                    {"role": "assistant", "content": reply.content},
                    {"role": "user", "content": [{
                        "type": "tool_result", "tool_use_id": call.id, "is_error": True,
                        "content": str(e)}]},
                ]
        raise AssertionError("unreachable")

    @staticmethod
    def _check_names(q: Query) -> None:
        for kind, names in (("metrics", q.metrics), ("dimensions", [*q.dimensions, *q.filters])):
            if unknown := set(names) - set(layer()[kind]):
                raise ValueError(f"Unknown {kind}: {sorted(unknown)}. Known: {list(layer()[kind])}")

    @staticmethod
    def _system(today: date) -> str:
        lines = [f"Translate business questions into run_query calls. Today is {today}.", "",
                 "Metrics:"]
        lines += [f"- {m}: {d['description']}" for m, d in layer()["metrics"].items()]
        lines += ["", "Dimensions:"]
        lines += [f"- {n}: {d['description']}" + (f" {d['values']}" if "values" in d else "")
                  for n, d in layer()["dimensions"].items()]
        lines += ["", "If the metrics and dimensions do not cover the question, do not call the "
                  "tool. Say in one sentence what is missing. Never approximate with a "
                  "different metric."]
        return "\n".join(lines)
