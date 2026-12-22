# Implementation Policies

This document defines the implementation policy for ai-digest. It is a single
Python application, so the policy below is stated directly for Python instead
of separating a shared common section from per-language sections.

This document stands on its own. It is the whole implementation policy of this
repository, and no rule here is completed by a document kept somewhere else. A
subject it does not cover is a gap in this document, to be filled here rather
than looked up elsewhere.

The intent is to minimize redundancy while making the design intent explicit
and consistent for all contributors.

What this document decides is how the repository is implemented: the coding
rules, the separation of the batch and the viewer, the handling of settings and
credentials, the logging and the exit codes, the approach to tests and
documents, and the criteria by which a change is judged. The documents beside
it describe rather than decide. The README is the reference for the settings,
the command line and the shape of a run, [`DEPLOYMENT.md`](DEPLOYMENT.md) for
installing and scheduling the batch, and [`DEMO.md`](DEMO.md) for the offline
demo. Where a rule appears both here and in another document, this policy is
authoritative and the other document must agree with it. When the behavior
described in another document changes, that document must be updated before
the change is complete.

---

## 0. Governing Principle

**Simplicity is robustness.**

This is the governing principle for every rule below. It does not authorize
dropping required behavior, compatibility, security, safety, documentation, or
validation. It requires satisfying those requirements with no more complexity
than the actual problem justifies.

Complexity is itself a source of failure, compatibility risk, operational risk,
security risk, and maintenance cost. Do not add a branch, state variable,
helper, abstraction, dependency, network boundary, retry, fallback, validation,
configuration state, or framework unless the specification requires it or it
addresses a realistic failure mode with meaningful consequence.

Do not re-check a condition already guaranteed by a preceding successful
operation or an established invariant. Do not create a layer merely to resemble
a possible future architecture.

When two designs satisfy the same requirements, choose the one with less
control flow, less state, fewer dependencies, fewer side effects, fewer moving
parts, and fewer operational assumptions. Simplicity is judged by the number of
necessary concepts and behaviors, not by line count alone.

**Write in natural English.**

All English text must follow standard English grammar, usage, and idiom.
Write clear, natural sentences that readers can understand without relying
on conventions or shorthand specific to programmers. Use technical terms
where necessary, but avoid unnatural phrasing, unnecessary metaphors,
personification, and excessive abbreviation.

Do not use semicolons in prose. Use separate sentences or restructure the
sentence instead. Semicolons are permitted only when required by programming
language syntax, machine-readable formats, or other unavoidable requirements,
such as preserving a verbatim quotation. Stylistic preference alone does not
justify their use.

This principle applies to all English text, including source code comments,
docstrings, help text, diagnostic messages, log messages, documentation,
commit messages, pull request titles and descriptions, and version histories.

## 1. General Policy

### 1.1 Design Philosophy
- Prioritize clarity, portability, and explicit control over convenience.
- Favor predictable behavior and long-term maintainability.
- Avoid implicit behavior. Make control flow, errors, and side effects explicit.
- Keep the daily batch (`cli.py`) and the read-only viewer (`app.py`)
  independent, so that a failed or slow batch never takes the site down.

Where there are several ways to do something and the rest of this document does
not settle which, these come in order:

1. Do not put a credential into a log, an error message, a report or a commit.
2. Do not publish a topic, a citation or a link that the collected material
   does not support.
3. Keep the viewer serving while the batch is broken.
4. Do not widen where material is collected from, where it is sent, or where a
   report is published.
5. Let one misbehaving source degrade rather than end the run.
6. Fail an unattended run loudly enough to be acted on and quietly enough to be
   read.
7. Keep the archive plain files that another program can read.
8. Add no dependency that is not needed.
9. Add no setting, no route and no feature that is not needed.

A decision this list does not settle is settled where it arises, and recorded
here once it has been.

Use `must`, `always`, and `never` only for invariants that admit no reasonable
exception. Express preferences and situational decisions with `prefer`,
`should`, or other qualified wording.

Do not apply a rule literally where doing so would defeat the repository's
stated purpose, intended behavior, compatibility, safety, or approved change
scope.

Where the applicable specifications and policy leave a legitimate choice
open, an explicit maintainer decision governs that choice. General
conventions do not override it.

Documentation work, policy work, review, diagnostics, cleanup, or another
task whose stated scope does not include an implementation change must not
expand into one merely because an improvement opportunity is discovered.

Before changing established behavior, weigh the probability and impact of the
failure being prevented against the added complexity, new failure modes,
compatibility risk, operational cost, maintenance cost, and rollback cost.

A safety-motivated change is not automatically justified by Safety having
priority over Efficiency. Added complexity can itself create new failure
modes, compatibility risk, operational risk, and maintenance cost. Evaluate
the proposed change as a whole.

Behavior that has operated reliably over time is evidence and has value of
its own. Do not refactor established infrastructure merely because another
design appears cleaner, more modern, or more defensive.

An implementation change is made only when that change has been explicitly
chosen as part of the work being performed. Before deployment, validate it in
the supported and representative environments affected by the change. A
successful check in one convenient environment is not sufficient evidence for
a change whose compatibility risk extends to other supported environments.

### 1.2 Invariants
These lines are not crossed by a setting, by an option or by an extension.

