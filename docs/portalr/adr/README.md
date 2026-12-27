# Architecture decision records

Each record captures one decision: the context that forced it, the options considered, and the consequences we accepted. Records are immutable once accepted; a changed decision gets a new record that amends or supersedes the old one. Proposals that precede decisions live in [`../rfcs/`](../rfcs/README.md).

ADR-0001 to ADR-0006 record the decisions P1 to P6 of [lattice RFC-0002](../../rfcs/0002-portalr-the-portal.md), the design portalr implements. ADR-0007 and ADR-0008 are phase 1's, ADR-0009 phase 2's, ADR-0010 phase 3's, and ADR-0011 phase 4's.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-a-router-the-application-mounts.md) | A router the application mounts | Accepted |
| [0002](0002-react-and-tanstack-as-two-static-single-page-apps.md) | React and TanStack, as two static single-page apps | Accepted |
| [0003](0003-a-chat-of-its-own.md) | A chat of its own | Accepted |
| [0004](0004-native-views-of-a-tenants-observability.md) | Native views of a tenant's observability | Accepted |
| [0005](0005-operators-see-across-tenants.md) | Operators see across tenants | Accepted |
| [0006](0006-shared-stores-every-read-filtered.md) | Shared stores, every read filtered | Accepted |
| [0007](0007-typescript-7-and-6-only-where-a-tool-needs-its-api.md) | TypeScript 7, and TypeScript 6 only where a tool needs its API | Accepted |
| [0008](0008-the-bun-workspace-runs-in-bun.md) | The Bun workspace runs in Bun | Accepted |
| [0009](0009-ui-tested-in-chromium-in-both-schemes-under-bun.md) | `ui` tested in Chromium, in both schemes, under Bun | Accepted |
| [0010](0010-the-client-generated-types-and-resumable-stores.md) | The client: generated types, and resumable stores | Accepted, amended by artifactr 0063, reflexr 0061 and reflexr 0064 |
| [0011](0011-the-router-and-its-readers.md) | The router and its readers | Accepted, amended by 0012 and 0041 |
| [0012](0012-acceptance-against-a-two-tenant-stack.md) | Acceptance against a two-tenant stack | Accepted |
| [0013](0013-the-apps-scenarios-against-the-test-application.md) | The app's scenarios, against the test application with Supabase Auth | Accepted |
| [0014](0014-the-apps-shell.md) | The app's shell: English strings, a committed route tree, and Supabase Auth's client | Accepted |
| [0015](0015-the-chat-components-and-streamdown.md) | The chat's components, and Markdown through Streamdown | Accepted, amended by 0043 |
| [0016](0016-the-threads-area.md) | The Threads area: a workspace's stream, and a scripted agent to chat with | Accepted |
| [0017](0017-the-artifacts-and-proposals-areas.md) | The Artifacts and Proposals areas: renderers by kind, and diffs by revision | Accepted, amended by 0110 and 0113 |
| [0018](0018-the-runs-area-and-feedback.md) | The Runs area, feedback on runs, and what a person may do | Accepted |
| [0019](0019-the-kits-look.md) | The kit's look: a side rail, labelled icons, raised surfaces and quiet statuses | Accepted, amended by 0036, 0037, 0039, 0080 and 0103 |
| [0020](0020-the-rules-area.md) | The Rules area: stored rules as reflexr's JSON, sent over its REST | Accepted |
| [0021](0021-the-areas-on-the-frame-and-what-admin-needs.md) | The areas on the frame, a danger colour, budget badges, and what admin's frame decides | Accepted, amended by 0036, 0039 and 0114 |
| [0022](0022-restricting-and-sharing-a-thread.md) | Restricting and sharing a thread, from its menu | Accepted, amended by 0038 and 0108 |
| [0023](0023-admins-shell-and-home.md) | admin's shell and Home: its own tenant, every tenant for operators, and a card per read | Accepted |
| [0024](0024-access-members-groups-and-keys.md) | Access: members, groups and keys, each where grantr allows its read | Accepted, amended by 0038 and 0114 |
| [0025](0025-access-roles-and-grants.md) | Access: roles and grants, on grantr's catalog | Accepted |
| [0026](0026-audit.md) | Audit: grantr's log, newest on top, filtered by type and maker | Accepted |
| [0027](0027-feedback-and-evaluations.md) | Feedback and evaluations, summed by day, and the first charts | Accepted, amended by 0036 |
| [0028](0028-usage-and-spend.md) | Usage and spend, per day and per workspace, against the budget's share | Accepted, amended by 0114 |
| [0029](0029-ui-polish-from-the-screenshots.md) | UI polish from the screenshots: one width rule, titles, a violet focus ring | Accepted |
| [0030](0030-traces-and-the-trace-view.md) | Traces, and a trace view written for `ui` | Accepted |
| [0031](0031-logs-and-health.md) | Logs without their lines, and a Health section | Accepted |
| [0032](0032-runs-in-admin.md) | Runs in admin, with Retry, Skip and Cancel | Accepted |
| [0033](0033-third-party-notices-for-the-bundled-javascript.md) | Third-party notices for the JavaScript the UIs bundle | Accepted |
| [0034](0034-tenants-and-the-deployments-audit.md) | Tenants in admin, created by email, and the deployment's audit log | Accepted, amended by 0038 |
| [0035](0035-tools-and-the-record-of-opening-them.md) | Tools, links into Langfuse and Grafana, and the record of making them | Accepted |
| [0036](0036-the-chart-theme-and-colour-blind-mode.md) | The chart theme: violet-led series, patterns only where marks touch, and a hook for colour-blind mode | Accepted, amended by 0047 and 0114 |
| [0037](0037-form-controls-and-row-actions.md) | Form controls and row actions: a Base UI select, form fields, segmented windows, button variants and sizes | Accepted, amended by 0079 |
| [0038](0038-people-by-email.md) | People by email, not by id | Accepted |
| [0039](0039-elevation-status-colour-states-and-density.md) | Elevation, status colours, alerts and placeholders, and admin's compact density | Accepted, amended by 0080, 0081, 0099 and 0103 |
| [0040](0040-scenarios-against-a-generated-application-and-size-budgets.md) | Scenarios against a generated application, and size budgets | Accepted, amended by 0044, 0051, 0107, 0108 and 0111 |
| [0041](0041-first-party-webassembly-in-the-apps-policy.md) | First-party WebAssembly in the UIs' policy | Accepted, amended 2026-10-17 and 2026-10-22 |
| [0042](0042-mermaid-cant-draw-under-the-policy.md) | Mermaid can't draw in the page under the policy, so it is parked | Accepted |
| [0043](0043-markdowns-basics.md) | Markdown's basics: code blocks, callouts, footnotes per message, copying, an add-ons seam, and tests under the policy | Accepted, amended by 0044, 0045, 0047 and 0041 (2026-10-17) |
| [0044](0044-highlighting-and-math-on-demand.md) | Highlighting and math, loaded on demand, each with a size budget of its own | Accepted, amended by 0047 |
| [0045](0045-integrations-in-admin-and-the-apps-read-of-them.md) | Integrations in admin, and the app's read of them: each its default where unread, and read again on `not_enabled` | Accepted, amended by 0047 |
| [0046](0046-tracker-links-on-runs.md) | Tracker links on runs: what a run's chain filed, and the items that set it off | Accepted |
| [0047](0047-dashboards-on-demand-tables-and-the-panel-registry.md) | Dashboards on demand, tables by TanStack Table, the panel registry, and one seam for integrations | Accepted |
| [0048](0048-native-files-in-the-app.md) | Native files in the app: the manifest, who has the file, its pages, a download, and its words compared | Accepted, amended by 0111 |
| [0049](0049-checking-a-native-file-out-and-in.md) | Checking a native file out and in: the editor on its own origin, an upload with its progress, and a retry that is safe | Accepted, amended by 0111 |
| [0050](0050-a-native-files-proposals-and-the-pilots-scenarios.md) | A native file's proposals: outdated, never rebased, and compared page by page; and the check-out pilot's scenarios | Accepted; amended by [0089](0089-a-native-files-proposal-says-what-it-does-in-its-thread.md) |
| [0051](0051-mini-apps-the-sandboxed-frame-and-its-bridge.md) | Mini apps: the sandboxed frame and its bridge | Accepted, amended by 0084 |
| [0052](0052-artifacts-inline-in-their-thread.md) | Artifacts inline in their thread, a mini app first | Accepted, amended by 0109 |
| [0053](0053-the-chats-questions-tool-calls-sides-failures-and-streaming.md) | The chat's questions, tool calls, sides, failures and streaming | Accepted, amended by 0079, 0080, 0081 and 0083 |
| [0054](0054-readable-revisions.md) | Readable revisions: per kind, in parts, one preview running | Accepted, amended by 0111 |
| [0055](0055-every-kind-inline-and-a-native-file-read-and-edited-in-its-thread.md) | Every kind inline in its thread, and a native file read and edited there | Accepted, amended by 0084 and 0111 |
| [0056](0056-brand-kits-token-layers-loading-and-validation.md) | Brand kits: three token layers, a kit loaded per deployment, and validation in Python | Accepted, amended by 0103 |
| [0057](0057-brand-kits-motion-and-tokens-as-the-only-override.md) | Brand kits: a motion system with guard rails, and tokens as the only override | Accepted |
| [0058](0058-a-new-version-offered-to-a-stale-tab.md) | A new version offered to a stale tab | Accepted |
| [0059](0059-link-variants-breadcrumbs-and-the-skip-link.md) | Link variants, breadcrumbs, and the skip link | Accepted, amended by 0080 |
| [0060](0060-list-rows.md) | List rows: a name, a quieter line beneath it, and an end | Accepted |
| [0061](0061-icon-buttons-and-the-inline-artifacts-header.md) | Icon buttons, and the inline artifact's header | Accepted, amended by 0109 |
| [0062](0062-badges-and-headings.md) | Badges and headings | Accepted, amended by 0080 |
| [0063](0063-disclosures.md) | Disclosures | Accepted |
| [0064](0064-the-frames-edges.md) | The frame's edges | Accepted |
| [0065](0065-empty-error-and-not-found-states.md) | Empty, error and not-found states | Accepted, amended by 0068 and 0113 |
| [0066](0066-the-style-census-enforced.md) | The style census, enforced | Accepted |
| [0067](0067-settings-in-admin.md) | Settings in admin | Accepted, amended by 0069 and 0115 |
| [0068](0068-where-the-focus-goes-and-one-not-found.md) | Where the focus goes, and one not-found | Accepted, amended by 0079 |
| [0069](0069-a-connected-apps-tools-chosen-in-admin-and-a-way-in-for-workspace-admins.md) | A connected app's tools chosen in admin, and a way in for a workspace's admins | Accepted, amended by 0115 |
| [0070](0070-a-servers-words-never-reach-a-reader.md) | A server's words never reach a reader | Accepted |
| [0071](0071-adoption-the-tenants-read-and-page.md) | Adoption, the tenant's read and page | Accepted |
| [0072](0072-a-diagrams-card-and-its-canvas-to-look-at.md) | A diagram's card, and its canvas to look at | Accepted |
| [0073](0073-a-requests-analytics-session-on-its-trace.md) | A request's analytics session, on its trace | Accepted |
| [0074](0074-editing-a-diagram-on-its-canvas-and-the-images-put-on-it.md) | Editing a diagram on its canvas, and the images put on it | Accepted |
| [0075](0075-a-person-removed-from-a-tenant-has-their-events-there-deleted.md) | A person removed from a tenant has their events there deleted | Accepted |
| [0076](0076-the-relay-sends-umami-a-copy-and-deletes-there-too.md) | The relay sends Umami a copy, and deletes there too | Accepted |
| [0077](0077-session-replay-its-own-yes-masked-in-the-browser-and-checked-at-the-relay.md) | Session replay, its own yes, masked in the browser and checked at the relay | Accepted |
| [0078](0078-the-others-on-a-diagrams-canvas-and-their-revisions-as-they-arrive.md) | The others on a diagram's canvas, and their revisions as they arrive | Accepted |
| [0079](0079-interaction-states-feedback-pending-and-a-refusals-mark.md) | Interaction states: feedback, pending, and a refusal's mark | Accepted |
| [0080](0080-ink-on-paper-the-products-visual-language.md) | Ink on paper, the product's visual language | Accepted, amended by 0081, 0082, 0102, 0103 and 0106 |
| [0081](0081-plain-a-bright-page-one-colour-and-a-mark-for-what-waits.md) | Plain: a bright page, one colour, and a mark for what waits | Accepted, amended by 0103 and 0114 |
| [0082](0082-sheets-the-thumb-bar-and-a-phone-s-tables.md) | Sheets, the thumb bar, and a phone's tables | Accepted, amended by 0100 |
| [0083](0083-a-turn-shows-its-progress-phase-thinking-and-an-estimated-count.md) | A turn shows its progress: phase, thinking, and an estimated count | Accepted |
| [0084](0084-several-portal-origins-an-allow-list-aliases-and-a-union-policy.md) | Several portal origins: an allow-list, aliases, and a union policy | Accepted |
| [0085](0085-polish-one-shape-per-part-and-what-is-folded.md) | Polish: one shape per part, and what is folded | Accepted, amended by 0087, 0092, 0106, 0108, 0110, 0111, 0113 and 0114 |
| [0086](0086-the-composer-chooses-the-model-of-the-next-turn.md) | The composer chooses the model of the next turn | Accepted, amended by 0087 and 0106 and on 2026-12-26 |
| [0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md) | A command-first layout: a top bar, a palette, a table and a split view | Accepted, amended by 0092, 0105, 0106 and 0109 |
| [0088](0088-connected-apps-opened-from-the-admin-and-the-palette.md) | Connected apps, opened from the admin and the palette | Accepted |
| [0089](0089-a-native-files-proposal-says-what-it-does-in-its-thread.md) | A native file's proposal says what it does, in its thread too | Accepted; amended by [0091](0091-a-native-files-proposal-opens-on-its-first-changed-page.md) |
| [0090](0090-a-native-files-editor-takes-a-phones-whole-window.md) | A native file's editor takes a phone's whole window | Accepted |
| [0091](0091-a-native-files-proposal-opens-on-its-first-changed-page.md) | A native file's proposal opens on its first changed page | Accepted |
| [0092](0092-a-thread-uses-its-height-one-tray-for-what-waits-one-strip-for-a-turn.md) | A thread uses its height: one tray for what waits, one strip for a turn | Accepted |
| [0093](0093-approvals-on-their-own-page-and-a-confirmation-on-admins-confirm-page-alone.md) | Approvals on their own page, and a confirmation on admin's confirm page alone | Accepted, amended by 0112 |
| [0094](0094-portalrs-commands-its-admins-reads-and-the-tenant-and-member-it-makes.md) | portalr's commands: its admin's reads, and the tenant and member it makes | Accepted, amended 2026-12-23 |
| [0095](0095-a-threads-approval-card-links-its-approvals-page-which-says-who-may-answer-it.md) | A thread's approval card links its approval's page, which says who may answer it | Accepted, amended by 0100 |
| [0096](0096-every-request-portalrs-client-sends-names-its-command.md) | Every request portalr's client sends names its command | Accepted |
| [0097](0097-portalrs-provider-a-tenants-commands-checked-as-its-routes-check-them.md) | portalr's provider: a tenant's commands, checked as its routes check them | Accepted |
| [0098](0098-a-chats-menu-says-how-full-the-chat-is-in-words-with-a-bar-for-a-picture.md) | A chat's menu says how full the chat is, in words, with a bar for a picture | Accepted, amended by 0099, 0107 and 0108 |
| [0099](0099-good-is-a-blue-and-bad-an-orange-in-the-brand-kit.md) | Good is a blue and bad an orange, in the brand kit | Accepted |
| [0100](0100-the-approval-card-says-what-the-agent-had-read-before-it-asked.md) | The approval card says what the agent had read before it asked | Accepted |
| [0101](0101-a-full-chat-says-so-above-the-words-it-didnt-take-with-the-ways-out-that-work.md) | A full chat says so above the words it didn't take, with the ways out that work | Accepted |
| [0102](0102-the-icons-are-phosphors-one-module-each.md) | The icons are Phosphor's, one module each | Accepted |
| [0103](0103-the-portal-is-glass-over-a-coloured-light-with-round-shapes.md) | The portal is glass over a coloured light, with round shapes | Accepted |
| [0104](0104-on-screen-its-chats-files-and-automations-and-the-code-keeps-its-names.md) | On screen it's chats, files and automations, and the code keeps its names | Accepted |
| [0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md) | The app's frame is a side panel, and a phone's places are along its foot | Accepted, amended by 0108, 0112 and 0113 |
| [0106](0106-the-message-box-is-one-line-and-one-control-holds-what-a-message-is-sent-with.md) | The message box is one line, and one control holds what a message is sent with | Accepted, amended by 0107 |
| [0107](0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md) | A chat says when it will be compacted, and its limits are changed where its size is | Accepted, amended by 0108 and on 2026-12-26 |
| [0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md) | A chat's title floats over it and opens what can be done with it | Accepted, amended by 0109 and on 2026-12-26 |
| [0109](0109-a-file-is-read-in-a-pane-beside-its-chat-and-is-one-box-wherever-it-is.md) | A file is read in a pane beside its chat, and is one box wherever it is | Accepted |
| [0110](0110-the-files-page-shows-what-each-file-holds.md) | The Files page shows what each file holds | Accepted |
| [0111](0111-a-files-own-page-opens-on-the-file.md) | A file's own page opens on the file | Accepted |
| [0112](0112-what-waits-in-the-inbox-is-answered-in-the-inbox.md) | What waits in the Inbox is answered in the Inbox | Accepted |
| [0113](0113-automations-say-what-they-are-for-and-a-page-that-cant-be-read-keeps-its-frame.md) | Automations say what they are for, and a page that can't be read keeps its frame | Accepted |
| [0114](0114-an-admin-page-opens-on-what-it-is-about.md) | An admin page opens on what it is about | Accepted, amended by 0115 |
| [0115](0115-a-setting-is-a-line-that-says-what-applies-and-opens-to-change-it.md) | A setting is a line that says what applies, and opens to change it | Accepted |
| [0116](0116-the-message-box-runs-a-line-that-is-a-command.md) | The message box runs a line that is a command, and sends every other | Accepted |
| [0117](0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md) | A chat says where it was compacted, and opens what its agent reads there | Accepted, amended by 0118 |
| [0118](0118-a-person-changes-what-the-agent-reads-where-they-read-it-and-an-undo-says-what-goes-with-it.md) | A person changes what the agent reads where they read it, and an undo says what goes with it | Accepted |
| [0119](0119-the-portal-is-installable-from-a-manifest-and-icons-that-come-from-its-brand-kit.md) | The portal is installable from a manifest and icons that come from its brand kit | Accepted, amended 2026-12-26 |
| [0120](0120-people-search-what-was-said-in-a-chat-in-a-dialog-their-chats-menu-opens.md) | People search what was said in a chat, in a dialog their chat's menu opens | Accepted |

To add a record, copy lattice's [ADR template](../../adr/template.md) to the next number and add a row above.
