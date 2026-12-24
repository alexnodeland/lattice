# Architecture

`artifactr.files`, artifactr's `files` extra, gives artifactr artifact types for files in native formats. It depends inward only: it imports the names in `__all__` of `artifactr.core` and `artifactr.workspace`, and `lattice_core.sql` in its SQL layer, and the rest of artifactr imports nothing of it. `tests/files/test_layering.py` holds its layers, and `tests/test_layering.py` the rest of artifactr.

## The layers

| Layer | What it is | It may import |
|---|---|---|
| `manifest` | `Blob`, `Provenance`, `NativeFile`, a type for each app's files (`WordDocument`, `Workbook`, `Presentation`, `PdfDocument`, `Drawing`, `LayeredImage`, `VectorImage`, `PageLayout`, `Design`, `CadModel`, `Scene`, `VideoProject`, `MotionGraphics`, `AudioSession`), and `revise`, the patch that tests its base | artifactr, pydantic |
| `blobs` | The `Blobs` port, its size limit and digest, and `InMemoryBlobs` | `manifest`, artifactr |
| `checkouts` | `Checkout`, the record behind a person's lease, the `Checkouts` port, and `InMemoryCheckouts` | `manifest`, artifactr, pydantic |
| `app` | The `App` port and `FakeApp` | `manifest`, pydantic |
| `craft` | The crafting apps: `CRAFTS`, a `Craft` each; `Spawn`, which starts an app's CLI for a call; and the two dialects' adapters, `ToolsDialect` and `CommandsDialect`; `Package`, what an adapter reads of a zip package itself; `project`, a project its app keeps as JSON, read within bounds, and `whole`, which refuses one that draws on files outside it | `manifest`, `app`, pydantic, `mcp`, `anyio` |
| `wordcraft` | WordCraft's adapter, `Subprocess`, and the `.docx` fingerprint and outline | `manifest`, `app`, `craft`, pydantic |
| `gridcraft` | GridCraft's adapter, `Subprocess`, and the `.xlsx` fingerprint, outline and text | `manifest`, `app`, `craft`, pydantic |
| `deckcraft` | DeckCraft's adapter, `Subprocess`, and the `.pptx` fingerprint, outline and text | `manifest`, `app`, `craft`, pydantic |
| `pdfcraft` | PdfCraft's adapter, `Subprocess`, and the `.pdf` fingerprint and outline | `manifest`, `app`, `craft`, pydantic |
| `cadcraft` | CADCraft's adapter, `Subprocess`, and a drawing's format, DXF or DWG, read from its first bytes | `manifest`, `app`, `craft`, pydantic |
| `photocraft` | PhotoCraft's adapter, `Subprocess`, and a document's format, a `.psd` and not a `.psb`, read from its header | `manifest`, `app`, `craft`, pydantic |
| `vectorcraft` | VectorCraft's adapter, `Subprocess`, and whether bytes are an SVG, read from their root element | `manifest`, `app`, `craft`, pydantic |
| `designcraft` | DesignCraft's adapter, `Subprocess`, and a layout's format, IDML, read from its package's `mimetype` | `manifest`, `app`, `craft`, pydantic |
| `figcraft` | FigCraft's adapter, `Subprocess`, and whether bytes are a `.figcraft`, read from its document | `manifest`, `app`, `craft`, pydantic |
| `freecad` | FreeCAD's adapter, `Subprocess`; the scan that refuses a document holding Python before FreeCAD starts, and its fingerprint; and `console/script.py`, which `freecadcmd` runs, in FreeCAD's own interpreter | `manifest`, `app`, `craft`, pydantic; its script FreeCAD's modules and Pillow |
| `blender` | Blender's adapter, `Subprocess`; the scan that reads a `.blend` block by block, holds it to Blender 5.2's catalogue and refuses one that may run Python before Blender starts, and its fingerprint; and `console/script.py`, which Blender runs, in its own interpreter | `manifest`, `app`, `craft`, pydantic, `zstandard`; its script Blender's modules |
| `filmcraft` | FilmCraft's adapter, `Subprocess`, whether bytes are a `.fcproj`, and what one draws from outside it, read from its JSON | `manifest`, `app`, `craft`, pydantic |
| `effectcraft` | EffectCraft's adapter, `Subprocess`, whether bytes are an `.ecproj`, and its footage, read from its JSON | `manifest`, `app`, `craft`, pydantic |
| `soundcraft` | SoundCraft's adapter, `Subprocess`, whether bytes are a `.scraft`, and its audio, video and other makers' plugins, read from its JSON | `manifest`, `app`, `craft`, pydantic |
| `worker` | `worker_app`, the worker that runs an app on hostile files under `Limits`, and `Worker`, the `App` that calls it | `app`, `wordcraft` (its entry point), pydantic, `anyio`, Starlette, uvicorn, httpx |
| `native` | `NativeFiles`: uploads, told by their first bytes (`FORMATS`), check-out and check-in, agents' edits, reads, renders and collection, behind the app's switch, with each tenant's readings counted | `manifest`, `blobs`, `checkouts`, `app`, artifactr, `lattice_core.integrations` |
| `tools` | `native_file_tools`, the agent's toolset | `app`, `native`, artifactr and its agent, pydantic-ai |
| `fastapi` | `files_router`, people's uploads, check-out and check-in over HTTP, each person's pace of uploads, and `editor_app`, the app's browser build on an origin of its own | every layer but `sql` and `tools`, artifactr and its router, FastAPI |
| `sql` | `SqlBlobs`, `SqlCheckouts`, their tables and migrations | `manifest`, `blobs`, `checkouts`, SQLAlchemy, Alembic, `lattice_core.sql` |

