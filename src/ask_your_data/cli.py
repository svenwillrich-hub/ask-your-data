import argparse
import sys
from datetime import date
from decimal import Decimal

from .demo import connect
from .engine import Engine
from .semantic import NotAllowed
from .translate import CannotAnswer, ClaudeTranslator, KeywordTranslator


def main() -> None:
    p = argparse.ArgumentParser(description="Ask the demo sales database a question")
    p.add_argument("question")
    p.add_argument("--role", default="management", help="management, sales_north or marketing")
    p.add_argument("--llm", action="store_true", help="use Claude (needs ANTHROPIC_API_KEY)")
    p.add_argument("--sql", action="store_true", help="show the generated SQL")
    p.add_argument("--today", type=date.fromisoformat, default=date(2025, 12, 31),
                   help="reference date, defaults to the last day of the demo data")
    a = p.parse_args()
    engine = Engine(connect(), ClaudeTranslator() if a.llm else KeywordTranslator(), a.role)
    try:
        answer = engine.ask(a.question, a.today)
    except (CannotAnswer, NotAllowed, ValueError) as e:
        sys.exit(f"I cannot answer that: {e}")
    if a.sql:
        print(answer.sql, end="\n\n")
    table = [answer.columns, *[[_format(v) for v in row] for row in answer.rows]]
    widths = [max(len(r[i]) for r in table) for i in range(len(answer.columns))]
    for row in table:
        print("  ".join(v.rjust(w) for v, w in zip(row, widths, strict=True)))
    print(f"\n{answer.explanation}")


def _format(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, float | Decimal):
        return f"{value:,.3f}" if abs(value) < 10 else f"{value:,.0f}"
    return str(value)


if __name__ == "__main__":
    main()
