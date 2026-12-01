"""The answer configuration is frozen for the main measurement (E50).

A failing test here means prompt, decoding, budget or config layout changed. That is allowed only
together with a new decision and new FROZEN_* values, never silently between development and test.
"""
from wipro.answer_generation import (ANSWER_VERSION, CONTEXT_BUDGET, FROZEN_CONFIG_ID, FROZEN_MODEL,
                                     FROZEN_MODEL_DIGEST, FROZEN_PROMPT_SHA256, FROZEN_TOKENIZER, MAX_CHUNKS,
                                     MAX_NEW_TOKENS, AnswerGenerator, prompt_sha256)


def frozen_generator():
    return AnswerGenerator(None, FROZEN_MODEL, len, tokenizer_id=FROZEN_TOKENIZER, model_digest=FROZEN_MODEL_DIGEST)


def test_frozen_values():
    assert (ANSWER_VERSION, MAX_CHUNKS, CONTEXT_BUDGET, MAX_NEW_TOKENS) == ('answer-v1', 5, 4000, 512)
    assert prompt_sha256() == FROZEN_PROMPT_SHA256
    generator = frozen_generator()
    assert generator.options() == {'temperature': 0, 'seed': 0, 'num_ctx': 8192, 'num_predict': 512}
    assert generator.think is False


def test_config_id_of_the_development_runs_is_reproduced():
    # Same id as every answer of the development runs on the server (27.11. and 01.12.2026).
    assert frozen_generator().config_id() == FROZEN_CONFIG_ID