- The batch is the only writer of `DATA_DIR`. No route of the viewer collects
  an entry, calls an API or writes a file, so the viewer needs neither a
  credential nor outbound access, and the site keeps serving yesterday's report
  while a batch fails.
- The archive stays plain files, one directory per day, so that it can be
  inspected, backed up or served by any web server. Do not introduce a database
  or a format that only the application can read.
- Every path under `DATA_DIR` is computed in `ai_digest/storage.py`. A date that
  arrives from a URL segment is validated against the anchored `YYYY-MM-DD`
  pattern before it names a directory, and a value that fails is refused, never
  repaired into one that passes.
- A credential is never a command line option, because a command line is
  readable by every user of the host. Credentials are read from the environment
  or from `.env` only.
- A credential is never logged and never quoted in an error message. It is
  reported as present or absent.
- Model output is data, not markup. It is rendered through Jinja autoescaping
  and never with `|safe`, and the viewer and the standalone HTML share the same
  templates so that both are escaped by the same rules.
- A link is published only when it is an absolute `http` or `https` URL. The
  collectors filter what they store and `safe_url` neutralizes what is already
  stored, so that a report written before the filter existed, or edited by hand,
  cannot put another scheme into an `href`.
- Collection and illustration retrieval use absolute HTTPS request targets only.
  Redirects are followed only while the resolved target remains HTTPS. An HTTP
  downgrade is refused before that request is sent. This is separate from the
  report-link rule above, which continues to allow absolute http and https
  citations.
- One misbehaving source never ends the run. An unreachable feed, a page that
  does not scrape, an image that is refused: each degrades to a warning and a
  fallback, and the run continues with what it has.
- A setting the code has no branch for stops the run and names itself. It is
  never read as the default, because a typo must not silently send a run that
  was meant to stay offline through a paid API.
- Nothing that must stay stable across processes is derived from the builtin
  `hash()`, which is salted per process. Category colors and every comparable
  mapping use a hash written in the module.
- Text that arrives from outside is material, never instruction. A feed entry,
  a scraped page, an abstract and a model answer are quoted into a prompt or
  stored as data. A sentence inside one of them that addresses the system is
  part of the material, and is summarized rather than obeyed.
- A setting that has been renamed is refused by its old name rather than read
  as its successor, so that a stale value on a host part way through a rename
  cannot decide where a run is sent or what it is billed to.

### 1.3 The Summarization Endpoint
The settings decide which API a run is sent to and what it is billed for, so
they are read strictly.

- Follow the backend-specific settings contract documented in the README and
  requirements. Never infer or invent an endpoint or a required setting. Honor
  only the defaults explicitly defined for the selected backend.
- Do not accept an unknown backend. A value the code has no analyzer for is
  refused before a request, never read as one of the backends that does exist.
- Do not infer what an endpoint supports from its model name or its URL.
  Speaking a wire protocol is not behaving like the vendor that defined it:
  whether a named `tool_choice` is honoured, and whether the thinking output
  can be turned off, are named settings, and a mode that is configured and
  unavailable is an error rather than a reason to try the other one.
- Distinguish a retry from a change of route. Retries belong to the SDK and
  their number is a setting an operator can see. The two backends are two
  explicit paths that a setting selects, not a fallback: neither is tried
  because the other failed, and both validate the parsed arguments identically,
  so a report does not differ by the route it took.
- Do not accept part of an answer. A report is the arguments of the tool call,
  or the whole of a text block that parses into an object carrying `topics`.
  An object cut out of surrounding prose is refused. Reading a report from a
  text block at all is a path an operator turns on by name, and a run that
  takes it says so.
- Do not vary the number of requests silently. A run costs the requests its
  settings describe.
- Say in the prompt what the request actually carries. A prompt that announces
  a window, a count or a kind of material the request does not carry describes
  something the model cannot see, and the answer is shaped by the description.

### 1.4 Logging and Output
- Use the standard `logging` module. Do not print status to standard output
  from library modules. Obtain a module logger with
  `logging.getLogger(__name__)` and log through it.
- Map severity to levels: `INFO` for normal progress, `WARNING` for a degraded
  but recoverable condition (for example a dropped malformed topic or a failed
  scrape that falls back to a generated card), and `ERROR` for a failure that
  ends the current command.
- A normal no-op, guard, or intentionally inapplicable item is not a warning
  merely because no work was performed. It may be silent. Warning level is for
  a degraded but recoverable condition that the operator should know about,
  such as the source and scrape failures already defined by this policy.
- Do not add a message merely to record ordinary control flow. Keep unattended
  output quiet enough that actionable warnings and errors remain visible.
- Configure logging once, at the entry point, with `logging.basicConfig` writing
  to standard error. Use a structured, timestamped format
  (`%(asctime)s [%(levelname)s] %(name)s: %(message)s`), in which the brackets
  set the level apart from the time and the logger name. Every line already
  carries its level, so do not repeat the level in the message.
- Display the `WARNING` level as `WARN` by calling
  `logging.addLevelName(logging.WARNING, "WARN")` immediately before
  `logging.basicConfig`. Do not call it when a module is imported, because the
  name applies to the whole process. Every other level keeps its standard name.
- Log messages must be human-readable and suitable for cron execution. Keep them
  low-noise: a single unattended run must not flood the log file with per-item
  output at the default level.
