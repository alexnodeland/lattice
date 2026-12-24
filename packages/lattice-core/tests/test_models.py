"""is_local_model: a model served on the operator's own hardware, told by its name."""

from lattice_core.models import is_local_model


def test_a_local_model_is_known_by_its_name_and_the_application_has_the_last_word() -> None:
    assert is_local_model("ollama/llama3")
    assert is_local_model("lm_studio/qwen")
    assert is_local_model("local")
    assert is_local_model("local-fast")
    assert not is_local_model("default")
    assert not is_local_model("anthropic/claude-sonnet")
    assert not is_local_model("unknown-thing"), "unknown is hosted"
    assert is_local_model("default", local={"default"})
    assert not is_local_model("ollama/llama3", hosted={"ollama/llama3"})
    assert not is_local_model("x", local={"x"}, hosted={"x"}), "hosted wins"
