import pytest

from ecc_brain.models import model_for


def test_asks_the_gateway_for_a_role(monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_URL", "http://127.0.0.1:4000/v1")
    model = model_for("fast")
    assert model.model_name == "fast"
    assert str(model.openai_api_base) == "http://127.0.0.1:4000/v1"


def test_model_names_are_refused(monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_URL", "http://127.0.0.1:4000/v1")
    with pytest.raises(ValueError):
        model_for("some-vendor-model-9")


def test_no_gateway_is_an_error_not_a_silent_default(monkeypatch):
    monkeypatch.delenv("BRAIN_GATEWAY_URL", raising=False)
    with pytest.raises(RuntimeError):
        model_for("fast")


def test_plain_http_to_another_machine_is_refused(monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_URL", "http://10.0.0.5:4000/v1")
    with pytest.raises(ValueError):
        model_for("fast")


def test_key_does_not_show_when_the_model_is_printed(monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_URL", "https://gateway.example/v1")
    monkeypatch.setenv("BRAIN_GATEWAY_KEY", "do-not-print-me")
    assert "do-not-print-me" not in repr(model_for("reason"))


def test_temperature_is_left_to_the_gateway_unless_set(monkeypatch):
    # Current Claude models refuse any request that sets it.
    monkeypatch.setenv("BRAIN_GATEWAY_URL", "http://127.0.0.1:4000/v1")
    monkeypatch.delenv("BRAIN_TEMPERATURE", raising=False)
    assert "temperature" not in model_for("fast")._default_params
    monkeypatch.setenv("BRAIN_TEMPERATURE", "0")
    assert model_for("fast")._default_params["temperature"] == 0