- Quiet third-party loggers that add nothing (for example lowering `urllib3` to
  `WARNING`) rather than raising the global level.
- Never log a credential, and never quote one in an error message. Say that a
  key is missing, not what was read.
- `--verbose` lowers the level to debug for one run. It is the only switch that
  does, and no module raises the level on its own.
- When a run replaces a setting from the command line, log which setting took
  which value, so that an unattended run states what it actually ran with.
- What is never written to the log, at any level, is a credential or the
  `Authorization` header. `--verbose` raises how much is shown, not what is
  permitted.
- The body of an API response is logged at debug level, and that is deliberate.
  What a run summarizes is public material: articles, abstracts and feed
  entries, none of it text a person entered in confidence. Reading the answer
  as it arrived is how a run that returned no tool call is diagnosed, so the
  rule that a system handling private text would keep here does not apply.

### 1.5 Control Flow Rules
- Reserve explicit termination (`sys.exit`) for the process entry point.
  Commands and helpers return their status. They do not call `sys.exit`.
- Normal execution paths must return normally and propagate status explicitly.
- Do not rely on implicit termination or language-specific shortcuts
  (for example a bare `except:` that swallows every error). When a broad
  `except Exception` is genuinely required, such as around a network call whose
  failure modes are open-ended, log the reason before returning a failure code.
- `RuntimeError` is the failure a configuration check or an analyzer raises when
  the run cannot go on. The command catches it, logs its message and returns a
  failure code. It never reaches the top level as a traceback.
- `ValueError` stays what it is in Python: a value that is wrong on its own
  terms, such as a date that is not a date. The caller that received the value
  from outside decides whether that means a refusal or a `404`.

### 1.6 CLI Conventions
- Command-line tools must provide consistent options:
  - `-h`, `--help` to display usage information and exit with code `0`.
  - `-v`, `--version` to display version information and exit with code `0`.
- Build the parser with `argparse`. `-h`/`--help` is provided by it, and
  `-v`/`--version` is declared explicitly.
- Help or version output represents a successful, user-requested termination.
- Invalid or unsupported options must result in usage output.
- Exit codes must be consistent and documented in the module header.
- Every setting of `config.py` may also be given as an option that names the
  variable it replaces, except the credentials and `PORT`. An option that is
  left out changes nothing, so an existing cron entry keeps behaving as before.
- An option value the pipeline cannot use is refused by the parser, before
  anything is collected and before an API call is made.
- Subcommands carry the verbs of the batch (`run`, `demo`, `render`, `list`).
  A new mode of operation becomes a subcommand. It does not become a flag that
  changes what an existing subcommand means.

### 1.7 Error Handling and Exit Codes
- Treat the operation result, whether later independent work continues, and
  whether anything needs to be reported as separate decisions. A required
  prerequisite whose absence makes correct completion impossible stops the
  affected command. An independent source failure continues only under the
  explicit degraded-source rules already defined by this policy.
- Detect command failures and unmet prerequisites early.
- Make an error observable at the layer responsible for reporting it, naming
  the reason and affected target when that context is useful. Do not require a
  lower layer to duplicate a message already emitted by the responsible caller.
- Exit code semantics follow widely accepted UNIX/Linux conventions and remain
  consistent across the repository.

#### 1.7.1 Exit Code Conventions
- **0: Success**
  The command completed successfully. This includes terminating after displaying
  help or version information without encountering an error.
- **1: General failure**
  The default failure code. Use it for invalid arguments, missing resources,
  processing errors, or any failure that does not require explicit
  classification (for example a missing API key, no entry collected, or a
  summarization error).
- **2: The command line was rejected**
  What `argparse` returns for an unknown option, a missing subcommand or an
  argument it cannot convert, such as a count that is not a positive whole
  number. Do not raise it from application code.
- **126, 127, 128 and above**
  Reserved by the shell and by signal convention. Do not redefine them for
  application errors.

### 1.8 Environment Differences
- Branch on what the environment provides, not on what it is called. A
  distribution name, a release number, a platform string or a Python build
  each answer a question the code is not asking. The question is whether the
  command, the file, the service or the format it needs is there.
- Keep that detection in one place. The same question answered separately in
  several places drifts apart as environments change.
- A capability the application can work without is detected where it is used,
  not declared as a requirement. Detection asks whether the capability is
  usable, not only whether it is present: a package can import while the
  backend it needs is absent, and a command can exist while the option this
  code passes it is not supported.
- Decide in advance what an absent optional capability leads to: use the
  alternative, skip the step, or refuse the run. Reporting is a separate
  decision. An expected or normal skip may be silent. Report the absence when
  it is degraded, actionable, or otherwise operationally relevant. Do not emit
  the same non-actionable absence on every scheduled run.

### 1.9 Documentation and Versioning
- Every module must contain a structured header, in this order:
  `Description`, `Routes` (the viewer only), the standard `Author`,
  `Source Code`, `License`, `Contact` block used across the repository,
  `Usage` and `Options` (executables and modules that take options only),
  `Exit Codes` (a module that can end the process with more than one status),
  `Requirements`, `Environment Variables` (`config.py` only),
  `Version History`.
- `Routes` sits next to `Description` because it says what the module serves,
  which is part of what it is. `Usage`, `Options` and `Exit Codes` say how the
  module is driven, and follow the identifying block.
