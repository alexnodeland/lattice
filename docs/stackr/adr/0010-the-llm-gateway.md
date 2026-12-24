# ADR-0010: The LLM gateway

**Status:** Accepted, amended by [ADR-0047](0047-an-upstream-gateway-for-the-model-groups.md) and on 2026-10-27, 2026-10-31 and 2026-12-23 (below)
**Date:** 2026-09-28
**Deciders:** Alex Nodeland

## Context

RFC-0001 puts the LiteLLM proxy in front of every model: model aliases in the style already in use (with an OpenRouter wildcard and local servers), model groups with fallbacks, a team per tenant with budgets and rate limits, guardrails selected per request, and telemetry that continues the application's trace. The libraries reach it through pydantic-ai's `LiteLLMProvider` ([artifactr ADR-0031](../../artifactr/adr/0031-litellm-proxy-first.md)); to them it is the LLM gateway port ([ADR-0005](0005-ports-and-adapters-for-the-stack.md)).

Checking LiteLLM 1.103.0, the current release, against its source settled what the RFC left open:

- **Licensing.** Teams, virtual keys, budgets and rate limits are open source. Guardrails attached to a team or key, and guardrails with per-request parameters, need an Enterprise licence. The built-in content filter (regular-expression PII masking and prompt-injection categories), Presidio and several hosted checks are open source; `hide-secrets` is licensed code.
- **Failure modes.** The proxy has no configuration validator. It starts without a guardrail it can't load, logging an error, and ignores unknown keys in most sections.
- **Telemetry.** Its OpenTelemetry integration continues an incoming `traceparent`. Version 2 of that integration makes the proxy's FastAPI server span the root, with GenAI attributes, and leaves prompts and responses out unless asked. It also records token usage, cost and duration metrics, labelled with per-key identifiers unless those are excluded.
- **Tenancy.** A team alias isn't unique, but a team id is.
- **Testing.** A key can send a mocked response only if its team allows it, and a mocked call is routed, filtered, priced, charged and traced like a real one.

## Decision

