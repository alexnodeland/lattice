# ADR-0108: What a model holds, and how full a chat is

**Status:** Accepted, amended 2026-12-24 (see Amendment)
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

Part of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s first Tracking item. It builds only the knowledge and its display: not compaction, summaries, clearing, search or any `compact:*` setting.

## Context

A chat that outgrows its model fails the turn, and a small local model gets there first. Before anything can decide when to compact, lattice has to know two things it doesn't today: how many tokens a model holds, and how many a chat uses.

What a model holds was checked against a real stack, not read from documentation: llama.cpp b13688 serving Qwen3.5-4B, started with `-c 4096`, behind LiteLLM 1.108.35, the version stackr pins (from PyPI, run as `litellm --config`, not the pinned image).

- **llama.cpp has two figures.** `/props` says `n_ctx` 4096, the size it was started with; `/v1/models` says `meta.n_ctx` 4096 and `meta.n_ctx_train` 262144, the model's nominal size, 64 times larger. A request of 7,010 tokens through LiteLLM was refused by the server with `n_prompt_tokens: 7010, n_ctx: 4096`, so the figure that counts is the first. The server had four slots, and the limit was still the whole `n_ctx`.
- **LiteLLM never asks the server.** A group's `max_input_tokens`, in `/v1/models`, `/model/info` and `/model_group/info` alike, comes from its bundled prices or from the group's `model_info` in the config. A local group of `openai/<name>` with no `model_info` has none (`null`). It was read here with the master key; a tenant's virtual key was not tried, and the application reads with its default `LITELLM_API_KEY`.
- **A figure can come from another group.** Two groups with identical `litellm_params` (`openai/qwen` at the same server), one with `model_info.max_input_tokens` and one without, both reported it; with the second changed to `openai/qwen2` it reported none. The cause wasn't traced; the lesson is that a group's figure is the operator's, and shouldn't be read as its own because it is there.
- **A wildcard group is a guess.** `wild/*` over `openai/*` listed OpenAI's own sizes for the names it knows (272,000 for `gpt-5.2`), whatever the server behind it was started with. stackr's `upstream/*` and `omlx/*` groups have the same shape.
- **What a request used** is recorded by each run ([ADR-0096](0096-a-run-counts-each-model-request-exactly-live-and-at-its-end.md)), as the provider counted it: LiteLLM's `prompt_tokens` for Anthropic includes the cache reads and writes (`anthropic/chat/transformation.py` adds both), and pydantic-ai's `input_tokens` is that figure, so a long hosted chat with caching on doesn't read as nearly empty. LiteLLM returns the group's name as the response's `model`, so a step's model and the model asked for agree for a named group.

## Decision

**What a model holds is the operator's figure, else the gateway's, else unknown.**