## A write

```mermaid
graph LR
    person["a person"] -- "check-out, check-in" --> files["NativeFiles"]
    agent["an agent"] -- "edit: a batch of commands" --> files
    files -- "bytes and commands" --> app["App"]
    app -- "new bytes, outline,<br/>text, review" --> files
    files -- "1. put by digest" --> blobs[("Blobs")]
    files -- "2. lease, then EditArtifact:<br/>test old digest, replace" --> ws["Workspace"]
```

An agent's edit and a person's check-in end the same way. The bytes, the text and the review are put in the blob store, then one `EditArtifact` is committed through the workspace, the one write path (artifactr ADR-0002). A failure before the commit commits nothing, and what was put is collected later.

- **The revision is JSON Patch.** It tests `/content/sha256` against the digest it was made from, then replaces `/content`, `/provenance`, `/fingerprint`, `/text`, `/review`, `/outline` and `/pages`; the name is kept. `base_version` refuses a stale direct edit as `VersionConflict`, and the test refuses a stale proposal when it is accepted, as `PatchFailed` (artifactr ADR-0072).
- **One writer at a time,** through `Workspace.lease_artifact` (artifactr ADR-0071): `checkout:<id>:<participant>` for a check-out, eight hours unless extended, and `edit:<uuid>` for an agent's edit, 45 seconds. The lease is advisory, so the patch's guards hold whether or not a writer took it.
- **Provenance is a claim.** Any surface that commits `edit_artifact` can write anything into a manifest, so only the revision's actor is trusted, and nothing is authorized by provenance.

## The blob store

A blob is keyed by its tenant, workspace and artifact, then its digest: its access is its artifact's, revisions of one artifact share unchanged bytes, and bytes are never shared across artifacts or tenants. The digest and size are computed as the bytes arrive, up to the store's limit. In SQL, `artifactr_files_blobs` holds the bytes as `bytea`, stored `EXTERNAL` since zipped formats don't compress, or SQLite's `BLOB`; the bytes are loaded only when read, so putting bytes already there marks them as put without reading them. A store given quotas counts a workspace's and a tenant's bytes and files as it inserts new bytes, under a lock on the tenant's row of `artifactr_files_tenants` ([ADR-0017](adr/0017-a-persons-upload-told-by-its-bytes-read-before-it-is-committed.md)). On PostgreSQL, every table keeps each row to its tenant by row-level security, through `lattice_core.sql.tenancy` (artifactr ADR-0066).

Collection runs per workspace. It reads every revision of a native file, archived ones too, and every pending proposal, and deletes the blobs last put before a cutoff that none names, in batches, each statement checking again that the blob is still that old ([ADR-0002](adr/0002-blobs-in-a-port-of-the-package.md)).

## The app