- `Requirements` names `Python Version: 3.9 or later` first, then what the
  module needs beyond it: the third-party packages by name, `See
  requirements.txt` for an executable that needs the whole set, or
  `Standard library only` when it needs nothing else.
- "Test Cases" belong in the test code under `tests/`, never in the application
  modules.
- Documentation must be updated in sync with behavior changes. A change of
  behavior that a reader would look for in the README, in `.env.example` or in
  `doc/VERSIONS` is not finished until it is there as well.

#### 1.9.1 When to Bump a Module Version
- These rules apply to the `Version History` in each module header. Repository
  release versions and Git tags follow the separate rules below.
- Do not bump the version mechanically every time a file is touched. Decide
  based on the nature of the change:
  - Documentation-only, comment-only and formatting-only changes (help text,
    README/POLICY/VERSIONS wording, whitespace and layout, with no effect on
    behavior) do not bump the version.
  - A module version moves on a version-worthy behavior or specification
    change, and the calendar date bounds how many versions may result. A
    versioned unit must not have more than one version number for the same
    calendar date. This rule has no exception.
  - If another version-worthy change is made on a date already used by the
    newest entry, do not create another version. Keep one version for that
    date and rewrite the existing entry to describe the completed state,
    whether or not the new change is related to the one already recorded.
  - Separate commits, pull requests, independent features, bug fixes,
    security fixes, compatibility changes, breaking changes, or release units
    do not permit another version number on the same date. Coherence and
    independence may decide pull request scope or bullet grouping, but they
    never override the one-version-per-calendar-day rule.
  - On a later date, follow-up work that completes, corrects, or hardens the
    same newest change unit stays in that version even when it is made in
    another commit or pull request. Update the entry date to the date the
    completed unit reached its current form and rewrite the description to
    summarize the whole change. A later-date change that is independent of the
    newest entry starts a new version. The same-date rule above always
    applies first.
  - An internal cleanup or refactor that preserves observable behavior does
    not by itself bump the version.
  - If an independent version has intervened, a later fix to an older change
    is a new change unit rather than a retroactive rewrite across that
    intervening version.
  - Finalizing only the release date of an entry that already exists, such as
    changing `TBD` to the actual date, is not by itself a change. Classify that
    entry by what it contains, not by the date edit.
- The date of a `Version History` entry is the date of the change, written as
  `vX.Y YYYY-MM-DD`, with the newest entry first.
- Each entry's description is at most two lines, and a single line at or
  under 80 columns is preferred whenever practical.
- The first entry, at the lowest version the file's own history reaches,
  reads only `Initial release.` and nothing else.

#### 1.9.2 Source File Version Numbering
These rules apply to individual source files that carry their own version
history. Repository release versions are governed separately.

- Source file versions use a two-level `major.minor` scheme.
- When incrementing `minor` would reach `10`, roll over instead: increment
  `major` by 1 and reset `minor` to `0` (for example `v0.9` -> `v1.0`,
  `v1.9` -> `v2.0`, `v2.9` -> `v3.0`).
- Do not continue `minor` past `9` as in standard semantic versioning
  (do not use `v1.10`, `v1.11`, ...).
- Raising `major` for a reason other than the rollover is a decision the
  maintainer makes, not one this document derives from the change.
- Removing or renaming an option, changing what an existing argument means,
  changing a default so that an unchanged invocation does something else, and
  changing how a path or a configuration value is resolved are all incompatible
  changes. Say so in the `Version History` entry, so that the number the change
  is released under can be chosen knowing that.

An incompatible change that meets the repository-level history criteria is
also described as incompatible in `doc/VERSIONS`. The source-file history
and repository release history remain independent.

#### 1.9.3 Repository Versioning
- Repository release versions are independent of individual module versions.
- Record repository release versions in `doc/VERSIONS` and use the same versions
  for Git tags.
- Repository release versions may use a three-level `major.minor.patch` scheme.
- Work that is not released yet takes no version of its own: it belongs to the
  entry already standing at the top of `doc/VERSIONS`.
- An unreleased entry carries `(Release Date: TBD)`, and its version number
  stays provisional until it ships. An entry opened under one number may be
  released under another once what accumulated in it is known. Its final
  release number is decided at that point. Replacing `TBD` with the actual
  date is the release itself, not a change to record.
- A repository that has not yet made its first release is in its initial
  construction stage, and that stage takes no entry here. Typically this is the
  state while `v1.0` is the first release and the repository still stands below
  it, or `v1.0` itself is unreleased. The changes made while building up to that
  release are not accumulated in `doc/VERSIONS` one by one: the file is the
  record of released versions, not of the construction that precedes the first
  of them, and its first entry is written when that release is made.
- A documentation-only change takes no `doc/VERSIONS` entry, unless its scale
  makes it worth one line saying so.
- The package version exposed by `ai_digest.__version__` and `cli.py --version`
  tracks the application, and is bumped when a release warrants it, not on every
  change.

#### 1.9.4 doc/VERSIONS Structure
- `doc/VERSIONS` reads as a version-level summary of overall changes, not a raw
  commit log. It is a plain text document and follows the rules for one stated
  below, with the one exception of line length described here.
