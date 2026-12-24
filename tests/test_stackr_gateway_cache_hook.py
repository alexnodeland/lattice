"""LiteLLM's hook places the Anthropic groups' prompt-cache breakpoints (ADR-0054) where the
gateway guide says, on an agent loop's messages. It runs the version compose.yaml pins, the one
the gateway runs, in an environment of its own: lattice's lock holds no LiteLLM (ADR-0008).
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

# Whichever runs first has uv fetch LiteLLM, which can take a slow runner over a minute.
pytestmark = pytest.mark.timeout(300)

STACKR = Path(__file__).parent.parent / "packages/stackr"
PROVIDERS = STACKR / "deploy/litellm/groups/providers.yaml"
HOOK = """
import json, sys
from litellm.integrations.anthropic_cache_control_hook import AnthropicCacheControlHook

given = json.load(sys.stdin)
_, messages, _ = AnthropicCacheControlHook().get_chat_completion_prompt(
    model=given["model"],
    messages=given["messages"],
    non_default_params={"cache_control_injection_points": given["points"]},
    prompt_id=None,
    prompt_variables=None,
    dynamic_callback_params={},
)
json.dump(messages, sys.stdout)
"""


def deployed() -> str:
    """The LiteLLM version of the gateway's image."""
    image = yaml.safe_load((STACKR / "compose.yaml").read_text())["services"]["litellm"]["image"]
    version = re.search(r":v(\d+\.\d+\.\d+)@", image)
    assert version, image
    return version[1]


def tool_loop() -> list[dict[str, Any]]:
    """An agent loop's messages as pydantic-ai's OpenAI model sends them, mid tool call."""
    return [
        {"role": "system", "content": "You are a helpful agent."},
        {"role": "user", "content": "What is the weather in Paris?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "weather", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "Sunny, 21C"},
        {"role": "user", "content": [{"type": "text", "text": "And tomorrow?"}]},
    ]


def marked(messages: list[dict[str, Any]]) -> list[int]:
    """The indexes of the messages a breakpoint landed on, with the first group's own points
    (every group's are the same: test_stackr_gateway_cache.py)."""
    group = yaml.safe_load(PROVIDERS.read_text())["model_list"][0]["litellm_params"]
    given = {
        "model": group["model"],
        "messages": messages,
        "points": group["cache_control_injection_points"],
    }
    run = ["uv", "run", "--quiet", "--isolated", "--no-project", "--python", "3.12"]
    done = subprocess.run(
        [*run, "--with", f"litellm=={deployed()}", "python", "-c", HOOK],
        input=json.dumps(given),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return [i for i, message in enumerate(json.loads(done.stdout)) if has_breakpoint(message)]


def has_breakpoint(message: dict[str, Any]) -> bool:
    content = message.get("content")
    return "cache_control" in message or (
        isinstance(content, list) and "cache_control" in content[-1]
    )


def test_the_breakpoints_land_on_the_system_prompt_and_the_last_message() -> None:
    assert marked(tool_loop()) == [0, 4]


def test_a_tool_result_last_takes_the_breakpoint() -> None:
    assert marked(tool_loop()[:4]) == [0, 3]


def test_an_assistant_tool_call_without_content_takes_none() -> None:
    """A known limit: a point on an assistant message that only calls tools is lost."""
    assert marked(tool_loop()[:3]) == [0]