`App` is four stateless calls, bytes in and bytes out: `apply` a batch of commands, `inspect` a file, `render` a page, and find `commands`. Each takes a deadline in seconds and fails as `AppFailed`, typed `timeout`, `crashed`, `too_large` or `refused`. An app names itself, its version and build, and declares `talk`, how much it talks to the host while a person edits in it, and `integration`, the key that switches it in a workspace. `FakeApp` reads and writes JSON files of paragraphs and comments, stamps every save as a native app does, and runs on every pull request ([ADR-0004](adr/0004-an-app-is-a-port-of-stateless-calls.md)).

Each crafting app is declared once, in `artifactr.files.craft.CRAFTS`, as its pinned release offers it: the dialect its CLI's MCP server speaks, the roots that CLI takes, the formats it keeps, whether it renders headless, its browser build's host surface, and whether lattice keeps its files or only what it exports. Its key is `files:<name>`, which lattice-core's registry declares too, off by default but WordCraft's; a test holds the two together. `Spawn` starts an app's CLI for every call, in an empty directory holding its roots, under the call's deadline, and refuses an app whose CLI confines nothing unless the operator says its files are trusted. An adapter subclasses `ToolsDialect`, for a server with a tool for each step, or `CommandsDialect`, for one that runs every step as a command, names its tools or commands, and reads a file into an `Inspection` its own way. The worker runs the same adapters inside its sandbox ([ADR-0009](adr/0009-each-crafting-app-declared-once-on-one-of-two-dialects.md)).

WordCraft's adapter, `Subprocess`, is the first `ToolsDialect`. It spawns `wordcraft-cli mcp` for every call, in an empty directory that is the CLI's read root and write root, and maps the call onto its tools: open or a blank document, one `batch`, a save, and the text, structure, comments and tracked changes read back. The fingerprint is read from the bytes in Python, the digest of the archive's parts' names and digests without `docProps/core.xml`, which every save stamps, inflating each part against a limit. Its talk level is `save`, since WordCraft's browser build only opens and saves files, and its switch is `files:wordcraft`. It reads a package's format from its main part, so a `.docm` or an `.odt` is told from a `.docx`. It is not a sandbox; the worker runs hostile files ([ADR-0005](adr/0005-wordcraft-headless-pinned-by-checksum.md)).

The worker, `worker_app`, serves an app's four calls over HTTP, one job at a time, behind a token the deployment generates: the file is the request's body, the call is ASCII JSON in its `Worker-Call` header, and a failure is 422 with its type. A call waits for its turn within its deadline, capped by the worker's `Limits`, and its CLI is started under a launcher that sets its CPU time, address space and largest file by `setrlimit` and `exec`s it; a sent file, a call or a reply past its limit is `too_large`. `Worker` is the application's side, an `App` whose name, version and image's digest are the worker's. A hostile corpus, a zip bomb, nested XML and an enormous image, runs through it nightly over WordCraft itself. The container, its internal network and its own limits are stackr's ([ADR-0013](adr/0013-the-worker-runs-each-call-under-limits-behind-a-token.md)).

GridCraft's adapter is a `ToolsDialect` too, over `new_workbook`, `open_workbook` and `save_workbook`, but for its batch: GridCraft's server has no batch tool, so each command is run by `execute_command` in turn, and the first that fails refuses the batch, the workbook unsaved. Its CLI confines nothing, so it is made only with `trusted=True`. GridCraft opens a CSV whatever it is named, so the adapter refuses a source that isn't a `.xlsx` before the CLI reads it, rather than save it as one. A workbook's outline is its sheets, with the ranges they use and their tables; its text is each sheet's cells as GridCraft shows them; it has no pages, GridCraft lists no comments, and it renders no page headless. GridCraft stamps nothing on a save, so the fingerprint is the digest of every part. Its talk level is `bridged`, as its build has a `?host=parent` bridge.

DeckCraft's adapter is a `ToolsDialect` over `new_presentation`, `open_presentation`, `save_presentation`, its `batch` and `render_slide`, whose slides it numbers from 1 as DeckCraft numbers them from 0. Its CLI confines nothing, so it is made only with `trusted=True`, and DeckCraft opens its own format whatever a file is named, so a source that isn't a `.pptx` is refused before the CLI reads it. A deck's outline is its slides' titles, its text each slide's shapes, tables and notes, its review each slide's comments, and its pages its slides. DeckCraft stamps nothing, but writes a deck it made in other XML than the same deck reopened, `<a:p/>` for `<a:p></a:p>`, so its `Package` is `canonical`: the fingerprint reads each XML part in its canonical form (C14N 2.0).