- Each entry opens with a heading of the form `vX.Y.Z (YYYY-MM-DD)`, or
  `vX.Y.Z (Release Date: TBD)` while it is unreleased, underlined with `-`
  characters, followed by one `-` bullet per change.
- Write one coherent change per bullet, at most two physical lines.
- A single line at or under 80 columns is preferred whenever practical.
  Names and identifiers necessary to describe the change may pass 80 columns
  on the bullet's one or two lines when they cannot be shortened without
  losing meaning.
- When a version history already exists, balance a new entry against the
  length of the existing lines, so that the whole file stays consistent.
  Holding to the form this file has settled on comes before the two-line,
  80-column limit above, and leaves that limit standing wherever no such
  form exists.
- `doc/VERSIONS` carries these guidelines again at its foot, and an entry
  written into it follows the limit recorded there.
- The first entry, at the lowest version `doc/VERSIONS` reaches, reads only
  `Initial release.` and nothing else.
- When an entry runs long, look first for what can be dropped or abstracted:
  the implementation detail, the example, the detailed reason, the secondary
  effect. Wrap onto the second line only when the abstracted entry still
  exceeds 80 columns.
- Keep the changed target, the behavior visible from outside, the effect on
  compatibility, the effect on safety, and the identifiers that matter.
- An entry that is long because it names the identifiers it needs is not
  shortened for its length alone.
- Merge changes that serve one purpose. Related changes to the same file within
  one version are merged as a rule. Changes to the same file that mean
  different things are left as separate entries rather than forced together.
- Place entries that touch the same feature, file or purpose near each other,
  and append an independent change to the end of that version. Reading well as
  a version comes before preserving the order the commits happened in.
- Use UTF-8.

#### 1.9.5 Document Format
- The format of a document is decided by what it is for and by the name it
  carries, not by whether part of its content happens to parse as Markdown.
- A document named with `.md` is written, displayed and maintained as Markdown.
- A document that carries no extension is a plain text document, and nothing in
  it assumes a Markdown renderer.
- Underlined headings, dashed lists, backquotes and bare URLs are readable as
  Markdown wherever they appear, and finding them in a plain text document does
  not make it one.
- The name states the format so that nobody has to infer it from the content.
  Reading a file to guess what it is gives a different answer to every reader
  and to every agent. The extension gives all of them the same answer.
- The two formats are kept apart because they are read in different places.
  Markdown is read rendered, in a browser, where the structure carries the
  meaning. Plain text is read raw, in a terminal, a pager or a diff, where the
  bytes are all there is. A rule that serves one damages the other, which is
  why the two sets of rules below are stated separately and are not merged.

#### 1.9.6 Markdown Documents
- A Markdown document may assume that it will be rendered, on GitHub or
  elsewhere.
- Use headings, lists, tables, code blocks, links and emphasis to make the
  structure of the document explicit.
- Name it with `.md`, so that the path states the format.
- `*.md diff=markdown` in `.gitattributes` gives it diff hunk headers that name
  the section, and that is there to be used.
- Both sides count: the structure after rendering, and how easy the source is
  to edit.
- Ordinary prose may be wrapped where that keeps the source readable, near the
  width the document already uses.
- The roughly 80 columns that plain text aims at is not a limit here, and is
  not applied to a Markdown document as one.
- A URL, a table row, a code block, a command, an identifier or a link
  construct may run long. Wrapping one of those costs a copyable line or a
  working table and buys nothing.
- Line length never justifies breaking the meaning of the markup or inserting a
  break the notation does not want.
- In a Markdown document the heading structure, the paragraph structure, the
  correctness of the notation and the rendered result come before the length of
  a physical line.

#### 1.9.7 Plain Text Documents
- A plain text document is read as it is, without GitHub's rendering and
  without any particular viewer.
- It stays readable on an old fixed-width terminal, under `less` or `cat`, in
  an editor and in a diff.
- Ordinary prose stays near 80 columns as far as it practically can.
- Near 80 columns is a guideline for readability on a terminal, not an absolute
  mechanical limit.
- A URL, a legal formula, a command, a required identifier, a table, or a line
  that is clearer left unbroken may exceed the usual width.
- Exceeding that width is not by itself a defect, and not by itself something
  that has to be corrected.
- Markdown-compatible headings and lists may be used to give such a document
  structure, but nothing in it assumes Markdown rendering.
- Judge it as raw text: how readable and how stable it is line by line, not
  what a renderer would make of it.

#### 1.9.8 Document File Naming
- A document written in Markdown takes a `.md` extension when it is newly
  created. ai-digest is a recent repository, so its Markdown documents carry
  the extension from the moment they are written: `doc/POLICY.md`,
  `doc/LICENSE.md`, and the design and operation documents beside them.
- The licence texts keep the extensionless names by which they are recognised:
  `COPYING` and `COPYING.LESSER`.
- A document that is not Markdown takes no extension, or `.txt`.
- An existing document is not renamed to add or change an extension. A path
  here is a public URL that the README, the other repositories, and pages
  outside them link to. Renaming breaks those links, and the ones outside can
  be neither found nor repaired.
- Rename only when the current name causes a failure that outweighs the links
  it breaks, and only after examining the references to it. `doc/POLICY.md` and
  `doc/LICENSE.md` were renamed under that exception: GitHub does not render a
  Markdown document that carries no extension, nothing in `.gitattributes`
  changes that, and every reference to these two files was inside this
  repository, where it was corrected in the same change.
