from datetime import date

from cagip.copilot import answer_question
from cagip.synthetic import seed_database


def test_copilot_answers_supported_intent_and_refuses_sql(local_database):
    seed_database(force=True, seed=12)
    answer = answer_question("What was total spend?")
    assert answer["supported"] is True
    assert "transactions" in answer["evidence"][0]
    assert "recipe" in answer
    blocked = answer_question("SELECT * FROM transactions")
    assert blocked["supported"] is False
    assert "can’t run SQL" in blocked["answer"]
    unsupported = answer_question("Predict supplier bankruptcy probability")
    assert unsupported["supported"] is False

