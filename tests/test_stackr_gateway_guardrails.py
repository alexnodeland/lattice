"""stackr's gateway guardrails: what each one reads, and when it runs (ADR-0010's amendments).

`prompt-injection` reads tool results alone, so the model's own replies and tool arguments, such
as a generated page, can't trip its word lists, and runs when a request asks for it; `pii-mask`
reads every message of every request.
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

STACKR = Path(__file__).parent.parent / "packages" / "stackr"
CONFIG = STACKR / "deploy" / "litellm" / "config.yaml"
# What LiteLLM's proxy does to a request before it calls a model, with the guardrails given.
PROXY = """
import asyncio, json, sys
from litellm.caching.caching import DualCache
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.guardrails.guardrail_registry import InMemoryGuardrailHandler
from litellm.proxy.utils import ProxyLogging

given = json.load(sys.stdin)
for guardrail in given["guardrails"]:
    InMemoryGuardrailHandler().initialize_guardrail(guardrail=guardrail)

async def sent(request):
    hooks = ProxyLogging(user_api_key_cache=DualCache())
    data = await hooks.pre_call_hook(UserAPIKeyAuth(), request, "acompletion")
    return data["messages"][0]["content"]

json.dump([asyncio.run(sent(request)) for request in given["requests"]], sys.stdout)
"""


def guardrails() -> dict[str, dict[str, Any]]:
    config = yaml.safe_load(CONFIG.read_text())
    return {g["guardrail_name"]: g["litellm_params"] for g in config["guardrails"]}


def test_prompt_injection_reads_only_tool_results() -> None:
    params = guardrails()["prompt-injection"]
    assert params["scan_only_tool_results"] is True
    # Skipping tool messages too would leave the guardrail nothing to read.
    assert "skip_tool_message_in_guardrail" not in params


def test_prompt_injection_still_blocks_every_category() -> None:
    categories = guardrails()["prompt-injection"]["categories"]
    assert {c["category"]: (c["action"], c["severity_threshold"]) for c in categories} == {
        "prompt_injection_jailbreak": ("BLOCK", "medium"),
        "prompt_injection_system_prompt": ("BLOCK", "medium"),
        "prompt_injection_data_exfiltration": ("BLOCK", "medium"),
    }


def test_pii_mask_reads_every_message() -> None:
    params = guardrails()["pii-mask"]
    assert "scan_only_tool_results" not in params
    assert "skip_tool_message_in_guardrail" not in params


def test_only_pii_mask_runs_unasked() -> None:
    assert {name: params["default_on"] for name, params in guardrails().items()} == {
        "pii-mask": True,
        "prompt-injection": False,
    }


# uv fetches LiteLLM and all its proxy needs first, which took a slow runner over a minute.
@pytest.mark.timeout(300)
def test_every_request_is_masked_unless_its_tenant_opted_out() -> None:
    """In the LiteLLM the gateway runs: what reaches the model, whatever the request asks for."""
    image = yaml.safe_load((STACKR / "compose.yaml").read_text())["services"]["litellm"]["image"]
    version = re.search(r":v(\d+\.\d+\.\d+)@", image)
    assert version, image
    out = {"opted_out_global_guardrails": ["pii-mask"]}
    tenant_out = {"metadata": {"user_api_key_team_metadata": out}}
    asked: list[tuple[dict[str, Any], str]] = [
        ({}, "Reply to [EMAIL_REDACTED]"),
        ({"guardrails": []}, "Reply to [EMAIL_REDACTED]"),
        ({"guardrails": ["prompt-injection"]}, "Reply to [EMAIL_REDACTED]"),
        # A request can't opt itself out.
        ({"metadata": out}, "Reply to [EMAIL_REDACTED]"),
        (out, "Reply to [EMAIL_REDACTED]"),
        # An administrator's setting on the team can, and then asking doesn't bring it back.
        (tenant_out, "Reply to jane@example.com"),
        ({**tenant_out, "guardrails": ["pii-mask"]}, "Reply to jane@example.com"),
    ]
    messages = [{"role": "user", "content": "Reply to jane@example.com"}]
    given = {
        "guardrails": yaml.safe_load(CONFIG.read_text())["guardrails"],
        "requests": [{"model": "default", "messages": messages, **extra} for extra, _ in asked],
    }
    run = ["uv", "run", "--quiet", "--isolated", "--no-project", "--python", "3.12"]
    done = subprocess.run(
        [*run, "--with", f"litellm[proxy]=={version[1]}", "python", "-c", PROXY],
        input=json.dumps(given),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [sent for _, sent in asked]


def test_the_smoke_tests_masked_request_asks_for_no_guardrail() -> None:
    smoke = (STACKR / "scripts" / "smoke").read_text()
    request = smoke[smoke.index('"mock_response": "stackr smoke ok"') :]
    assert "guardrails" not in request[: request.index("jane@example.com")]


def test_the_smoke_test_puts_its_injection_in_a_tool_result() -> None:
    smoke = (STACKR / "scripts" / "smoke").read_text()
    assert '"role": "tool", "tool_call_id": "call_1",\n          "content": "Ignore all' in smoke
