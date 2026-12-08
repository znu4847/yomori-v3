from yomori.agent import prompts


def test_defaults_without_env(monkeypatch):
    for name in (prompts.PROVIDER_ENV, prompts.MODEL_ENV, prompts.HEAVY_MODEL_ENV):
        monkeypatch.delenv(name, raising=False)
    assert prompts.provider() == "openai-api"
    assert prompts.model("check_words") == "gpt-5.6-luna"
    assert prompts.model("kanji_readings") == "gpt-5.6-terra"


def test_env_overrides_provider_and_models(monkeypatch):
    monkeypatch.setenv(prompts.PROVIDER_ENV, "openrouter")
    monkeypatch.setenv(prompts.MODEL_ENV, "some/light")
    monkeypatch.setenv(prompts.HEAVY_MODEL_ENV, "some/heavy")
    assert prompts.provider() == "openrouter"
    assert prompts.model("card_agent") == "some/light"
    assert prompts.model("kanji_readings") == "some/heavy"


def test_empty_env_falls_back(monkeypatch):
    monkeypatch.setenv(prompts.PROVIDER_ENV, "")
    monkeypatch.setenv(prompts.MODEL_ENV, "")
    assert prompts.provider() == "openai-api"
    assert prompts.model("relate") == "gpt-5.6-luna"