- `doc/VERSIONS` keeps its name. It is not Markdown, so rendering does not
  apply to it.
- An older repository may keep an extensionless `POLICY` or `GUIDELINES`
  because history, a published path, an outside reference or compatibility
  weighs more there than rendering does. A name that differs between
  repositories is not by itself a policy that differs: the rule for naming a
  new document and the rule for keeping an existing path hold at the same time.
- The naming of a recent repository is not applied backwards to an older one,
  and the historical naming of an older repository is not copied into a recent
  one. Each name is decided where it lives.

#### 1.9.9 The Extensionless Documents Here
- `doc/VERSIONS` is the version history, plain text, without an extension.
- `doc/COPYING` and `doc/COPYING.LESSER` hold the official licence texts as
  plain text.
- None of the three is a `.md` document, and none of them is meant to be
  rendered as Markdown.
- Their official names, their legal wording and their published paths come
  first. Uniformity of form is not on its own a reason to rename them.
- `doc/LICENSE.md` carries `.md` because it is the Markdown document this
  repository presents to a reader.
- `LICENSE.md` and the `COPYING` texts have different roles, so having both is
  neither a duplicate nor an inconsistency.
- Do not rename `doc/VERSIONS`, `doc/COPYING` or `doc/COPYING.LESSER` to `.md`
  because they contain a symbol a Markdown renderer would accept.

#### 1.9.10 Document File Attributes
- What `.gitattributes` says about a diff does not decide the format of a
  document. It describes documents whose format their names have already
  settled.
- `.gitattributes` gives `diff=markdown` to `*.md`, so that a diff hunk header
  names the section it falls in. A document named with `.md` is covered by that
  line and needs no entry of its own.
- `doc/VERSIONS` is excluded. It is underlined plain text, and `diff=markdown`
  empties the hunk headers that otherwise name the version. Leaving it out
  agrees with treating it as a plain text version history.
- `doc/COPYING` and `doc/COPYING.LESSER` are excluded as the licence texts,
  which agrees with their role as the official legal wording.
- No file is given `linguist-language`. Nothing in `.gitattributes` makes GitHub
  render a document that carries no extension. That is what the `.md` names are
  for, and an extensionless document is not dressed up as Markdown.
- How a document appears on GitHub is not a reason on its own to change its
  format or its attributes.

#### 1.9.11 Form and Role
- Bringing every document to one extension, one line width and one way of being
  displayed is not a goal in itself.
- Choose the form from the role of the document, where it is read, the path it
  is published under, what it must stay compatible with, and how it is edited.
- What is kept uniform is not the appearance of the documents but the criterion
  by which their form is chosen.
- Markdown documents and plain text documents living side by side in one
  repository is the intended design, not an untidiness to be resolved.
- Modernizing or unifying a format must not cost an existing path, a legal
  text, readability on a terminal, or the legibility of a diff.
- Before changing a file name or a line width, find out why the current form
  was chosen.

A concrete specification has exactly one authoritative home appropriate to the
responsibility that owns it. Other documents may link to or summarize that
specification for navigation, but they do not create a competing normative
copy.

The implementation is the primary evidence of what currently happens. It is
not, by itself, proof that the current behavior is the intended specification.

When implementation and documentation disagree, compare the implementation,
documented interface, component header, history, existing design, and
maintenance intent. If the implementation contains a regression, do not adopt
that regression as the specification merely because it is present in the
current code.

### 1.10 Comments, Docstrings and Language
- Comments must be written in English only.
- Comments must be imperative, concise, and action-oriented
  (for example `# Validate input`, `# Initialize environment`), avoiding
  redundant lead-ins such as `# Function to ...`.

A comment preserves a reason, constraint, non-obvious intent, or decision that
a later change could otherwise undo. Do not use comments merely to restate code
whose operation is already evident.

An anchored regular expression, a hand-written hash, or a byte limit may
look arbitrary. Record the reason for such a decision in its comment.

- Every public function, class and method carries a docstring stating what the
  call returns or does.
- A one-line docstring stays on one line, with a space inside each pair of
  quotes: `""" Return True when the string is a plain YYYY-MM-DD date. """`.
- A longer docstring opens on the line after the quotes, and describes the
  non-obvious parameters under `Args:` and the result under `Returns:`.
- Name a thing by what it is, not by a part of it. The shell is the interpreter
  that runs a shell script, so a script is not "a shell", in the same way that
  a USB memory stick is not "a USB". The same loss happens wherever a shorthand
  reaches for the interface, the format or the container instead of the thing
  itself. This applies to the headers, the documents and the commit messages as
  much as to the comments.

Write English explanatory prose in clear, natural sentences. Do not replace a
sentence with a label and a colon, a status prefix such as `Implement:` or
`Incompatible:`, a symbol, or an unexplained abbreviation.

Apply this to English prose in comments, docstrings, documentation, version
histories, release notes, commit messages, and pull request descriptions.

This rule does not alter the established forms of headings, list labels,
tables, code, configuration syntax, machine-readable fields, literal
interface strings, or non-English content required by the repository's
purpose.

Wrap ordinary prose at approximately 80 columns where practical. Preserve
the logical structure of paragraphs, lists, and other document elements.
Do not break URLs, code, tables, identifiers, or other elements whose
structure requires a longer line.

