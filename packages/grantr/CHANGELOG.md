# Changelog

## [0.25.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.24.0...grantr-v0.25.0) (2026-12-27)


### Features

* **streams:** a stream asks again who may read it ([#1968](https://github.com/alexnodeland/lattice/issues/1968)) ([01cd9b2](https://github.com/alexnodeland/lattice/commit/01cd9b25f05ac6aec2f24f37c36dda45a1e42930))

## [0.24.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.23.0...grantr-v0.24.0) (2026-12-27)


### Features

* **artifactr:** a new chat is named by a small model beside its first turn ([#1938](https://github.com/alexnodeland/lattice/issues/1938)) ([3d99919](https://github.com/alexnodeland/lattice/commit/3d99919f89a50e7c9ddc67b32e5949b258d0bda7))

## [0.23.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.22.0...grantr-v0.23.0) (2026-12-27)


### Features

* **stackr:** install lattice from its own image, in an empty folder, with the first administrator ([#1936](https://github.com/alexnodeland/lattice/issues/1936)) ([1c31ce1](https://github.com/alexnodeland/lattice/commit/1c31ce1d89430020729f2407d918ae3512822c6a))

## [0.22.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.21.1...grantr-v0.22.0) (2026-12-26)


### Features

* **artifactr:** a turn that reaches its limit of requests stops, keeps its work, and says so ([#1883](https://github.com/alexnodeland/lattice/issues/1883)) ([daa017f](https://github.com/alexnodeland/lattice/commit/daa017ff06d080489667bd9c39171e85f2422586))

## [0.21.1](https://github.com/alexnodeland/lattice/compare/grantr-v0.21.0...grantr-v0.21.1) (2026-12-26)


### Bug Fixes

* **deps:** require the lattice-core that artifactr and grantr import ([#1858](https://github.com/alexnodeland/lattice/issues/1858)) ([275f41a](https://github.com/alexnodeland/lattice/commit/275f41a270e31cbc44ec3f16bc480445bd94e19d))

## [0.21.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.20.0...grantr-v0.21.0) (2026-12-26)


### ⚠ BREAKING CHANGES

* **artifactr:** some of what `artifactr.agent.compaction`, `artifactr.agent.full` and `artifactr.agent.summary` export has changed for whoever imports it directly; none of it is in the reference, and nothing in lattice's other packages uses it. `stays_from` is now `parts_of`, `Cover` has no `upto`, `Compactable` takes the thread's context, and `summary.instruction` takes the older messages in place of a number.

### Features

* **artifactr:** compact a chat in one of three ways, with people's own words kept in each ([#1743](https://github.com/alexnodeland/lattice/issues/1743)) ([414c7a1](https://github.com/alexnodeland/lattice/commit/414c7a11d7dae27f4492b5b01bf62a0bd4d8762e))

## [0.20.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.19.0...grantr-v0.20.0) (2026-12-25)


### Features

* **core:** a setting that is a preference, which the nearest layer decides ([#1736](https://github.com/alexnodeland/lattice/issues/1736)) ([a538100](https://github.com/alexnodeland/lattice/commit/a538100103f0b79df1e85776138d6c20f0e624e9))

## [0.19.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.18.0...grantr-v0.19.0) (2026-12-25)


### Features

* **artifactr:** refuse a message to a full chat before it is posted, and say what helps ([#1730](https://github.com/alexnodeland/lattice/issues/1730)) ([767afa2](https://github.com/alexnodeland/lattice/commit/767afa2668672e851148c27aecb102d919ed5dc4))

## [0.18.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.17.2...grantr-v0.18.0) (2026-12-25)


### Features

* **artifactr:** give a chat limits of its own, bounded by its workspace and its model ([#1702](https://github.com/alexnodeland/lattice/issues/1702)) ([ef5c6f5](https://github.com/alexnodeland/lattice/commit/ef5c6f5d7afa18c6acca6c29e65d56ae41a2723f))

## [0.17.2](https://github.com/alexnodeland/lattice/compare/grantr-v0.17.1...grantr-v0.17.2) (2026-12-25)


### Bug Fixes

* **deps:** require the lattice-core that artifactr and grantr import ([#1696](https://github.com/alexnodeland/lattice/issues/1696)) ([345e00f](https://github.com/alexnodeland/lattice/commit/345e00f7015d781aa081f8dd0cf5f9bf014f2a64))

## [0.17.1](https://github.com/alexnodeland/lattice/compare/grantr-v0.17.0...grantr-v0.17.1) (2026-12-25)


### Bug Fixes

* **grantr:** don't show an approval about a restricted item, or let it be approved, by someone it is restricted from ([#1687](https://github.com/alexnodeland/lattice/issues/1687)) ([d694ecb](https://github.com/alexnodeland/lattice/commit/d694ecb65c1db81d04287960a33e3e6735e5f2d7))

## [0.17.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.16.0...grantr-v0.17.0) (2026-12-25)


### Features

* **grantr:** a person's own settings, starting with how long chats compact ([#1679](https://github.com/alexnodeland/lattice/issues/1679)) ([0752009](https://github.com/alexnodeland/lattice/commit/075200952f2293639693e5feb7448741c02515a0))

## [0.16.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.15.0...grantr-v0.16.0) (2026-12-25)


### Features

* **artifactr:** compact a long chat on demand, by leaving old tool results out of each request ([#1671](https://github.com/alexnodeland/lattice/issues/1671)) ([426e655](https://github.com/alexnodeland/lattice/commit/426e655d6cd30bd7bd0e496648907fc82acd87fe))

## [0.15.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.14.0...grantr-v0.15.0) (2026-12-24)


### Features

* **core:** let a run act as a service principal's own key ([#1635](https://github.com/alexnodeland/lattice/issues/1635)) ([3032591](https://github.com/alexnodeland/lattice/commit/303259103ce4d547045a5be6643b5880c68e08ee))

## [0.14.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.13.0...grantr-v0.14.0) (2026-12-24)


### Features

* **grants:** let a person who is alone approve what their agent asks ([#1615](https://github.com/alexnodeland/lattice/issues/1615)) ([e6c5d3e](https://github.com/alexnodeland/lattice/commit/e6c5d3eb139e74b9d2e9c0071cf99fb5b1acba86))

## [0.13.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.12.0...grantr-v0.13.0) (2026-12-24)


### Features

* **core:** take an agent's own tools through the enforcer where they run ([#1592](https://github.com/alexnodeland/lattice/issues/1592)) ([b99290e](https://github.com/alexnodeland/lattice/commit/b99290eed4fbbc345f04763da6fad57a52e27a85))

## [0.12.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.11.1...grantr-v0.12.0) (2026-12-24)


### Features

* **reflexr:** list a workspace's event types and actions ([#1558](https://github.com/alexnodeland/lattice/issues/1558)) ([14297e9](https://github.com/alexnodeland/lattice/commit/14297e94fdbf0a05ed0ce8f280d0b37a463710aa))

## [0.11.1](https://github.com/alexnodeland/lattice/compare/grantr-v0.11.0...grantr-v0.11.1) (2026-12-24)


### Bug Fixes

* **deps:** require lattice-core-ai 0.12.2, the first on PyPI with what the packages import ([#1495](https://github.com/alexnodeland/lattice/issues/1495)) ([eeb3e47](https://github.com/alexnodeland/lattice/commit/eeb3e4796d79b480441fd06d1702ebd52e54d9b5))

## [0.11.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.10.0...grantr-v0.11.0) (2026-11-02)


### ⚠ BREAKING CHANGES

* **core:** `lattice_core.capabilities.Scope.workspace_id` is `str | None`, and `Integrations.is_enabled`, `Settings.value` and grantr's `Holds` take a workspace that may be None. An application's own implementation of one of them, or its own `Provider`, must accept None, which a tenant-wide command's call passes.

### Features

* **core:** tenant-wide commands, called with no workspace and checked on the tenant (ADR-0044) ([#1382](https://github.com/alexnodeland/lattice/issues/1382)) ([97c80a5](https://github.com/alexnodeland/lattice/commit/97c80a5ebe70cbe0bf86c2bb4b709f66d035fdf8))

## [0.10.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.9.0...grantr-v0.10.0) (2026-11-01)


### Features

* **core:** parity: every operation names its command, and one test holds the catalogs to grantr (RFC-0014 P13) ([#1366](https://github.com/alexnodeland/lattice/issues/1366)) ([0138269](https://github.com/alexnodeland/lattice/commit/013826911c9cb515ef3c45ad49c0afb396f876de))

## [0.9.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.8.0...grantr-v0.9.0) (2026-11-01)


### Features

* **grantr:** connections: grantr objects, one tenant each, read on every call, revoked at once (RFC-0014 P7) ([#1355](https://github.com/alexnodeland/lattice/issues/1355)) ([4bb7559](https://github.com/alexnodeland/lattice/commit/4bb755918dc242ddc8b560b0229b26a2a6033bb7))

## [0.8.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.7.0...grantr-v0.8.0) (2026-11-01)


### Features

* **grantr:** grantr's commands, every action on access, and their provider (RFC-0014 phase 1) ([#1332](https://github.com/alexnodeland/lattice/issues/1332)) ([f883c5d](https://github.com/alexnodeland/lattice/commit/f883c5d14cedc5ac02747d841052df7f33714f21))

## [0.7.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.6.0...grantr-v0.7.0) (2026-11-01)


### Features

* **grantr:** store each tenant's bindings beside the operator's, under grantr:manage_bindings (RFC-0011 O13) ([#1315](https://github.com/alexnodeland/lattice/issues/1315)) ([c3cf2d7](https://github.com/alexnodeland/lattice/commit/c3cf2d74eded4b38dc231102901c3f592c812022))

## [0.6.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.5.0...grantr-v0.6.0) (2026-11-01)


### Features

* **grantr:** list, read and answer approvals over the admin API (RFC-0011 phase 3) ([#1304](https://github.com/alexnodeland/lattice/issues/1304)) ([464682f](https://github.com/alexnodeland/lattice/commit/464682fa7cf8cd786b7cfb3e6828f793880e5c76))

## [0.5.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.4.0...grantr-v0.5.0) (2026-11-01)


### Features

* **grantr:** answer the enforcer's Authorize and Audit, each call as the person it is for (RFC-0011 phase 3) ([#1291](https://github.com/alexnodeland/lattice/issues/1291)) ([72a2308](https://github.com/alexnodeland/lattice/commit/72a230810666f52db2c5b78c0fedd7d62fa405c8))

## [0.4.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.3.0...grantr-v0.4.0) (2026-11-01)


### Features

* **core,grantr,portalr:** ask approval by the tiers a union-resolved setting names, and confirm admin_high by its caller (RFC-0011 phase 3) ([#1286](https://github.com/alexnodeland/lattice/issues/1286)) ([6d54b2c](https://github.com/alexnodeland/lattice/commit/6d54b2cb851fcb7e4253d8e371369cbc95462186))

## [0.3.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.2.1...grantr-v0.3.0) (2026-11-01)


### Features

* **grantr:** store approvals per tenant, the first answer winning (RFC-0011 phase 3) ([#1284](https://github.com/alexnodeland/lattice/issues/1284)) ([93bd099](https://github.com/alexnodeland/lattice/commit/93bd099685138c9e07dc3e0fdc99157afe8b697d))

## [0.2.1](https://github.com/alexnodeland/lattice/compare/grantr-v0.2.0...grantr-v0.2.1) (2026-10-30)


### Bug Fixes

* **stack:** name each pg-up's compose project with a random token ([#1163](https://github.com/alexnodeland/lattice/issues/1163)) ([585b868](https://github.com/alexnodeland/lattice/commit/585b8689a4cdc68475c994b32b9e3bc57a91c64e))

## [0.2.0](https://github.com/alexnodeland/lattice/compare/grantr-v0.1.0...grantr-v0.2.0) (2026-10-29)


### Features

* **artifactr,grantr:** a message chooses the model of the turn it starts ([#823](https://github.com/alexnodeland/lattice/issues/823)) ([97ab516](https://github.com/alexnodeland/lattice/commit/97ab516bf785c48606073a41790a01870da0f496))
* **artifactr:** diagrams' data: an element-scoped patch, its checks and what the agent reads, with diagrams off by default ([#563](https://github.com/alexnodeland/lattice/issues/563)) ([9f8f2d5](https://github.com/alexnodeland/lattice/commit/9f8f2d571a766e78c8a3e86693732608dbb9a6d8))
* **files,portalr:** a person's upload over HTTP, told by its bytes, read before it is committed, and held to quotas ([#454](https://github.com/alexnodeland/lattice/issues/454)) ([8a59dd9](https://github.com/alexnodeland/lattice/commit/8a59dd9fe4fe9e8d48065e37d1ebe1766092953c))
* **files:** every crafting app declared once, on two dialects' adapters, pinned on its own ([#394](https://github.com/alexnodeland/lattice/issues/394)) ([3d1c635](https://github.com/alexnodeland/lattice/commit/3d1c635b07c7cb2eb4dad039c206a08196bc6760))
* **grantr,portalr,stackr:** owe a removal's deletion from grantr's audit log ([#725](https://github.com/alexnodeland/lattice/issues/725)) ([895f879](https://github.com/alexnodeland/lattice/commit/895f879997244bec4bec5196ec710d1e702a5153))
* **grantr,portalr:** a person removed from a tenant has their analytics events there deleted ([#695](https://github.com/alexnodeland/lattice/issues/695)) ([d0eedbf](https://github.com/alexnodeland/lattice/commit/d0eedbf9915c1cdace51ecfd15547fbf69c0c3b3))
* **integrations:** one switch per workspace for every integration: lattice-core's port, grantr's store and artifactr's gate ([#369](https://github.com/alexnodeland/lattice/issues/369)) ([bec7dfd](https://github.com/alexnodeland/lattice/commit/bec7dfd99b4d35a74bea8cd757e941b0d9df315b))
* **lattice-core,artifactr:** a connected app's tools narrowed per workspace, and the operator's offer of reads and edits ([#645](https://github.com/alexnodeland/lattice/issues/645)) ([b50d261](https://github.com/alexnodeland/lattice/commit/b50d2617f7a5259d0bedf374b2f942971447d287))
* **lattice-core,grantr,artifactr:** settings each tier may only narrow, stored and audited in grantr, and a connected app's hourly limit read from them ([#609](https://github.com/alexnodeland/lattice/issues/609)) ([8b23639](https://github.com/alexnodeland/lattice/commit/8b236399fdcf3bd7cfb87dd89f3cdaec89e1022c))
* **portalr,grantr,lattice-core:** admin's Settings page, where a level's limits are lowered at the version read, and a changed registry's clamping flagged ([#625](https://github.com/alexnodeland/lattice/issues/625)) ([759505c](https://github.com/alexnodeland/lattice/commit/759505ca8ff08ade1929a2b165c7d00d054311b9))
* **portalr,lattice-core,grantr:** a connected app's tools chosen in admin by checkbox, each with its risk, and Settings opened to a workspace's admins ([#661](https://github.com/alexnodeland/lattice/issues/661)) ([1cf8395](https://github.com/alexnodeland/lattice/commit/1cf83959913d9ba7b5681e861a98be76be157fc9))
* which kinds an agent's edits apply to directly in Auto, per workspace ([#1109](https://github.com/alexnodeland/lattice/issues/1109)) ([640b338](https://github.com/alexnodeland/lattice/commit/640b3385022e1edd0ed487cf787e40fe7591e08f)), closes [#874](https://github.com/alexnodeland/lattice/issues/874)

## 0.1.0 (2026-10-17)


### ⚠ BREAKING CHANGES

* **grantr:** a service principal's id can't pass for the libraries' own actors ([#112](https://github.com/alexnodeland/lattice/issues/112))
* **stackr:** access with grantr in the template: tenants from memberships, keys, and every command and read checked ([#69](https://github.com/alexnodeland/lattice/issues/69))

### Features

* **grantr:** a stored rule acts as itself, in its own workspace ([#121](https://github.com/alexnodeland/lattice/issues/121)) ([23330f4](https://github.com/alexnodeland/lattice/commit/23330f482830884063cb082f03e63a18c4eaf01b))
* **grantr:** a tenant's creation is also an entry in the deployment's audit log ([#216](https://github.com/alexnodeland/lattice/issues/216)) ([188bd33](https://github.com/alexnodeland/lattice/commit/188bd334dcf71bfd5739b5d84ba1b284f9f77437))
* **grantr:** grantr's core: the model, roles, groups, keys, checks, hooks and the audit log ([#54](https://github.com/alexnodeland/lattice/issues/54)) ([b17bed9](https://github.com/alexnodeland/lattice/commit/b17bed90da19750e13b590507a6c5cd43eb88633))
* **grantr:** members list the workspaces they may open ([#85](https://github.com/alexnodeland/lattice/issues/85)) ([fd62b36](https://github.com/alexnodeland/lattice/commit/fd62b36f0f00d90bf6cd3a5f317d4dd0d5738e4b))
* **grantr:** portalr's admin reads, for a tenant's owners and admins and for operators ([#89](https://github.com/alexnodeland/lattice/issues/89)) ([c4cfc72](https://github.com/alexnodeland/lattice/commit/c4cfc720d75e73a54583ddfb1d827f8f11d1b446))
* **grantr:** provision_tenant gives a tenant the admins it lacks ([#76](https://github.com/alexnodeland/lattice/issues/76)) ([4cc7b31](https://github.com/alexnodeland/lattice/commit/4cc7b31dfd2230a5dabdf9880bf944129b4c5b54))
* **grantr:** read the audit log from its end, with before_seq and last ([#176](https://github.com/alexnodeland/lattice/issues/176)) ([3350daa](https://github.com/alexnodeland/lattice/commit/3350daa165194dee07e9007880c550829ead9330))
* **grantr:** restrict a thread or artifact, and hide it from who holds nothing on it ([#94](https://github.com/alexnodeland/lattice/issues/94)) ([68f7b1a](https://github.com/alexnodeland/lattice/commit/68f7b1ac798ecc67d361fc78560e368d63c24194))
* **grantr:** SQL storage, the admin API, and telemetry ([#60](https://github.com/alexnodeland/lattice/issues/60)) ([d75c4f7](https://github.com/alexnodeland/lattice/commit/d75c4f796ecb0ea2c87a3084a8e6ed1e1d342f11))
* **grantr:** the application installs the rules people accept ([#108](https://github.com/alexnodeland/lattice/issues/108)) ([3353706](https://github.com/alexnodeland/lattice/commit/335370646df4db8b1e668a0213afec7154359d24))
* **grantr:** the application lists tenants and workspaces, and writes for code rules ([#99](https://github.com/alexnodeland/lattice/issues/99)) ([22ee3e0](https://github.com/alexnodeland/lattice/commit/22ee3e04b12a6ee65fba26eb5c68a6d26ef6e7ad))
* **grantr:** the audit log, read by type and by actor ([#152](https://github.com/alexnodeland/lattice/issues/152)) ([20e4451](https://github.com/alexnodeland/lattice/commit/20e44513e8fa47b8d8cc6b2ad4590a8aba07329e))
* **grantr:** the catalog, read: the roles a tenant's admins grant, and what a custom role may hold ([#165](https://github.com/alexnodeland/lattice/issues/165)) ([ba086a6](https://github.com/alexnodeland/lattice/commit/ba086a6cdd7d4ea6313646933d2e9036bd9116a9))
* **grantr:** the runtime's roles, the deployment's own tools, and the role matrix ([#65](https://github.com/alexnodeland/lattice/issues/65)) ([6c71b8f](https://github.com/alexnodeland/lattice/commit/6c71b8f5ac865c16e46ddc3f6f54c12018253808))
* **lattice-core:** the SQL helpers the libraries' storages share, behind a sql extra ([#186](https://github.com/alexnodeland/lattice/issues/186)) ([9b6a571](https://github.com/alexnodeland/lattice/commit/9b6a57144d9efdfd933d66b80a86a87ce7e10a8c))
* **portalr:** portalr's and grantr's marks, and ui's tokens and first primitives ([#64](https://github.com/alexnodeland/lattice/issues/64)) ([cbbeb93](https://github.com/alexnodeland/lattice/commit/cbbeb93f5d39e85e7380c8ed8895f256ca8493bd))
* **reflexr:** row-level security in the SQL adapter, with the scheduler's reads on the owner's engine ([#102](https://github.com/alexnodeland/lattice/issues/102)) ([4cb71dd](https://github.com/alexnodeland/lattice/commit/4cb71dd6565955fce589be41f0e0df030a1bc63f))
* **relayr:** row-level security in the SQL ledger, with the followers' start on the owner's engine ([#106](https://github.com/alexnodeland/lattice/issues/106)) ([437ae71](https://github.com/alexnodeland/lattice/commit/437ae71cd2432e0268a189d04cf466501967e3a1))
* **relayr:** the inbound adapter, with followers, the ledger and the bridged types ([#70](https://github.com/alexnodeland/lattice/issues/70)) ([ce51f03](https://github.com/alexnodeland/lattice/commit/ce51f03ca740b903b50c6996ae86b3ab20893c18))
* row-level security in grantr's and artifactr's SQL adapters ([#100](https://github.com/alexnodeland/lattice/issues/100)) ([bc0ab8e](https://github.com/alexnodeland/lattice/commit/bc0ab8eb7abeba0fd5923eb4afa1d93ddb3cd11a))
* **stackr:** access with grantr in the template: tenants from memberships, keys, and every command and read checked ([#69](https://github.com/alexnodeland/lattice/issues/69)) ([6167895](https://github.com/alexnodeland/lattice/commit/61678950c2338d59d1afa65b3b15911ada84579f))


### Bug Fixes

* **grantr:** a service principal's id can't pass for the libraries' own actors ([#112](https://github.com/alexnodeland/lattice/issues/112)) ([77b7ab3](https://github.com/alexnodeland/lattice/commit/77b7ab3ef0e3ddbfe1da8f4fbff22aa03a6ba0b5))
* **reflexr:** an epoch fences each attempt, so a cancelled and retried one cannot record ([#247](https://github.com/alexnodeland/lattice/issues/247)) ([bc2adfe](https://github.com/alexnodeland/lattice/commit/bc2adfe496dbba06fb483c71fee57f1457e40354))
* the thread claim and owner bugs that TLC and the stateful tests found ([#271](https://github.com/alexnodeland/lattice/issues/271)) ([907cad9](https://github.com/alexnodeland/lattice/commit/907cad95a5ae8e5e2c9c168085168c3137266227))
* what ty's trial found: missing [@override](https://github.com/override), context managers' types, and a callable without a name ([#62](https://github.com/alexnodeland/lattice/issues/62)) ([6bca781](https://github.com/alexnodeland/lattice/commit/6bca78150eed3fc1d9e7822206421c4f6df28313))

## Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
