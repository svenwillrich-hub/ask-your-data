from datetime import date
from types import SimpleNamespace as Obj

import pytest

from ask_your_data.demo import connect
from ask_your_data.engine import Engine
from ask_your_data.semantic import NotAllowed, Query, compile_sql, layer
from ask_your_data.translate import CannotAnswer, ClaudeTranslator, KeywordTranslator

TODAY = date(2025, 12, 31)


@pytest.fixture(scope="module")
def con():
    return connect()


def engine(con, role="management", translator=None):
    return Engine(con, translator or KeywordTranslator(), role)


def test_revenue_matches_a_hand_written_query(con):
    expected = con.execute(
        "SELECT sum(quantity * unit_price * (1 - discount)) FROM orders "
        "WHERE NOT returned AND year(order_date) = 2025").fetchone()[0]
    got = engine(con).ask("What was our revenue in 2025?", TODAY).rows[0][0]
    assert float(got) == pytest.approx(float(expected))


def test_every_metric_and_dimension_runs(con):
    for metric in layer()["metrics"]:
        q = Query(metrics=[metric], dimensions=list(layer()["dimensions"])[:3], grain="year")
        assert engine(con).run(q).rows


def test_row_filter_holds_even_if_the_question_asks_for_more(con):
    q = Query(metrics=["orders"], dimensions=["region"], filters={"region": ["South", "North"]})
    assert [r[0] for r in engine(con, "sales_north").run(q).rows] == ["North"]
    only_south = Query(metrics=["orders"], dimensions=["region"], filters={"region": ["South"]})
    assert engine(con, "sales_north").run(only_south).rows == []


def test_denied_metric(con):
    with pytest.raises(NotAllowed):
        engine(con, "marketing").ask("margin by region", TODAY)


def test_values_never_end_up_in_the_sql_text(con):
    evil = "x'); DROP TABLE orders; --"
    q = Query(metrics=["orders"], filters={"product": [evil]})
    sql, params = compile_sql(q, "management")
    assert evil not in sql and [evil] in params
    engine(con).run(q)
    assert con.execute("SELECT count(*) FROM orders").fetchone()[0] == 12_000


@pytest.mark.parametrize("bad", [
    dict(metrics=["revenue; DROP TABLE orders"]),
    dict(metrics=["orders"], dimensions=["password"]),
    dict(metrics=["orders"], filters={"region": ["Atlantis"]}),
])
def test_unknown_names_are_rejected(con, bad):
    with pytest.raises(ValueError, match="Unknown"):
        engine(con).run(Query(**bad))


def test_connection_cannot_read_files(con):
    with pytest.raises(Exception, match="(?i)disabled|permission"):
        con.execute("SELECT * FROM read_csv('/etc/passwd')")


class FakeClaude:
    """Plays back prepared replies and records what was sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []
        self.messages = Obj(create=self._create)

    def _create(self, **kwargs):
        self.sent.append({**kwargs, "messages": list(kwargs["messages"])})
        return Obj(content=[self.replies.pop(0)])


def call(**query):
    return Obj(type="tool_use", id="t1", input=query)


def test_llm_answer_is_executed(con):
    fake = FakeClaude(call(metrics=["orders"], dimensions=["segment"]))
    answer = engine(con, translator=ClaudeTranslator(fake)).ask("Orders per segment?", TODAY)
    assert sum(r[1] for r in answer.rows) == 12_000


def test_llm_gets_one_chance_to_correct_itself():
    fake = FakeClaude(call(metrics=["sales_volume"]), call(metrics=["revenue"]))
    assert ClaudeTranslator(fake).translate("Sales?", TODAY).metrics == ["revenue"]
    assert "Unknown metrics" in fake.sent[1]["messages"][-1]["content"][0]["content"]


def test_llm_may_decline():
    fake = FakeClaude(Obj(type="text", text="There is no salary data."))
    with pytest.raises(CannotAnswer, match="salary"):
        ClaudeTranslator(fake).translate("What does the CEO earn?", TODAY)


def test_prompt_contains_definitions_but_no_data(con):
    fake = FakeClaude(call(metrics=["orders"]))
    ClaudeTranslator(fake).translate("Orders?", TODAY)
    assert "without returned orders" in fake.sent[0]["system"]
    assert con.execute("SELECT name FROM products").fetchone()[0] not in str(fake.sent)