Shared boilerplate must retain its common wording, line breaks, blank lines,
and formatting. Do not reformat it independently in individual repositories.
Its established common form takes precedence over the ordinary line-wrapping
guideline.

Do not rewrite historical entries or unrelated text merely to align their
style.

- State an effect on compatibility in a sentence, for example "an incompatible
  change to the sources a run reads", and not as a prefix such as
  `Incompatible:`. The entries already written are not reflowed to suit this.

### 1.11 Testing and Operation
- Tests live under `tests/` as `test_*.py` and run with
  `python -m unittest discover -s tests`.
- Use only the standard library for tests: `unittest` and `unittest.mock`.
- Tests must not perform network access or call the Claude API. Stub the client
  and feed collectors fixed input instead.
- A test needs no credential, no `.env` and no reachable endpoint.
- A test writes nothing outside a temporary directory. Nothing under `data/` is
  touched by the suite.
- Run the suite from the repository root, because the tests import the top-level
  modules (`config`, `cli`, `ai_digest`) from there.
- The runner exits `0` only when every test passed, which is what a cron job or
  a CI step checks. A passing suite says nothing about the feeds or the API
  being reachable. Only an actual run does.
- A fix for a defect arrives with the test that fails without it.
- Assume cron execution by default. The batch reads its configuration from the
  environment or `.env`, so required variables are defined explicitly there.
- The batch must be safe to run twice for the same date: a second run replaces
  the report of that day rather than appending to it or refusing to start.
- Anything else that changes state on the host is safe to run twice as well,
  the deployment steps and the utilities under `tools/` included. Check the
  current state before changing it, rather than assuming the state a previous
  run left behind.
- The batch, the viewer and the utilities run with the privileges their work
  needs and no more. A step that needs a raised privilege takes it for that
  step. The process does not run its whole body under it.

### 1.12 Pull Request Scope and History
A pull request carries one coherent higher-level purpose, which may require
coordinated changes across several files or responsibilities.

Do not split one approved purpose mechanically by individual finding, file,
or review comment, and do not include unrelated cleanup, formatting, or
feature work.

Represent one coherent change as one commit and amend review corrections
instead of accumulating follow-up commits.

Rewriting the history of a branch under review requires an explicit
instruction from the maintainer. When such a rewrite is authorized, use
`--force-with-lease` and limit the operation to the branch under review.

Check the final branch against its base to remove abandoned intermediate
wording and work. Merge only with explicit maintainer approval.

Unless explicitly instructed otherwise by the maintainer, an automated agent
must commit authorized changes to a work branch and submit them through a
pull request targeting the approved base branch.

An automated agent must not commit or push directly to `master` without
explicit instructions from the maintainer authorizing that operation.

Creating or updating a pull request does not authorize the agent to merge it
or enable auto-merge. Either action requires an explicit instruction from
the maintainer.

Authorization for one operation does not imply authorization for another.
These rules do not change a human maintainer's authority.

#### 1.12.1 One Purpose to a Pull Request
- "Purpose" means the higher-level reason the pull request exists, not an
  individual finding, issue, file, function, or review comment. Several
  findings may belong to one purpose when they are part of the same
  cross-cutting investigation, maintenance task, defect class, migration,
  release preparation, or quality correction.
- Do not split a pull request mechanically by finding or file. Before splitting
  one approved work group, consider semantic coherence, shared files, merge
  conflicts, duplicated validation, branch and pull-request management cost,
  and whether the parts truly need independent review, release, rollback, or
  acceptance.
- Changes that serve different purposes are proposed separately, as a rule,
  even when they touch one file and even when one was noticed while the other
  was being made. A pull request is accepted or rejected whole, and a mixed one
  leaves no way to take the part that is wanted.
- An unrelated change noticed in passing is proposed on a branch of its own. A
  finding discovered while carrying out the approved purpose is not "in
  passing" merely because it was unknown before the investigation. It may
  remain in the same pull request when it serves that purpose.
- Tidying, renaming and reformatting that the change does not require are a
  change of their own. Attached to something else, they bury the change the
  reviewer came to read.
- Work that cannot stand without the change is not a second purpose. Its
  `doc/VERSIONS` entry, the `Version History` entry in the header of the module
  it changes, the test that fails without it, and the README or `.env.example`
  line a change of behavior requires, belong to the change that requires them.
- Where the separation is genuinely artificial, because neither part is correct
  or reviewable without the other, they are proposed together and the request
  says why.

#### 1.12.2 Keeping a Branch to Its Change
- Commits such as "fix review comment", "address feedback" or "resolve
  conflict" describe the review rather than the change, and do not belong in
  the history that is merged.
- A branch is split into several commits only when it genuinely carries several
  independent changes. The reasoning is the one that decides a `doc/VERSIONS`
  bullet: coherence, not chronology.

#### 1.12.3 Leaving No Trace of the Correction
- Each revision is read against the base branch, not against the revision
  before it, so that a correction leaves no residue in the diff that is merged.
- A correction withdraws what it replaces. Code, comments and wording
  introduced by an earlier revision and since abandoned are removed, not left
  standing beside their replacement.
- Conflicts with the base branch are resolved by rebasing onto it, so that no
  merge commit enters the branch.