PdfCraft's adapter is the first `CommandsDialect`, whose defaults are PdfCraft's: `file.open`, which names the document `doc` in every command after it, `command_batch`, `file.save` and `render_preview`. A blank document is made by `doc_create`, since PdfCraft's `create.blank` has no headless tool. Its CLI takes one root, the call's directory. A document's outline is its bookmarks, its text each page's, its review its comments, and its pages its pages. PdfCraft stamps each save's time as the information dictionary's `/ModDate`, in a compressed object stream, so the fingerprint reads each object stream as what it holds, blanks the stamp, and leaves out the cross-reference stream and `startxref`, which only say where objects lie. A document PdfCraft had to repair to read, such as one cut short, is refused, since its save would be the repair. Its talk level is `bridged`.

Each app is pinned by the checksums of one release, in `scripts/crafts/<app>.sha256`, which `scripts/craft` checks before it unpacks anything, fetching each asset only when it is first asked for. Nightly's fidelity report runs for each app with a corpus, in `tests/files/corpus/<app>/`: it opens and saves each file, one per feature, with that release, and publishes which features it kept and whether saving twice is a fixpoint.

## The switch and the agent's tools

Each app is an integration of its own, named by its `integration` key, such as `files:wordcraft`, which lattice-core's registry declares. `NativeFiles` takes an app for each native type, or one for all, and asks its `Integrations` for a file's app before each upload, check-out, extension, check-in and edit of it, refusing with `NotEnabled` while that app is off in the workspace; reads go on ([ADR-0012](adr/0012-an-app-for-each-type-and-no-format-changed-by-a-check-in.md)). `NativeFiles.key_of` is the `key_of` of artifactr's `integration_gate`, so the same switch refuses an edit of a native file on any surface ([ADR-0006](adr/0006-the-agents-tools-behind-each-apps-switch.md)).

`native_file_tools` gives the agent the file's words and review, a page at a time, the app's commands, an edit by a batch of them, and, if the application turns it on, a rendered page. The toolset is offered only while the app is on, read once a step. A file a person has checked out is answered with who has it and until when, and the agent plans again after the check-in. `NATIVE_FILE_TOOLS` names each tool as a capability, and `NATIVE_FILE_CAPABILITIES` declares them, for lattice-core's `Enforced` and `OwnTools` ([lattice ADR-0050](../../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md)).

## People: check-out and check-in over HTTP

A browser build with no host surface only opens and saves files, as WordCraft's did before 0.11.0, so a person checks a file out, downloads it, edits it in the build, saves it and uploads it. `files_router`, beside artifactr's router and with its `resolve_actor`, has the routes: a file's status and lease, check-out, extension, check-in, a version's bytes, words or pages, and a proposal's words or pages, which a reviewer reads beside the head. Each names an artifact and a version, a check-out or a proposal, and resolves it through the workspace, as the actor, before any bytes move ([ADR-0008](adr/0008-what-portalr-reads-of-a-native-file.md)). `editor_app` serves the build as released on an origin of its own, under a policy that runs its own code only and reaches no other origin ([ADR-0007](adr/0007-check-out-over-http-and-the-editor-on-its-own-origin.md)). For a build with a host surface, it also serves the shim, lattice's page beside the build, which the portal frames and which frames the build, relaying open, save and dirty between them with every message's window and origin checked: talk level 1+, `bridged` ([ADR-0010](adr/0010-a-shim-beside-the-build-and-talk-level-one-plus.md)). A check-in in another format than the one checked out, by its `Content-Type` or as its app reads it, is refused as `FormatChanged`, and never converted.

A person adds a file by an upload: `POST /workspaces/{w}/files`, naming the native type, the file as the body. It asks `authorize` for `artifactr:create_native_file` and holds the person to a pace before a byte is read; the format is told by the first bytes, never the `Content-Type`; the app reads the file before anything is committed; and a client hears how the app failed in the route's words, never the app's, on every route ([ADR-0017](adr/0017-a-persons-upload-told-by-its-bytes-read-before-it-is-committed.md)).

## What it adds to the log

Nothing new. An upload is an `artifact_created`, and an edit or a check-in an `artifact_changed`, carrying the manifest, never the bytes. relayr bridges them as it does any artifact's, and feedback targets an artifact's version as for any type.
