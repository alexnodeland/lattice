# Changelog

## [0.29.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.28.0...lattice-core-v0.29.0) (2026-12-27)


### Features

* **streams:** a stream asks again who may read it ([#1968](https://github.com/alexnodeland/lattice/issues/1968)) ([01cd9b2](https://github.com/alexnodeland/lattice/commit/01cd9b25f05ac6aec2f24f37c36dda45a1e42930))

## [0.28.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.27.0...lattice-core-v0.28.0) (2026-12-27)


### Features

* **artifactr:** a new chat is named by a small model beside its first turn ([#1938](https://github.com/alexnodeland/lattice/issues/1938)) ([3d99919](https://github.com/alexnodeland/lattice/commit/3d99919f89a50e7c9ddc67b32e5949b258d0bda7))

## [0.27.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.26.0...lattice-core-v0.27.0) (2026-12-27)


### Features

* **core:** a limit on the size of a request's body and a WebSocket's message ([#1929](https://github.com/alexnodeland/lattice/issues/1929)) ([cdd4c60](https://github.com/alexnodeland/lattice/commit/cdd4c60d81e6d7d4cf7c16db1726823a5658d934))

## [0.26.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.25.0...lattice-core-v0.26.0) (2026-12-26)


### Features

* **artifactr:** a chat whose model doesn't count its tokens says so, in place of 0% ([#1893](https://github.com/alexnodeland/lattice/issues/1893)) ([b41dcb0](https://github.com/alexnodeland/lattice/commit/b41dcb0b12285c8f7a697826424781d49e6750e8))

## [0.25.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.24.1...lattice-core-v0.25.0) (2026-12-26)


### Features

* **artifactr:** a turn that reaches its limit of requests stops, keeps its work, and says so ([#1883](https://github.com/alexnodeland/lattice/issues/1883)) ([daa017f](https://github.com/alexnodeland/lattice/commit/daa017ff06d080489667bd9c39171e85f2422586))

## [0.24.1](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.24.0...lattice-core-v0.24.1) (2026-12-26)


### Bug Fixes

* tell a call sent back to be tried again from a result, as pydantic-ai 2.60 and later keep it ([#1832](https://github.com/alexnodeland/lattice/issues/1832)) ([d92a956](https://github.com/alexnodeland/lattice/commit/d92a956cce813d816c35186964a03fb211bf3a2e))

## [0.24.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.23.0...lattice-core-v0.24.0) (2026-12-26)


### ⚠ BREAKING CHANGES

* **artifactr:** some of what `artifactr.agent.compaction`, `artifactr.agent.full` and `artifactr.agent.summary` export has changed for whoever imports it directly; none of it is in the reference, and nothing in lattice's other packages uses it. `stays_from` is now `parts_of`, `Cover` has no `upto`, `Compactable` takes the thread's context, and `summary.instruction` takes the older messages in place of a number.

### Features

* **artifactr:** compact a chat in one of three ways, with people's own words kept in each ([#1743](https://github.com/alexnodeland/lattice/issues/1743)) ([414c7a1](https://github.com/alexnodeland/lattice/commit/414c7a11d7dae27f4492b5b01bf62a0bd4d8762e))

## [0.23.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.22.0...lattice-core-v0.23.0) (2026-12-25)


### Features

* **core:** a setting that is a preference, which the nearest layer decides ([#1736](https://github.com/alexnodeland/lattice/issues/1736)) ([a538100](https://github.com/alexnodeland/lattice/commit/a538100103f0b79df1e85776138d6c20f0e624e9))

## [0.22.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.21.1...lattice-core-v0.22.0) (2026-12-25)


### Features

* **artifactr:** refuse a message to a full chat before it is posted, and say what helps ([#1730](https://github.com/alexnodeland/lattice/issues/1730)) ([767afa2](https://github.com/alexnodeland/lattice/commit/767afa2668672e851148c27aecb102d919ed5dc4))

## [0.21.1](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.21.0...lattice-core-v0.21.1) (2026-12-25)


### Bug Fixes

* **grantr:** don't show an approval about a restricted item, or let it be approved, by someone it is restricted from ([#1687](https://github.com/alexnodeland/lattice/issues/1687)) ([d694ecb](https://github.com/alexnodeland/lattice/commit/d694ecb65c1db81d04287960a33e3e6735e5f2d7))

## [0.21.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.20.0...lattice-core-v0.21.0) (2026-12-25)


### Features

* **grantr:** a person's own settings, starting with how long chats compact ([#1679](https://github.com/alexnodeland/lattice/issues/1679)) ([0752009](https://github.com/alexnodeland/lattice/commit/075200952f2293639693e5feb7448741c02515a0))
* **portalr:** say on the chat's approval card what the agent had read ([#1680](https://github.com/alexnodeland/lattice/issues/1680)) ([06fe64a](https://github.com/alexnodeland/lattice/commit/06fe64ae5cb2ff5f6fa20035297b1e1d9e368124))

## [0.20.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.19.0...lattice-core-v0.20.0) (2026-12-25)


### Features

* **artifactr:** compact a long chat on demand, by leaving old tool results out of each request ([#1671](https://github.com/alexnodeland/lattice/issues/1671)) ([426e655](https://github.com/alexnodeland/lattice/commit/426e655d6cd30bd7bd0e496648907fc82acd87fe))

## [0.19.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.18.0...lattice-core-v0.19.0) (2026-12-25)


### Features

* **core:** know how much a model holds, and how full a chat is ([#1637](https://github.com/alexnodeland/lattice/issues/1637)) ([eee97ed](https://github.com/alexnodeland/lattice/commit/eee97ed2471f3439adc43ab87939f0587cad6cba))
* **stackr:** send the template's agents' tools through the enforcer ([#1641](https://github.com/alexnodeland/lattice/issues/1641)) ([d0edcc7](https://github.com/alexnodeland/lattice/commit/d0edcc771c999bcb3e4164177d99580fe2d3b70e))

## [0.18.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.17.0...lattice-core-v0.18.0) (2026-12-24)


### Features

* **core:** let a run act as a service principal's own key ([#1635](https://github.com/alexnodeland/lattice/issues/1635)) ([3032591](https://github.com/alexnodeland/lattice/commit/303259103ce4d547045a5be6643b5880c68e08ee))

## [0.17.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.16.0...lattice-core-v0.17.0) (2026-12-24)


### Features

* **grants:** let a person who is alone approve what their agent asks ([#1615](https://github.com/alexnodeland/lattice/issues/1615)) ([e6c5d3e](https://github.com/alexnodeland/lattice/commit/e6c5d3eb139e74b9d2e9c0071cf99fb5b1acba86))

## [0.16.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.15.0...lattice-core-v0.16.0) (2026-12-24)


### ⚠ BREAKING CHANGES

* **connect:** a connected app's edit that deletes, FreeCAD's `delete_object`, waits for a person's approval. An agent given `connected_app_tools(...)` needs `DeferredToolRequests` among its output types, as one with code tools already does, or that call fails. Pass `Connection(ask=())` to keep it unasked.

### Features

* **connect:** ask a person before a connected app's edit that deletes ([#1616](https://github.com/alexnodeland/lattice/issues/1616)) ([2ce4b18](https://github.com/alexnodeland/lattice/commit/2ce4b188af2adb4ce2058645a47ecc93de601387))

## [0.15.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.14.1...lattice-core-v0.15.0) (2026-12-24)


### Features

* **core:** take an agent's own tools through the enforcer where they run ([#1592](https://github.com/alexnodeland/lattice/issues/1592)) ([b99290e](https://github.com/alexnodeland/lattice/commit/b99290eed4fbbc345f04763da6fad57a52e27a85))

## [0.14.1](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.14.0...lattice-core-v0.14.1) (2026-12-24)


### Bug Fixes

* **ui:** halve what a request sends, and let strict local models answer it ([#1582](https://github.com/alexnodeland/lattice/issues/1582)) ([d335a91](https://github.com/alexnodeland/lattice/commit/d335a91c68ebe4218b745ec5187532cbb580cede))

## [0.14.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.13.0...lattice-core-v0.14.0) (2026-12-24)


### Features

* **core:** decide a tainted caller's calls from three settings that only tighten ([#1570](https://github.com/alexnodeland/lattice/issues/1570)) ([8043abe](https://github.com/alexnodeland/lattice/commit/8043abea4e9406ee37f5309baf9c61913ebe0603))

## [0.13.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.12.2...lattice-core-v0.13.0) (2026-12-24)


### Features

* **core:** render Envoy's egress configuration, and decide the authorizer's answer ([#1521](https://github.com/alexnodeland/lattice/issues/1521)) ([32beddf](https://github.com/alexnodeland/lattice/commit/32beddfd419ffdf89d5a9b2919b8dc291ca3746b))

## [0.12.2](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.12.1...lattice-core-v0.12.2) (2026-12-23)


### Bug Fixes

* **otel:** hide an access token in the spans FastAPI makes itself ([#1419](https://github.com/alexnodeland/lattice/issues/1419)) ([f030ac7](https://github.com/alexnodeland/lattice/commit/f030ac7fd225e403e9ff5ae895e461b9a3538c51))

## [0.12.1](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.12.0...lattice-core-v0.12.1) (2026-12-23)


### Bug Fixes

* **otel:** run on OpenTelemetry 1.46, whose logs API is public and passes shutdown a timeout ([#1408](https://github.com/alexnodeland/lattice/issues/1408)) ([3316a06](https://github.com/alexnodeland/lattice/commit/3316a06fcf150e850e54c406c919a75874d7a5b9))

## [0.12.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.11.0...lattice-core-v0.12.0) (2026-11-02)


### ⚠ BREAKING CHANGES

* **core:** `lattice_core.capabilities.Scope.workspace_id` is `str | None`, and `Integrations.is_enabled`, `Settings.value` and grantr's `Holds` take a workspace that may be None. An application's own implementation of one of them, or its own `Provider`, must accept None, which a tenant-wide command's call passes.

### Features

* **core:** tenant-wide commands, called with no workspace and checked on the tenant (ADR-0044) ([#1382](https://github.com/alexnodeland/lattice/issues/1382)) ([97c80a5](https://github.com/alexnodeland/lattice/commit/97c80a5ebe70cbe0bf86c2bb4b709f66d035fdf8))

## [0.11.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.10.0...lattice-core-v0.11.0) (2026-11-01)


### Features

* **core:** parity: every operation names its command, and one test holds the catalogs to grantr (RFC-0014 P13) ([#1366](https://github.com/alexnodeland/lattice/issues/1366)) ([0138269](https://github.com/alexnodeland/lattice/commit/013826911c9cb515ef3c45ad49c0afb396f876de))

## [0.10.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.9.0...lattice-core-v0.10.0) (2026-11-01)


### Features

* **core:** lattice_core.commands: the command declaration every surface reads (RFC-0014 phase 1) ([#1314](https://github.com/alexnodeland/lattice/issues/1314)) ([ea3151a](https://github.com/alexnodeland/lattice/commit/ea3151a341586dcbc0cd9b3d69f70bf0ffea4257))

## [0.9.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.8.0...lattice-core-v0.9.0) (2026-11-01)


### Features

* **core:** the conformance harness, the secrets port's suite and a pytest plugin (RFC-0011 phase 5) ([#1306](https://github.com/alexnodeland/lattice/issues/1306)) ([7139fec](https://github.com/alexnodeland/lattice/commit/7139fecd596a58a8bcc3850decd4d9f3dfe05f44))

## [0.8.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.7.0...lattice-core-v0.8.0) (2026-11-01)


### Features

* **core,portalr:** an approval's deadline is the workspace's approve-within setting (RFC-0011 phase 3) ([#1303](https://github.com/alexnodeland/lattice/issues/1303)) ([fa19735](https://github.com/alexnodeland/lattice/commit/fa19735166dcd4da2ecfd56b3085b17f42942b0b))

## [0.7.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.6.1...lattice-core-v0.7.0) (2026-11-01)


### Features

* **core,grantr,portalr:** ask approval by the tiers a union-resolved setting names, and confirm admin_high by its caller (RFC-0011 phase 3) ([#1286](https://github.com/alexnodeland/lattice/issues/1286)) ([6d54b2c](https://github.com/alexnodeland/lattice/commit/6d54b2cb851fcb7e4253d8e371369cbc95462186))

## [0.6.1](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.6.0...lattice-core-v0.6.1) (2026-11-01)


### Bug Fixes

* **core:** let an approval through only for the call that asked it ([#1283](https://github.com/alexnodeland/lattice/issues/1283)) ([713403b](https://github.com/alexnodeland/lattice/commit/713403bc3365e60c840e90a2056888089da61ae1))

## [0.6.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.5.0...lattice-core-v0.6.0) (2026-10-31)


### Features

* **core:** add the enforcement path and the agents bridge (RFC-0011 phase 2) ([#1267](https://github.com/alexnodeland/lattice/issues/1267)) ([727b27f](https://github.com/alexnodeland/lattice/commit/727b27fd7e7ee9527e1bd306507f8be6fc78303c))

## [0.5.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.4.0...lattice-core-v0.5.0) (2026-10-31)


### Features

* **core:** add the secrets, egress and adapters contracts (RFC-0011 phase 1) ([#1259](https://github.com/alexnodeland/lattice/issues/1259)) ([9091208](https://github.com/alexnodeland/lattice/commit/90912081a6227a2778466abc07473ad48dd526e5))

## [0.4.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.3.0...lattice-core-v0.4.0) (2026-10-31)


### Features

* **core:** add the approval contract (RFC-0011 phase 1) ([#1258](https://github.com/alexnodeland/lattice/issues/1258)) ([5b31e2b](https://github.com/alexnodeland/lattice/commit/5b31e2b4b9c1c9be68f7054b896edd84d7b6bb25))

## [0.3.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.2.0...lattice-core-v0.3.0) (2026-10-31)


### Features

* **core:** add the capability registry contract (RFC-0011 phase 1) ([#1241](https://github.com/alexnodeland/lattice/issues/1241)) ([0f29524](https://github.com/alexnodeland/lattice/commit/0f29524a232a89960833b1a544df98deef0d6746)), closes [#940](https://github.com/alexnodeland/lattice/issues/940)

## [0.2.0](https://github.com/alexnodeland/lattice/compare/lattice-core-v0.1.0...lattice-core-v0.2.0) (2026-10-29)


### Features

* **artifactr,portalr:** connected apps, an operator's own FreeCAD or Blender through a vetted MCP server, code approved on every call ([#450](https://github.com/alexnodeland/lattice/issues/450)) ([5fbb431](https://github.com/alexnodeland/lattice/commit/5fbb431eb763dffa58d946bb25917121fda54067))
* **artifactr:** diagrams' data: an element-scoped patch, its checks and what the agent reads, with diagrams off by default ([#563](https://github.com/alexnodeland/lattice/issues/563)) ([9f8f2d5](https://github.com/alexnodeland/lattice/commit/9f8f2d571a766e78c8a3e86693732608dbb9a6d8))
* **files:** Blender as native files, on the script dialect, with no file that may run Python ([#445](https://github.com/alexnodeland/lattice/issues/445)) ([6b55967](https://github.com/alexnodeland/lattice/commit/6b5596713c023bf205cefcb4d42cdeede7dec9e4))
* **files:** every crafting app declared once, on two dialects' adapters, pinned on its own ([#394](https://github.com/alexnodeland/lattice/issues/394)) ([3d1c635](https://github.com/alexnodeland/lattice/commit/3d1c635b07c7cb2eb4dad039c206a08196bc6760))
* **files:** FilmCraft, EffectCraft and SoundCraft projects as native files, kept only whole, and LightCraft export only ([#447](https://github.com/alexnodeland/lattice/issues/447)) ([0d6d4db](https://github.com/alexnodeland/lattice/commit/0d6d4db26591566314383282e6a163062dd42373))
* **files:** FreeCAD as native files, on a script dialect, with no Python a file or an agent brings ([#428](https://github.com/alexnodeland/lattice/issues/428)) ([2bced02](https://github.com/alexnodeland/lattice/commit/2bced0258e8bc8c9f819445b34ce0b8704163483))
* **integrations:** one switch per workspace for every integration: lattice-core's port, grantr's store and artifactr's gate ([#369](https://github.com/alexnodeland/lattice/issues/369)) ([bec7dfd](https://github.com/alexnodeland/lattice/commit/bec7dfd99b4d35a74bea8cd757e941b0d9df315b))
* **lattice-core,artifactr:** a connected app's tools narrowed per workspace, and the operator's offer of reads and edits ([#645](https://github.com/alexnodeland/lattice/issues/645)) ([b50d261](https://github.com/alexnodeland/lattice/commit/b50d2617f7a5259d0bedf374b2f942971447d287))
* **lattice-core,grantr,artifactr:** settings each tier may only narrow, stored and audited in grantr, and a connected app's hourly limit read from them ([#609](https://github.com/alexnodeland/lattice/issues/609)) ([8b23639](https://github.com/alexnodeland/lattice/commit/8b236399fdcf3bd7cfb87dd89f3cdaec89e1022c))
* **portalr,artifactr,lattice-core:** several portal origins, with aliases beside each and a union policy ([#792](https://github.com/alexnodeland/lattice/issues/792)) ([87e3949](https://github.com/alexnodeland/lattice/commit/87e3949c7a3d38d3bac2f8c4c2c1087c368fcf6e))
* **portalr,grantr,lattice-core:** admin's Settings page, where a level's limits are lowered at the version read, and a changed registry's clamping flagged ([#625](https://github.com/alexnodeland/lattice/issues/625)) ([759505c](https://github.com/alexnodeland/lattice/commit/759505ca8ff08ade1929a2b165c7d00d054311b9))
* **portalr,lattice-core,grantr:** a connected app's tools chosen in admin by checkbox, each with its risk, and Settings opened to a workspace's admins ([#661](https://github.com/alexnodeland/lattice/issues/661)) ([1cf8395](https://github.com/alexnodeland/lattice/commit/1cf83959913d9ba7b5681e861a98be76be157fc9))
* **ui:** forms and dashboards in the chat, portalr's renderers, phase 1 of RFC-0005 ([#392](https://github.com/alexnodeland/lattice/issues/392)) ([c78e43e](https://github.com/alexnodeland/lattice/commit/c78e43e03be8dc296700e2e30b7569f3a35ba851))


### Bug Fixes

* four CI tickets: the select's Tab test, a warning for a second configure_telemetry, and the image tasks' compose projects ([#345](https://github.com/alexnodeland/lattice/issues/345)) ([09b0389](https://github.com/alexnodeland/lattice/commit/09b0389283d63744e324f66e0454a6e8f029e653)), closes [#193](https://github.com/alexnodeland/lattice/issues/193)

## 0.1.0 (2026-10-17)


### Features

* **artifactr,reflexr:** LiteLLM requests carry the trace tags Langfuse propagates ([#203](https://github.com/alexnodeland/lattice/issues/203)) ([f8423ca](https://github.com/alexnodeland/lattice/commit/f8423ca118385eb81d7a33b0ea405970c7cb05da))
* **lattice-core:** a tenant-workspace tag on every LiteLLM request, so spend reads per tenant's workspace ([#190](https://github.com/alexnodeland/lattice/issues/190)) ([95ffe96](https://github.com/alexnodeland/lattice/commit/95ffe9641ecce3797dcfa6dd2276cdcb08d00920))
* **lattice-core:** one package for what the libraries share, starting with tag_required and the NUL check ([#175](https://github.com/alexnodeland/lattice/issues/175)) ([e3074fc](https://github.com/alexnodeland/lattice/commit/e3074fc6afd9e362f263dc8964fe386e8fa65efa))
* **lattice-core:** the OpenTelemetry setup, Langfuse's span filters, the LiteLLM model and the logging guard ([#187](https://github.com/alexnodeland/lattice/issues/187)) ([508d276](https://github.com/alexnodeland/lattice/commit/508d2761b583837e2aeb99880e930a75ed4c32c3))
* **lattice-core:** the routers' refusal schema, shared by artifactr, reflexr and portalr ([#200](https://github.com/alexnodeland/lattice/issues/200)) ([1b335b1](https://github.com/alexnodeland/lattice/commit/1b335b1320d8d6ec14a185e4911e9c0c94dac221))
* **lattice-core:** the SQL helpers the libraries' storages share, behind a sql extra ([#186](https://github.com/alexnodeland/lattice/issues/186)) ([9b6a571](https://github.com/alexnodeland/lattice/commit/9b6a57144d9efdfd933d66b80a86a87ce7e10a8c))

## Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
