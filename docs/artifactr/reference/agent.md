# artifactr.agent

::: artifactr.agent
    options:
      members: false
      show_root_heading: false
      show_root_toc_entry: false

## The capability

See [The agent](../guides/agent.md).

::: artifactr.agent.ArtifactWorkspace

::: artifactr.agent.Session

::: artifactr.agent.RunFailure

::: artifactr.agent.Trigger

::: artifactr.agent.load_history

::: artifactr.agent.last_seen

::: artifactr.agent.cleared

## Running agents in threads

See [Running the agent](../guides/agent.md#running-the-agent).

::: artifactr.agent.Runner

::: artifactr.agent.RunHandle

::: artifactr.agent.Sent

::: artifactr.agent.CommandResults

::: artifactr.agent.InMemoryCommandResults

::: artifactr.agent.CommandKey

::: artifactr.agent.TurnContext

::: artifactr.agent.TurnEvaluator

::: artifactr.agent.EndedTurn

::: artifactr.agent.TurnOutcome

## A model, or a tool, that sends nothing

See [A model that sends nothing](../guides/live-output.md#a-model-that-sends-nothing).

::: artifactr.agent.Liveness

::: artifactr.agent.is_local_model

::: artifactr.agent.ModelStalled

::: artifactr.agent.ToolStalled

## Scripted models

See [Testing your application](../guides/testing.md#scripting-the-model).

::: artifactr.agent.function_model

::: artifactr.agent.Respond

## Live output

See [Live output](../guides/live-output.md).

::: artifactr.agent.ArtifactDraft

::: artifactr.agent.forward_live

::: artifactr.agent.to_live

::: artifactr.agent.LiveChannel

::: artifactr.agent.FanoutChannel

::: artifactr.agent.NullChannel

## Tool helpers

The generic tools, and helpers for writing your own.

::: artifactr.agent.artifact_tools

::: artifactr.agent.describe_outcome

::: artifactr.agent.submit

::: artifactr.agent.artifact_text

::: artifactr.agent.list_artifacts_text

## Naming the tools as capabilities

See [lattice ADR-0050](../../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md) and [The thread agent's own tools](../architecture.md#capabilities).

::: artifactr.agent.ARTIFACT_TOOLS

::: artifactr.agent.ASK_USER

::: artifactr.agent.SEARCH_CAPABILITIES

::: artifactr.agent.own_capability

::: artifactr.agent.thread_caller

::: artifactr.agent.thread_taint
