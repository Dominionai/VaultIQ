from app.evaluation.llm import ExtractiveLLM, RecordingLLM, judge_faithfulness
from app.llm.prompts import build_messages
from app.vectorstore.base import SearchHit


def hit(number, text):
    return SearchHit(
        document_id=number,
        category="general",
        title=f"Doc {number}",
        filename=f"doc{number}.md",
        chunk_index=0,
        page=None,
        text=text,
        score=0.9,
    )


class ScriptedLLM:
    def __init__(self, reply):
        self.reply = reply
        self.received = None

    def generate(self, messages):
        self.received = messages
        return self.reply


def test_extractive_llm_quotes_every_excerpt_with_its_citation():
    messages = build_messages(
        "q",
        [hit(1, "Leave is 21 days.\n\nCarry over 5 days."), hit(2, "Remote work is 2 days.")],
        [],
    )

    answer = ExtractiveLLM().generate(messages)

    assert "Leave is 21 days. Carry over 5 days. [1]" in answer
    assert "Remote work is 2 days. [2]" in answer


def test_extractive_llm_handles_missing_context():
    assert (
        ExtractiveLLM().generate([{"role": "user", "content": "hello"}])
        == "No context was provided."
    )


def test_recording_llm_passes_through_and_remembers_prompts():
    recorder = RecordingLLM(ScriptedLLM("the reply"))

    reply = recorder.generate(
        [{"role": "system", "content": "rules"}, {"role": "user", "content": "question"}]
    )

    assert reply == "the reply"
    assert recorder.take_prompts() == "rules\nquestion"


def test_take_prompts_clears_the_record():
    recorder = RecordingLLM(ScriptedLLM("r"))
    recorder.generate([{"role": "user", "content": "first"}])
    recorder.take_prompts()
    recorder.generate([{"role": "user", "content": "second"}])

    assert recorder.take_prompts() == "second"


def test_judge_reads_pass_fail_and_unclear_verdicts():
    assert judge_faithfulness(ScriptedLLM("PASS"), context="c", answer="a") is True
    assert judge_faithfulness(ScriptedLLM("  pass. looks fine"), context="c", answer="a") is True
    assert judge_faithfulness(ScriptedLLM("FAIL"), context="c", answer="a") is False
    assert judge_faithfulness(ScriptedLLM("I am not sure"), context="c", answer="a") is None


def test_judge_prompt_contains_the_context_and_the_answer():
    judge = ScriptedLLM("PASS")

    judge_faithfulness(judge, context="CONTEXT-TEXT", answer="ANSWER-TEXT")

    prompt = judge.received[0]["content"]
    assert "CONTEXT-TEXT" in prompt and "ANSWER-TEXT" in prompt
