import pytest

from ecc_brain.redact import MASK, has_key, redact, redact_tree

# Built at run time so secret scanners do not flag this file.
FAKE = "Zx9" + "q7Lm2" * 5


@pytest.mark.parametrize(
    "template",
    [
        "export API_KEY={s}",
        "export API_KEY='{s}' && make",
        'curl -H "X-Api-Key: {s}" https://example.com',
        "curl -H 'Authorization: Bearer {s}' https://example.com",
        "tool --api-key {s} run",
        "tool --token={s} run",
        "DB_PASSWORD={s} ./start",
        '{{"client_secret": "{s}"}}',
        "git clone https://user:{s}@example.com/x.git",
        "ghp_{s}",
        "sk-proj-{s}",
        "xoxb-{s}",
        "ops_{s}",
        "github_pat_{s}",
        "-----BEGIN PRIVATE KEY-----\n{s}\n-----END PRIVATE KEY-----",
    ],
)
def test_secret_never_survives(template):
    cleaned = redact(template.format(s=FAKE))
    assert FAKE not in cleaned
    assert MASK in cleaned


def test_aws_key_id_and_jwt_are_masked():
    aws = "AKIA" + "ABCDEFGHIJKLMNOP"
    jwt = "eyJ" + "hbGciOiJI" + ".eyJ" + "zdWIiOiIx" + ".SflKxwRJSM"
    assert aws not in redact(f"id {aws}")
    assert jwt not in redact(f"cookie {jwt}")


def test_values_of_secret_environment_variables_are_masked(monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_KEY", "plain-looking-value")
    assert "plain-looking-value" not in redact("the server said plain-looking-value")


def test_ordinary_text_is_untouched():
    text = "def token_count(text): return len(text)  # keyboard, monkey, 3 tokens"
    assert redact(text) == text


def test_command_shape_is_kept():
    assert redact(f"export API_KEY={FAKE} && make test") == f"export API_KEY={MASK} && make test"


def test_redact_tree_reaches_nested_values_and_errors():
    tree = {"a": [f"API_KEY={FAKE}", (f"--token {FAKE}",)], "n": 3}
    cleaned = redact_tree(tree)
    assert FAKE not in repr(cleaned)
    assert cleaned["n"] == 3
    assert FAKE not in repr(redact_tree(ValueError(f"API_KEY={FAKE}")))


@pytest.mark.parametrize(
    "code",
    [
        "token = get_token(user)",
        "client = Client(api_key=api_key, password=settings.password)",
        "def login(password: str, token: str | None = None) -> bool:",
        'API_KEY = os.environ["API_KEY"]',
        "if token == expected_token:",
        "assert token != previous",
        "password=None",
    ],
)
def test_source_code_that_only_handles_secrets_is_untouched(code):
    assert redact(code) == code


def test_has_key_spots_real_key_shapes_but_not_code():
    assert has_key(f"x = 'ghp_{FAKE}'")
    assert not has_key("token = get_token(user)")