- **Unknown is a value** (`ContextWindow(tokens=None, source=None)`), never 0, never unlimited and never a default. Every consumer must handle it, and the display says it.
- **The operator's figure wins,** because the gateway's may be a model's nominal size, or inherited from another group. The operator writes it as `context` in `LITELLM_MODELS`, an entry per model, including `default` and `fast`. For a local model it is llama.cpp's `-c`. A figure is a whole number above 0; anything else is refused when the settings load.
- **The gateway's figure** is `max_input_tokens` of its `GET /v1/models`, read with the gateway's key and kept five minutes (thirty seconds when the answer was empty, so a gateway that starts later is asked again soon). A gateway that is down, refuses or answers anything else gives no figures: every model is unknown, and nothing raises. The figure is labelled `source: "gateway"`, so a display can say where it came from.
- **A model the operator didn't list is unknown,** since a turn would answer it with the agent's model and a notice (ADR-0097).
- **Not built:** reading `/props` from lattice (the application doesn't know the server's address, only the gateway's), and learning the figure from an overflow error, whose body names `n_ctx`. Both can come with compaction. The first is a way for `make` to check the operator's `context` against `/props`.

**How full a chat is** is a measured part and an estimated part, kept apart in the API:

- **Measured:** the last model request the thread's log counted: its input tokens, which are the whole prompt including instructions and tools, plus its output tokens less the reasoning tokens where the provider says so, since a reasoning model's thinking isn't sent back. It is the last step with a duration of the latest run that ended or paused with steps; a stopped or failed run's extra step is no request.
- **Estimated:** the messages posted since that run ended, notices included, as the UTF-8 bytes over 3.6, rounded up, plus 5 for each message's frame. A tool result is a part of a run, so it is in a measurement, and no estimate covers one.
- **One function.** `lattice_core.context.context_fill` sums them and divides by the window; `artifactr.core.thread_usage` reads the log, and `thread_context` joins the two. The compaction to come calls the same, and the portal only draws what `GET /v1/workspaces/{id}/threads/{thread}/context?model=` returns. A host passes `window_of` to `artifactr_router`; without it every window is unknown.
- **Three cases have their own answer** (`ContextFill.basis`):
  - `measured`: a request of the model that will answer counted the chat. `used_tokens` and, with a window, `fraction`.
  - `not_measured`: no request yet. `used_tokens` and `fraction` are `null`, though the messages' estimate is given as a lower bound: every request carries the agent's instructions and tools, which measured 8,187 tokens for the template application's first request and 2,054 for docplan's, and an estimate of the messages alone would read a few percent for a chat whose next request is mostly instructions and tools.
  - `other_model`: the counting request went to another model than the one the next message asks for (`model`, as `post_message` names it; omitted for the agent's own), whose tokenizer counts differently. The count is shown as that model's.
  A model of unknown size has `fraction: null` in every case, and its tokens are still given.
- **It is a read beside the thread, not a field of it.** `Thread` is a stored entity and the catalog's result for `artifactr.read_thread`, which MCP and portr serve too; a figure that depends on the host's gateway and on the next message's model doesn't belong in it, and the thread page takes its state from the stream, not from that read. So `GET .../threads/{thread_id}/context` is a route of its own, `calls_none`, with the access of reading the thread and the log. The page asks when its menu opens, and again after a run ends or the model changes.

## How far off was it

Measured through LiteLLM and llama.cpp, with docplan's captured request (2,083 tokens, with its tools) and the estimate applied to the follow-ups a person might send, against the next request's real `prompt_tokens`:

| Follow-up | Real prompt | Predicted | Error of the whole |
|---|---|---|---|
| 2 characters | 2,136 | 2,131 | −0.2% |
| 23 characters | 2,140 | 2,137 | −0.1% |
| 87 characters | 2,155 | 2,157 | +0.1% |
| 148 characters | 2,164 | 2,172 | +0.4% |
| 665 characters | 2,266 | 2,315 | +2.2% |

The estimated part alone was off by 3 to 8 tokens on the short messages, and 35% over on the longest (190 against 141). With the model reasoning (Qwen3.5's default), the same follow-ups came out 2.6% to 4.9% over, because llama.cpp doesn't say how many of the 60 output tokens were reasoning, and they aren't carried. An estimate that errs high is the safe side, and a gateway that reports `reasoning_tokens` is corrected.

The estimator's divisor was set from the model's own tokenizer on 93 samples of real text and six of other languages, in tokens per 3.6 UTF-8 bytes: what people write (English prose, code, JSON) came out 0 to 13% over; Japanese and Russian 90% over, which is safe; and text of emoji 32% under, which isn't. A tool result's text (JSON from a tool) is 33% under, and is why it is never estimated. The tokenizers of hosted models weren't measured.

## Options considered

### Option A: The operator's figure, else the gateway's, else unknown (chosen)

| Dimension | Assessment |
|---|---|
| Correctness | The operator can set the figure that counts; the gateway's covers hosted models with no setting |
| Honesty | Unknown is shown as unknown |
| Cost | One setting per local model; one cached read of the gateway |

### Option B: Read `/props` from lattice

Rejected for now: stackr's application knows the gateway, not the model server behind it, and LiteLLM's `api_base` is not in a list a tenant's key may read. It would be right for a model server the application is given the address of.

### Option C: The gateway's figure alone

Rejected: for local servers it is missing or nominal, which are the models that need it most.

### Option D: A default figure for unknown models

Rejected: any number is a guess, and a guess that is too large lets a turn fail, and one too small compacts a chat that fit.

### Option E: Estimate the whole chat from its text

Rejected: the instructions and tools are most of a small request, and nothing in the messages shows them.

## Consequences

- **Easier:** compaction, and a chat's menu, ask one function. A local model's real limit is one setting, and a model without one says so.
- **Harder:** the operator of a local model has to write `context` beside the `-c` they started the server with, and the two can drift; a request over the limit still fails with the server's own error.
- **To revisit:** reading the limit from `/props` or from an overflow error; a run's live `usage` frames, which could update the figure during a turn (it is of the last finished request); the hosted models' tokenizers for the estimate; a message that reached a running turn after its last request, which no part counts.
- **Releases:** artifactr now imports `lattice_core.context`, which lattice-core's next release has. Raising its `lattice-core-ai` floor is the release step ([lattice ADR-0029](../../adr/0029-each-wheel-checked-at-its-floors.md)).

## Action items

1. [x] `lattice_core.context`, `fetch_windows` and `GatewayWindows`
2. [x] `artifactr.core.thread_usage` and `thread_context`, `Workspace.thread_usage`, and `GET .../threads/{thread_id}/context`
3. [x] stackr's template: `context` in `LITELLM_MODELS`, and the route's `window_of`
4. [ ] portalr shows it in the chat's menu

## Amendment (2026-12-24): the estimate may be below 0

A compaction ([ADR-0110](0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)) makes the next request shorter than the last one counted. The count stays the basis, since it holds the instructions and the tools, and `estimated_tokens` takes off what was left out until a request is counted again. So it is below 0 where more was left out than has been said since. `used_tokens` is then part estimate, as it is above 0: whoever shows it says "about" wherever `estimated_tokens` isn't 0.