- **The LiteLLM proxy, pinned to a release, configured in `deploy/litellm/config.yaml`,** published on port 4400 (LiteLLM's default, 4000, is commonly taken).
- **Models:**
  - aliases for Anthropic, OpenAI and Gemini models
  - an `openrouter/*` wildcard
  - LM Studio and an `omlx/*` wildcard, on the host through `host.docker.internal`
  - the model groups `default` and `fast`, each falling back across providers in `router_settings.fallbacks`

  Applications name groups or aliases, never providers.

- **A team per tenant,** with the id `tenant-<name>`, a budget per period, and optional rate limits and model list, created by `scripts/create-tenant` (`make tenant NAME=...`). It is idempotent: the team is looked up by id, and a key is created only for a new key alias, since a key's secret can't be read back. Applications use a team's keys; the master key only administers the proxy.
- **Two guardrails, open source and in process:** `pii-mask` (masks email addresses, phone and social security numbers, card numbers and cloud and GitHub credentials) and `prompt-injection` (blocks jailbreak, system-prompt and data-exfiltration attempts), both from LiteLLM's content filter. They are off by default and chosen per request with `"guardrails": [...]`, which is how the libraries' `[litellm]` extras apply a workspace's or rule's policy. A blocked request is an HTTP 400 naming the guardrail. Presidio needs two more services and stays an option; licensed guardrails are not used.
- **Guarding against silent failure:** `make validate` checks the configuration statically (model groups that fallbacks name, open guardrail integrations and modes, every `os.environ/` reference set in `compose.yaml`, no keys in the file), and the smoke test checks that the running proxy loaded every guardrail and model group.
- **Telemetry:** version 2 of the OpenTelemetry integration, sending traces and metrics to the Collector over OTLP HTTP, only when the `observability` profile runs. The metrics keep model, provider and team (the tenant), and exclude per-key and per-deployment identifiers, as the libraries' cardinality policy does.
- **State:** its database `litellm` on the database adapter, created by `db-init` ([ADR-0008](0008-langfuse-and-its-services.md)); routing state and a 10-minute response cache in database 1 of the shared Valkey. The master key and the salt key that encrypts stored credentials are generated into `.env`; the salt key never changes.
- **Offline and predictable:** the proxy uses the model prices bundled with its release, and reads no `.env` of its own.
- **The smoke test** creates a key on a `stackr-smoke` team that alone allows mocked responses, and checks routing, both guardrails, price, recorded spend, and the trace continuing through the proxy, with no provider key.

## Options considered

### Guardrails

| Option | Licence | Extra services | Per tenant |
|---|---|---|---|
| **LiteLLM's content filter, chosen per request (chosen)** | Open source | None | Per request, by the libraries' policy |
| Presidio | Open source | Analyzer and anonymizer | Per request |
| Guardrails attached to teams or keys | Enterprise | Depends | Per team |
| Hosted checks (Lakera, OpenAI moderation) | Open source integration | A third-party API | Per request |

### Telemetry integration

| Option | Continues `traceparent` | Prompts on spans | Root span |
|---|---|---|---|
| **Version 2 (chosen)** | Yes | Off unless asked | The proxy's HTTP server span |
| Version 1 (the default) | Yes | On unless turned off | A span of LiteLLM's own |

## Consequences

- Easier: routing, fallbacks and guardrails change in one file, for every application and library.
- Easier: a request's trace runs from the application through the proxy to the provider call, in Tempo and in Langfuse, and spend breaks down by tenant.
- Harder: guardrails are chosen per request, so an application that forgets to ask gets none. The libraries' policies are where the defaults live.
- Harder: Langfuse lists the proxy's Redis and PostgreSQL spans as generations, because they carry `gen_ai.request.model`; they carry no usage or cost, so totals are right.
- Revisit: team-level guardrails if an Enterprise licence is ever in place, and Presidio if regular expressions miss too much.

## Action items

1. [x] The `gateway` profile, `scripts/create-tenant`, the guardrails and telemetry (RFC-0001 phase 4).
2. [ ] Dashboards for the gateway's usage and cost, beside the libraries' own.

## Amendment (2026-10-27): `prompt-injection` reads tool results

`prompt-injection` read every message of a request: the system prompt, the person's prompt, the model's replies and the arguments of its tool calls, and tool results. Its categories are word lists; `prompt_injection_jailbreak` blocks at high severity when a word such as "enter" and one such as "unlimited" fall in one sentence, and sentences end only at `.`, `!` or `?`, so a page of markup is a few very long sentences. An agent asked for a landing page wrote one into a mini-app tool's arguments; the tool succeeded, and the next request of the turn, which carried those arguments, was blocked (`conditional match 'enter + unlimited' detected (severity: high)`). Every later request of that thread would have been blocked too, since each carries the thread's history.

The guardrail now has `scan_only_tool_results: true` (LiteLLM v1.103.0, applied to any guardrail from the configuration file): it reads tool-role messages only, and skips the system prompt, the person's prompt, and the model's replies, tool arguments and tool definitions. A request without a tool result isn't scanned. The proxy applies this to every client that asks for `prompt-injection`, not only the libraries.

- **Kept:** injection through what tools bring back: fetched web pages, the contents of files a connector or tool read, another service's answers.
- **Lost:** the word-list check of everything in user and system messages: the person's own prompt, and outside text that arrives there instead of through a tool, such as an email, a document or a web page the person pasted or attached, or that a client puts in a system prompt. That text is as untrusted as a tool result and is no longer scanned. The person is an authenticated user of the tenant, in their own workspace, and the provider's own safety still applies to direct prompts; a word list was a weak defence against a determined person, or a crafted document, anyway.
- **Still possible:** a false positive on a tool result that repeats generated content. artifactr's `read_artifact` returns a mini app's whole HTML, so an agent that reads a generated app back can block its thread one step later, as before ([#830](https://github.com/alexnodeland/lattice/issues/830)).
- **Not chosen:** a higher severity threshold (the match was already `high`); sending the guardrail only on a turn's first request, or when the newest message is the person's (the thread's history still carries the model's tool arguments, so its next turn is blocked too); `skip_tool_message_in_guardrail` (it keeps the model's tool arguments, where the page was); `experimental_use_latest_role_message_only` (read only by the Bedrock and Prisma AIRS guardrails at this version, not by the content filter).
- **Revisit:** choosing the guardrail per tool, so a result from a tool that only echoes what the model made (artifactr's mini-app and artifact tools) isn't scanned while one from an outside source is. The proxy can't tell tools apart in a tool message, so that would be the libraries' `GuardrailPolicy` choosing per request from the newest tool result.

## Amendment (2026-10-31): a mini app's HTML read without the guardrail

The 2026-10-27 amendment's "still possible" case, and its "revisit", are settled by the libraries ([artifactr ADR-0098](../../artifactr/adr/0098-a-mini-apps-html-read-by-its-own-tool-whose-results-skip-prompt-injection.md), [#830](https://github.com/alexnodeland/lattice/issues/830)). The proxy's configuration doesn't change.

- **artifactr's `read_artifact` shows a mini app without its HTML.** Its `read_app` returns the HTML alone, which only an agent writes.
- **artifactr's `LiteLLMGateway` leaves `prompt-injection` out of a request whose every tool result came from `read_app`.** It reads every tool result in the request, the history's too, not only the newest, so one from any other tool keeps the guardrail for the whole request.
- **Still possible:** a thread whose history also holds an outside tool result, such as a fetched page, is scanned whole, and an app's HTML in it can still block it. Taint tracking ([#903](https://github.com/alexnodeland/lattice/issues/903)) is the lasting answer.

## Amendment (2026-12-23): `pii-mask` runs on every request

`pii-mask` ran only on a request that asked for it. The libraries ask on every request, but a tenant's key used by anything else got no masking, which the consequences above name: "an application that forgets to ask gets none". It now has `default_on: true` ([#1062](https://github.com/alexnodeland/lattice/issues/1062)). `prompt-injection` is still chosen per request, since it is about tool results.

What follows was seen on the gateway's image, LiteLLM v1.103.0 with no licence, in front of a stand-in for a provider that recorded what reached it:

- **Every kind of request is masked:** chat completions, `/v1/responses`, `/v1/messages` and embeddings, with no `guardrails` field, with an empty one, and with one that names only `prompt-injection`. As before, that is every message sent to the model, the conversation's earlier replies and tool arguments among them, and not what the model answers.
- **A request can't turn it off.** LiteLLM reads its opt-outs only from what an administrator set on the key or team; the same fields in a request's body, metadata or headers are ignored or refused, also when they are wrapped as LiteLLM wraps an administrator's settings (`user_api_key_team_metadata`): 540 such requests, on the four routes, and none reached the provider unmasked. A tenant's key can't change its team or key either.
- **An administrator can, for one tenant.** `opted_out_global_guardrails: ["pii-mask"]` in the team's metadata does it, and needs no licence. The team-wide `disable_global_guardrails` is refused without one.
- **A workspace's or rule's policy can't turn it off any more.** Leaving `pii-mask` out of `LITELLM_GUARDRAILS`, or of what a `GuardrailPolicy` returns, no longer stops it: those now only add guardrails. An opt-out per workspace waits for [#1058](https://github.com/alexnodeland/lattice/issues/1058).
- **The header can mislead.** For a tenant that opted out, a request that still asks for `pii-mask` isn't masked, though `x-litellm-applied-guardrails` names it. The header is evidence only for a guardrail the request didn't ask for, so the smoke test's request no longer asks.
- **Harder: two of its patterns are broad.** `aws_secret_key` is any 40 letters, digits, `/`, `+` or `=`, so a Git commit's full hash is masked, and `us_phone` is any 10 digits, so a Unix time in seconds is. The libraries' requests were already masked this way. A tenant whose requests carry code or logs may need the opt-out until #1058 narrows them.

## Amendment (2026-12-23): LiteLLM's long-term line

The gateway runs LiteLLM 1.108.33, up from 1.103.0. LiteLLM published advisories in November and December that 1.103 has no fix for, two of them critical: [GHSA-pr9m-xfj5-j534](https://github.com/BerriAI/litellm/security/advisories/GHSA-pr9m-xfj5-j534) and [GHSA-6g5v-v6mm-qqfv](https://github.com/BerriAI/litellm/security/advisories/GHSA-6g5v-v6mm-qqfv).

- **It stays on 1.108,** which LiteLLM maintains as a long-term line: security fixes come to it as patches. Renovate offers only that line's versions. The image stackr runs, `litellm-non_root`, isn't published for the versions after 1.110.4, which has the same flaws, so following the newest version of the image would have kept them.
- **1.108.33, not the two patches after it,** which came out on the day of this change. The one advisory they add a fix for, [GHSA-w5h5-479w-p5hx](https://github.com/BerriAI/litellm/security/advisories/GHSA-w5h5-479w-p5hx), needs JWT or SSO sign-in to the proxy, which stackr doesn't set up. A deployment that has added either should take 1.108.34 or later.
- **An existing database upgrades as the proxy starts.** A team, its budget and its key, made on 1.103.0, work on 1.108.33. Its migrations have no way back: back up the `litellm` database first.
- **Update the applications first, then the gateway.** This version refuses a request whose metadata has a `workspace_id`, which it now reads as a provider's setting, and artifactr up to 0.11.1 and reflexr up to 0.6.2 send one: every model request of theirs gets a 401. The versions after them send `workspace` instead, which the old gateway accepts too. LiteLLM can be told to allow the field, but only together with the setting it protects, so stackr doesn't. A test holds what the libraries send to the pinned version's own check.
- **To revisit:** the next long-term line, or another image, before LiteLLM stops maintaining 1.108.

## Amendment (2026-12-24): 1.108.35

The gateway runs LiteLLM 1.108.35, the latest patch of the 1.108 line, which has the fix for [GHSA-w5h5-479w-p5hx](https://github.com/BerriAI/litellm/security/advisories/GHSA-w5h5-479w-p5hx) that 1.108.33 lacks.

- **No new migrations.** A database made by 1.108.33 has the same 222 as 1.108.35's, so nothing about the database changes, and the old version starts on it again. The 1.103.0 to 1.108.x warning above, that a migration has no way back, still holds for that move.
- **Nothing in the settings stackr sets changes.** 1.108.34 changed first SSO and JWT sign-ins to match a user by exact email, and adds `LITELLM_EMAIL_FALLBACK_LINKS_ANY_USER`; stackr sets up neither. 1.108.35's `Action required` is for the built-in PgBouncer with the spend-log collector sidecar, which stackr doesn't run.
- **Tested** on a database and a Valkey made by 1.108.33: a team, a user and keys with budgets and time limits kept their spend, models and limits; each old key made a request, an expired and an over-budget one were still refused, a response cached before was still a cache hit, and the `workspace_id` refusal above held.