- A rewritten branch invalidates the copies others have fetched. Force pushing
  is confined to the branch under review, and the rewrite is stated whenever
  the branch is shared.

### 1.13 Judging a Change
Before accepting a change, ask whether it is the smallest coherent change that
serves its purpose, whether it alters behavior outside that purpose, whether it
adds an unnecessary dependency or side effect, whether it exposes private
information, and whether directly affected documentation remains correct.

Before a change is proposed, it answers these:

- Does it cross an Invariant? Then it is not made.
- Does it widen where material is collected from, where it is sent, or where a
  report is published?
- Can a credential reach a log, an error message, `.env.example` or a report
  through it?
- Does it let the viewer write, or make the batch depend on the viewer?
- Does it change an existing option, setting, output path, exit code or report
  layout that a cron entry or a deployed copy depends on?
- Does it turn a degraded source into a failed run, or a failed run into a
  silent one?
- Does it add a dependency, and does that dependency earn its place?
- Does a test fail without it?
- Which documents change with it: the module header, `.env.example`, the
  README, `doc/VERSIONS`?

---

### 1.14 License
- Follow the applicable terms in `doc/LICENSE.md`, `doc/COPYING`, and
  `doc/COPYING.LESSER`. Those documents are the authority for licensing.
- Every module header repeats the license line of the standard block, so that a
  file read on its own still states its terms.
- Add a dependency only when its license is compatible with that choice.

Content adapted from an external article, answer, documentation example, source
file, dataset, or other third-party material credits its source and respects
the license or redistribution terms that apply to it.

## 2. Python Implementation Policy

### 2.1 Supported Versions and Compatibility
- Target Python 3.9 or later, and state `Python Version: 3.9 or later` in module
  headers. Do not state a minimum higher than the code actually requires.
- Type hints are used throughout and are part of the house style. They are not
  avoided for backward compatibility, because the supported floor is 3.9.
- Prefer `str.format()` over f-strings, consistent with the existing code base.

### 2.2 Header Formatting Rules
- The shebang must be `#!/usr/bin/env python`. Do not use `python3`.
- Include the encoding header:
  `# -*- coding: utf-8 -*-`

### 2.3 Program Structure
- Define `main() -> int` as the entry point of an executable and terminate with
  `sys.exit(main())`.
- Use early returns to simplify control flow.
- Group imports as standard library, third party, then local, and import a
  third-party package inside the function that needs it only when that package
  is optional, so that the module still imports without it.

### 2.4 Configuration
- Keep configuration in `config.py`: every setting lives in the `Config`
  dataclass, read from environment variables and optionally from `.env`. The
  module performs no network access and touches no file beyond `.env`, so it is
  safe to import from anywhere, including the viewer and the tests.
- Validation belongs where the meaning of a setting is decided: the scoped
  loaders and their shared resolution helpers convert and normalize only the
  settings used by that execution path, and the `validate_*` methods refuse an
  effective configuration no backend can serve. `load_config()` is retained
  for compatibility and tests and is not called by an application execution
  path. A command runs the checks it needs before it collects anything.
  `--version` and the tests run none.
- An empty or whitespace-only string setting reads as unset, so that a bare
  `NAME=` line in `.env` behaves exactly like the absent line.
- Every setting is documented in three places that must agree: the
  `Environment Variables` block of `config.py` (the name, what it decides,
  whether it is required, and the default when it has one), `.env.example` as a
  file to copy, and the README for a reader who is not editing code.
- `.env.example` ships no placeholder credential. An empty value is honest about
  being unset. A fake key would pass the authentication check and fail only
  after a whole run has been spent.

### 2.5 Dependencies and I/O
- Runtime dependencies are declared and version-pinned in `requirements.txt`
  with compatible ranges, so that a future major release cannot break an
  unattended cron run. Add a dependency only when it earns its place. Prefer the
  standard library otherwise.
- A package that only one backend or one developer tool needs stays out of
  `requirements.txt` and is named where it is required (in the comment at the
  end of that file, in the README, or in the header of the tool that drives it),
  so that a default installation carries one API client rather than two. Import
  such a package inside the call that uses it, and name the package to install
  in the error message raised when it is missing.
- Always pass `encoding="utf-8"` for text file operations.
- Treat scraping and every external fetch as best effort: enforce timeouts and
  size limits, and fall back rather than failing the whole run when a single
  source misbehaves.
- Every outbound request carries an explicit timeout. There is no request
  without one, because an unattended run must not hang until the next one
  starts. A collector or scraper request also carries the configured
  User-Agent. The summarization request does not carry it. A collector or
  scraper timeout bounds the whole fetch by a single wall-clock deadline, not
  each socket operation separately, so a slow trickle of bytes cannot reset
  the budget and hold the request open past it.
- Treat everything fetched as untrusted input: a feed entry, a scraped page and
  a model answer are validated before they are stored, and a value that does not
  validate is dropped with a warning rather than repaired into something that
  passes.
- A decoder is a fetch too. Reading an image or parsing a document can fail or
  refuse its input outside the exceptions of the fetch, and those failures
  belong to the best-effort path as well, not to the traceback that ends a run
  whose summarization has already been paid for.
- `tools/` holds developer utilities that belong to neither the batch nor the
  viewer. They follow the same header, logging and exit code rules, and they may
  require a package that `requirements.txt` does not install.
