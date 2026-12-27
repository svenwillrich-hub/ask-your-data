"""Measure a translator: python evals/run.py [--llm]

Compares result tables, not query texts, because different queries can give the same answer.
Row order counts only if the question asks for a ranking.
"""

import argparse
from pathlib import Path

import yaml

from ask_your_data.demo import connect
from ask_your_data.engine import Engine
from ask_your_data.semantic import Query
from ask_your_data.translate import CannotAnswer, ClaudeTranslator, KeywordTranslator

CASES = yaml.safe_load(Path(__file__).with_name("questions.yaml").read_text("utf-8"))


def evaluate(translator) -> list[tuple[str, str]]:
    engine, outcomes = Engine(connect(), translator, "management"), []
    for case in CASES["questions"]:
        try:
            got = engine.ask(case["q"], CASES["today"])
        except (CannotAnswer, ValueError):
            outcomes.append((case["q"], "correct refusal" if "refuse" in case else "no answer"))
            continue
        if "refuse" in case:
            outcomes.append((case["q"], "wrong: should refuse"))
            continue
        expected = Query.model_validate(case["a"])
        want = engine.run(expected)
        rows, wanted = got.rows, want.rows
        if expected.limit == 100:  # no ranking asked for
            rows, wanted = sorted(rows), sorted(wanted)
        same = got.columns == want.columns and rows == wanted
        outcomes.append((case["q"], "correct" if same else "wrong"))
    return outcomes


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--llm", action="store_true")
    outcomes = evaluate(ClaudeTranslator() if p.parse_args().llm else KeywordTranslator())
    for question, outcome in outcomes:
        print(f"{outcome:22} {question}")
    good = sum(o.startswith("correct") for _, o in outcomes)
    silent = sum(o.startswith("wrong") for _, o in outcomes)
    print(f"\n{good} of {len(outcomes)} right, {silent} confidently wrong")
