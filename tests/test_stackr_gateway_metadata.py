"""The gateway accepts what the libraries send it.

LiteLLM refuses a request whose metadata has a key on its list of provider settings, such as
`workspace_id`, and adds to that list in patch releases. This runs that check, in the version
compose.yaml pins, on the metadata artifactr's and reflexr's gateways make.
"""

import asyncio
import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from opentelemetry.sdk.trace import TracerProvider

from artifactr.core import UserActor
from artifactr.litellm import LiteLLMGateway as ArtifactrGateway
from reflexr.core import UserActor as ReflexrUserActor
from reflexr.litellm import LiteLLMGateway as ReflexrGateway

# uv fetches LiteLLM and all its proxy needs first, which can take a slow runner over a minute.
pytestmark = pytest.mark.timeout(300)

STACKR = Path(__file__).parent.parent / "packages" / "stackr"
WORKSPACE = SimpleNamespace(tenant_id="acme", workspace_id="launch")
# The proxy's check of a request's body, before it looks at the key. None: accepted.
CHECK = """
import json, sys
from litellm.proxy.auth.auth_utils import is_request_body_safe

def refusal(body):
    try:
        is_request_body_safe(body, general_settings={}, llm_router=None, model="default")
    except ValueError as error:
        return str(error)

json.dump([refusal(body) for body in json.load(sys.stdin)], sys.stdout)
"""


def refusals(bodies: list[dict[str, Any]]) -> list[str | None]:
    """What the gateway's LiteLLM says of each body: why it refuses it, or None."""
    image = yaml.safe_load((STACKR / "compose.yaml").read_text())["services"]["litellm"]["image"]
    version = re.search(r":v(\d+\.\d+\.\d+)@", image)
    assert version, image
    run = ["uv", "run", "--quiet", "--isolated", "--no-project", "--python", "3.12"]
    done = subprocess.run(
        [*run, "--with", f"litellm[proxy]=={version[1]}", "python", "-c", CHECK],
        input=json.dumps(bodies),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


async def sent() -> dict[str, dict[str, Any]]:
    """The body each library adds to a model request, for a person's run that is traced."""
    session = SimpleNamespace(
        workspace=WORKSPACE, thread_id="t1", run_id="r1", on_behalf_of=UserActor(id="ada")
    )
    reaction = SimpleNamespace(
        workspace=WORKSPACE,
        run=SimpleNamespace(id="r1", rule="app:triage", scope_key="[]", correlation_id="c1"),
        events=[SimpleNamespace(actor=ReflexrUserActor(id="ada"))],
    )
    with TracerProvider().get_tracer("test").start_as_current_span("run"):
        artifactr, _ = await ArtifactrGateway().request_options(cast(Any, session))
        reflexr, _ = await ReflexrGateway().request_options(cast(Any, reaction))
    return {"artifactr": artifactr, "reflexr": reflexr}


def test_the_gateway_accepts_the_libraries_metadata() -> None:
    bodies = asyncio.run(sent())
    for library, body in bodies.items():
        # Each optional field is there, so the check below covers it.
        assert {"trace_user_id", "existing_trace_id"} <= body["metadata"].keys(), library
    refused = {"metadata": {"workspace_id": "launch"}}
    *accepted, refusal = refusals([*bodies.values(), refused])
    assert dict(zip(bodies, accepted, strict=True)) == {"artifactr": None, "reflexr": None}
    # The check still refuses something, so accepting the rest says something.
    assert refusal is not None
    assert "workspace_id is not allowed" in refusal
