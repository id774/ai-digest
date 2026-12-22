# ai-digest

## Contents

1. [Overview](#overview)
2. [Features](#features)
3. [Requirements](#requirements)
4. [Installation](#installation)
5. [Configuration](#configuration)
6. [Standalone use, no API key](#standalone-use-no-api-key)
7. [Usage](#usage)
8. [When something fails](#when-something-fails)
9. [Tests](#tests)
10. [Deployment](#deployment)
11. [Repository Structure](#repository-structure)
12. [The Japanese that stays](#the-japanese-that-stays)
13. [Demo and sample output](#demo-and-sample-output)
14. [Primary Branch](#primary-branch)
15. [License](#license)

## Overview

**ai-digest** collects AI related papers and news once a day, organizes them
into topics through the configured summarization backend, and publishes the
result as a browsable HTML report together with a single composite PNG image.
API-backed backends can translate and edit the topics in Japanese. `plain`
mode remains mechanical and needs no credential.

The batch pipeline and the web viewer are separate processes. `cli.py` performs
the daily collection and generation, writes everything under
`data/reports/<date>/`, and exits. `app.py` is a read only Flask application
that serves what the batch already produced, so a failed or slow run never takes
the site down and the web process needs no API key. The two also resolve their
configuration independently: the viewer reads only `DATA_DIR` and `PORT`,
`cli.py list`, `cli.py prune` and `cli.py clean` read only `DATA_DIR`, and a
malformed or missing batch setting can never stop any of them. See
[Configuration](#configuration).

Every topic carries an illustration. The application first tries to obtain a
real image from the source, an `ar5iv` figure for arXiv papers or the Open Graph
image for news articles, and draws a card locally with Pillow when that fails.
Scraping is best effort by design. A publisher changing its markup degrades the
look of the report, never its availability.

An API-backed summarization endpoint is used only for the topic-editing stage.
Collection (arXiv, RSS/Atom) and every image path already run without an API
credential. Setting `SUMMARIZER_BACKEND=plain` removes the endpoint dependency:
no summarization API is called, but the run still reaches the network over HTTPS
for the papers and news feeds and, unless `--no-images` is given, for the source
pages and images. See [Standalone use, no API key](#standalone-use-no-api-key).

- Requirements definition: [doc/REQUIREMENTS.md](doc/REQUIREMENTS.md)
- Basic design: [doc/BASIC_DESIGN.md](doc/BASIC_DESIGN.md)
- Debian and nginx deployment: [doc/DEPLOYMENT.md](doc/DEPLOYMENT.md)
- Demo mode and the screenshots: [doc/DEMO.md](doc/DEMO.md)
- Implementation policy: [doc/POLICY.md](doc/POLICY.md)
- Repository version history: [doc/VERSIONS](doc/VERSIONS)

## Features

- **Daily pipeline in a single command**: collect, deduplicate, summarize,
  illustrate, render
- **Structured API-backed summarization**: the selected API backend returns
  tool-call arguments that are validated as structured data rather than prose
- **API-backed Japanese editing**: with an API-backed backend, English sources
  are translated and condensed into two to four Japanese bullet points per
  topic. `plain` keeps the source language
- **Backend-specific categories**: API-backed backends let the model choose a
  label for the day's content. `plain` derives the label mechanically from the
  source origin, and colors are derived from the resulting label
- **Resilient image handling**: scraping is attempted first and falls back to
  locally generated cards
- **One image per day**: a composite PNG summarizing the whole report, drawn
  with Pillow, without a headless browser
- **No database**: reports are plain JSON and PNG files under one directory per day
- **Deployable as is**: `systemd`, `nginx` and `cron` examples in
  [deploy/](deploy), a `Procfile` for Heroku

## Requirements

- Python 3.9 or later
- A credential for an endpoint speaking the Anthropic Messages API or the OpenAI
  Chat Completions API, unless `SUMMARIZER_BACKEND=plain` (see
  [Standalone use, no API key](#standalone-use-no-api-key))
- A CJK capable TrueType font, for example the `fonts-noto-cjk` package. See
  [Japanese font](#japanese-font)
- Outbound HTTPS access to `export.arxiv.org`, the configured feeds, source
  pages used for optional illustrations and, unless running standalone, the
  configured summarization endpoint

Python dependencies are listed in `requirements.txt`:

| Package | Purpose |
|---|---|
| Flask | Web viewer and Jinja2 templates |
| anthropic | Client for the `anthropic-compatible` Messages API backend |
| feedparser | arXiv Atom and news RSS parsing |
| requests | HTTP transport for the collectors and the scraper |
| beautifulsoup4 | HTML parsing for figure and Open Graph extraction |
| Pillow | Fallback cards and the composite summary image |
| python-dotenv | Loading of the local `.env` file |
| gunicorn | Application server used in production |

## Installation

The following steps assume Debian or Ubuntu. Adjust the package manager commands
for other systems.

### 1. Install the system packages

```sh
sudo apt update
sudo apt install python3 python3-venv python3-pip fonts-noto-cjk
```

`fonts-noto-cjk` is not optional in practice. The generated images always
contain Japanese interface text, and API-backed reports also draw Japanese topic
text. The `plain` backend may preserve non-Japanese source titles and bullets,
but the fixed image labels still require CJK glyphs. Neither the bitmap font
bundled with Pillow nor DejaVuSans contains those glyphs, so without a
CJK-capable font the affected image text renders as empty boxes.

### 2. Clone the repository

```sh
git clone https://github.com/id774/ai-digest.git
cd ai-digest
```

### 3. Create a virtual environment and install the dependencies

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure the environment

```sh
cp .env.example .env
$EDITOR .env
```

Choose `SUMMARIZER_BACKEND` first. With `plain`, no summarization credential is
required. With `anthropic-compatible` or `openai-compatible`, set exactly one of
`SUMMARIZER_API_KEY` or `SUMMARIZER_AUTH_TOKEN` as required by the configured
endpoint. The `.env` file is ignored by Git and must never be committed. Exported
variables take precedence over `.env` values.

The settings that address the endpoint are named after the summarization stage
rather than after a vendor, because the same key, base URL and model reach
whichever endpoint is configured. The `ANTHROPIC_*` and `OPENAI_*` names they
replaced are rejected at startup, with an error message identifying their
replacements. See
[Renamed settings](#renamed-settings).

### 5. Verify the installation

```sh
python cli.py --version
python cli.py list
python -m unittest discover -s tests
```

The first command prints the version, the second prints nothing on a fresh
installation because no report exists yet. The third runs the whole test suite,
which needs no network access, no API key and nothing beyond the standard
library and the installed dependencies. See [Tests](#tests).

## Configuration

All settings are read from environment variables, optionally through `.env`.
They are collected in `config.py`. Settings used by the batch also have
command-line overrides on `cli.py` except `SUMMARIZER_API_KEY` and
`SUMMARIZER_AUTH_TOKEN`. `PORT` belongs to the viewer. See
[Overriding a setting for one run](#overriding-a-setting-for-one-run).

Each execution path resolves only the settings it actually uses: `cli.py run`
reads the full table below except `PORT`. `cli.py list`, `cli.py prune` and
`cli.py clean` read only `DATA_DIR`.
`cli.py render` adds `AI_DIGEST_FONT_PATH` and `LOOKBACK_HOURS`, the latter only
as the fallback for a stored report predating that statistic. `cli.py demo` adds
`AI_DIGEST_FONT_PATH` and `MAX_TOPICS`, but not `LOOKBACK_HOURS`, since demo
collects nothing and records no window. The viewer reads only `DATA_DIR` and
`PORT`. A setting outside that path's own scope being malformed, missing, or
carrying a superseded name never stops it. Within its scope, a setting that a
command-line option replaces is not read from the environment or `.env` at all,
so an invalid lower priority value cannot stop a run whose effective value is
valid. The order is command line, exported environment, `.env`, then the
default. A superseded variable name is still refused whether or not an option is
given.

The `--summarizer-base-url` override is recorded by name with a redacted value.
Its URL is never printed in the override log.

| Variable | Default | Description |
|---|---|---|
| `SUMMARIZER_BACKEND` | `anthropic-compatible` | Wire protocol of the summarization endpoint. `anthropic-compatible` speaks the Anthropic Messages API. `openai-compatible` speaks the OpenAI Chat Completions API. See [OpenAI-compatible endpoints](#openai-compatible-endpoints). `plain` builds topics mechanically, with no credential and no clustering or translation. See [Standalone use, no API key](#standalone-use-no-api-key). Any other value stops `cli.py run` before it collects anything, rather than falling back on the default. |
| `SUMMARIZER_API_KEY` | none | API key of the endpoint. Mutually exclusive with `SUMMARIZER_AUTH_TOKEN`. |
| `SUMMARIZER_AUTH_TOKEN` | none | Bearer token of the endpoint. Mutually exclusive with `SUMMARIZER_API_KEY`. |
| `SUMMARIZER_BASE_URL` | none | Base URL of the endpoint. Optional on `anthropic-compatible`, where empty means Anthropic itself. Required on `openai-compatible`, whose base URL must include the version path. An explicit value must be HTTPS, have a usable host and a valid port when present, and must not contain URL credentials (userinfo). Invalid values are rejected before collection without quoting the URL. Use `SUMMARIZER_API_KEY` or `SUMMARIZER_AUTH_TOKEN` for credentials. |
| `SUMMARIZER_MODEL` | `claude-sonnet-4-5` on `anthropic-compatible` | Model specified in the request. Required by `SUMMARIZER_BACKEND=openai-compatible`, whose model names are the endpoint's own. |
| `SUMMARIZER_MAX_RETRIES` | `2` | Maximum number of retries the SDK may make per request, on either API backend. A value of `0` allows a single request attempt per run. |
| `SUMMARIZER_THINKING_MODE` | `default` | Read by `anthropic-compatible`. `default` sends no thinking parameter and keeps the provider default. `disabled` sends `thinking.type=disabled`, for a model that would otherwise think until the output budget is gone. |
| `SUMMARIZER_TOOL_CHOICE_MODE` | `forced` | Read by `anthropic-compatible`. `forced` names `build_report` in `tool_choice`. `any` demands a tool without naming one. `auto` lets the model choose the tool and disables parallel tool use. |
| `SUMMARIZER_TEXT_JSON_FALLBACK` | `disabled` | Read by `anthropic-compatible`. `enabled` also accepts a report written as JSON text when no tool call came back. See [When the endpoint returns no tool call](#when-the-endpoint-returns-no-tool-call). |
| `ARXIV_CATEGORIES` | `cs.AI,cs.LG,cs.CL,cs.CV,cs.CR` | arXiv categories to collect, comma separated: artificial intelligence, machine learning, computation and language, computer vision, and cryptography and security. |
| `ARXIV_MAX_RESULTS` | `60` | Maximum entries fetched per category. |
| `NEWS_FEED_URLS` | the seven feeds listed below | RSS or Atom feeds to collect, comma separated. Every non-empty item must be an absolute HTTPS URL without embedded credentials (`user:password@`), which are refused before collection without being printed. Blank disables news-feed collection. |
| `LOOKBACK_HOURS` | `24` | Length of the collection window in hours, counted back from its end: the start of the run, or the midnight after a past `--date`. Entries dated after the end are excluded. For `run`, the window must fit within the representable UTC datetime range. See [Collecting a past date again](#collecting-a-past-date-again). |
| `MAX_TOPICS` | `6` | Maximum topics per report, `1` through `6`. Six fills the summary image grid. report.json, the HTML and summary.png always describe the same topic set. |
| `MAX_OUTPUT_TOKENS` | `8000` | Tokens the model may produce in one answer, on either API backend. A model that thinks before answering spends the same budget. |
| `SUMMARIZER_TIMEOUT` | `180` | SDK HTTP timeout setting in seconds for each summarization attempt on either API backend. It is not a whole-attempt wall-clock deadline. See [Timeouts](#timeouts). |
| `AI_DIGEST_FONT_PATH` | probed | Path of the font used for image generation. Blank probes automatically. An explicit value must be a font Pillow can load, or the command fails. See [Japanese font](#japanese-font). |
| `DATA_DIR` | `data/reports` | Directory holding the generated reports. |
| `HTTP_TIMEOUT` | `60` | Timeout in seconds of every collector and scraper request. The summarization request uses `SUMMARIZER_TIMEOUT`. |
| `USER_AGENT` | `ai-digest/1.0 ...` | User-Agent sent with every collector and scraper request. The summarization request does not carry it. |
| `PORT` | `3000` | TCP port used by the development server and by gunicorn. Valid values are 1 through 65535. The default is 3000. |

The default `NEWS_FEED_URLS` are, in this order:

| Feed | URL |
|---|---|
| OpenAI News | `https://openai.com/news/rss.xml` |
| Google AI Blog | `https://blog.google/technology/ai/rss/` |
| Hugging Face Blog | `https://huggingface.co/blog/feed.xml` |
| Google Research | `https://research.google/blog/rss/` |
| Apple Machine Learning Research | `https://machinelearning.apple.com/rss.xml` |
| Microsoft Research | `https://www.microsoft.com/en-us/research/blog/feed/` |
| NVIDIA Developer Blog | `https://developer.nvidia.com/blog/feed` |

With `anthropic-compatible` or `openai-compatible`, at most 60 deduplicated
entries are sent to the model: 45 papers and 15 news articles in the usual case.
A kind that has fewer entries than its share leaves the unused places to the
other kind, and when fewer than 60 entries remain all of them are sent. The
model still chooses at most `MAX_TOPICS` topics by importance. The share is
fixed and is not a setting. `plain` does not use it and takes the most recent
deduplicated entries by publication time.

Every numeric setting above shares one rule: unset or blank uses the default
shown. An explicit value that is not a whole number, or that is out of range,
is refused instead of silently falling back to the default.
`SUMMARIZER_MAX_RETRIES` accepts `0` and above. `MAX_TOPICS` accepts `1`
through `6`. Every other numeric setting requires `1` or above. For `run`,
`LOOKBACK_HOURS` must also be small enough to subtract from the end of the
window, the current UTC time or the midnight after a past `--date`, without
passing the earliest representable datetime. The corresponding command-line
option enforces the same range. `render` only uses the window for a stored
report's period label and retains its positive-integer check.

Source retrieval is HTTPS-only. Feed and scraper redirects are followed only
while their resolved targets remain HTTPS. An HTTP downgrade is refused before
the next request is sent. This does not change citation compatibility: reports
may still contain ordinary absolute HTTP or HTTPS source links, but the batch
does not fetch an HTTP source page for illustration.

Initial request targets and redirects containing URL credentials are refused
before the affected request. Refusal messages do not quote the URL. An article
or paper link containing URL credentials (userinfo) is not collected or
published. A stored legacy link of that kind renders as no link. An image URL
with userinfo is not fetched. A later safe image candidate may be tried, and
otherwise a local card is used. Image credits contain no userinfo. A paper or
news article without a nonblank title is skipped without discarding the other
entries from its source. The application does not invent a title. An entry
without a usable publication timestamp is dropped with a warning. It does not
fail its source or count as outside the collection window.

### Anthropic-compatible APIs

Set a base URL and Bearer token to use an Anthropic-compatible Messages API.
For example, Sakura AI Engine can be configured as follows. Choose
`SUMMARIZER_MODEL` from the model names currently offered by the configured
service. This repository does not copy the service-owned model catalogue.

```env
SUMMARIZER_AUTH_TOKEN=<UUID>:<secret>
SUMMARIZER_BASE_URL=https://api.ai.sakura.ad.jp
SUMMARIZER_MODEL=<model-name>
SUMMARIZER_THINKING_MODE=disabled
SUMMARIZER_TOOL_CHOICE_MODE=auto
SUMMARIZER_BACKEND=anthropic-compatible
```

Do not set `SUMMARIZER_API_KEY` and `SUMMARIZER_AUTH_TOKEN` together.
The provider must support `tools` and `tool_use` responses.

Being compatible with the Messages API does not mean behaving like Anthropic.
Support for a named `tool_choice` and for the thinking output varies from one
model to the next, which is what `SUMMARIZER_THINKING_MODE` and
`SUMMARIZER_TOOL_CHOICE_MODE` are for. When a run
fails and the log shows `stop_reason=max_tokens` together with
`content_types=thinking`, the model used the whole output budget thinking and
never reached the tool call. Set `SUMMARIZER_THINKING_MODE=disabled` before
raising `MAX_OUTPUT_TOKENS`: increasing the token limit may only give the model
more tokens for reasoning, without producing a tool call.

### When the endpoint returns no tool call

`summarization failed: Model returned no build_report tool call` means the
request was accepted and the answer carried no `tool_use` block. Change one
setting per run, so that the run which succeeds says which setting did it, and
read the `api response:` line the summarizer logs for `stop_reason` and
`content_types`. `--verbose` additionally dumps the whole response body.

1. `SUMMARIZER_TOOL_CHOICE_MODE=any` — the endpoint may drop a named
   `tool_choice` and still honour a demand for some tool. `build_report` is the
   only tool offered, so this reaches the same place.
2. `SUMMARIZER_TOOL_CHOICE_MODE=auto` — leaves the choice to the model. The
   system prompt already tells it to call `build_report`, but nothing forces it.
3. `SUMMARIZER_THINKING_MODE=disabled` — for `content_types=thinking` with
   `stop_reason=max_tokens`.
4. `SUMMARIZER_TEXT_JSON_FALLBACK=enabled` — only once a raw response has shown
   the endpoint answering with the right JSON as text. The report is then read
   from a text block that parses into an object with a `topics` list. Anything
   else is still refused, and the run logs a warning naming this setting.
5. `SUMMARIZER_BACKEND=openai-compatible` — when the Anthropic-compatible route
   stays unreliable, below.

`SUMMARIZER_MAX_RETRIES=0` makes each attempt cost exactly one request, which
matters when the endpoint bills per request and two settings are being compared.

### OpenAI-compatible endpoints

`SUMMARIZER_BACKEND=openai-compatible` sends the same prompt and the same tool
schema to an OpenAI-compatible Chat Completions API, reading the answer from
`tool_calls[].function.arguments`. It is a second explicit path rather than a
fallback: both backends validate the parsed arguments identically, so a report
does not differ by the route it took.

This backend offers `build_report` as the only tool and sends
`tool_choice="required"` rather than naming that function explicitly. Since
`build_report` is the only tool available, requiring a tool call still means
requiring a `build_report` call. No provider, model or URL is inspected to
choose between a required and a named tool choice.

```env
SUMMARIZER_BACKEND=openai-compatible
SUMMARIZER_API_KEY=<UUID>:<secret>
SUMMARIZER_BASE_URL=https://api.ai.sakura.ad.jp/v1
SUMMARIZER_MODEL=<model-name>
```

`SUMMARIZER_BASE_URL` carries the version path on this backend, which the
`anthropic-compatible` one does not expect: switching between the two means
rewriting that line as well as `SUMMARIZER_BACKEND`. Unlike
`anthropic-compatible`, an empty `SUMMARIZER_BASE_URL` is not accepted here:
`cli.py run` refuses to start before collecting anything rather than let the
OpenAI SDK fall back on its own default endpoint, so the request destination is
always one this configuration chose explicitly. This backend needs the `openai`
package, which is deliberately absent from `requirements.txt` so that the
default installation does not include an API client used only by this optional
backend:

```sh
pip install openai
```

### Kimi K3

Kimi K3 is used over this same `openai-compatible` backend. No
Kimi-specific backend is added for it:

```env
SUMMARIZER_BACKEND=openai-compatible
SUMMARIZER_API_KEY=<Kimi API key>
SUMMARIZER_BASE_URL=https://api.moonshot.ai/v1
SUMMARIZER_MODEL=kimi-k3
```

The base URL is `https://api.moonshot.ai/v1` and the model is
`kimi-k3`. This backend still needs the `openai` package described
above. Run `pip install openai` if it is not already installed.
`ai-digest` sends Kimi K3 the same `build_report` function tool, the
same prompt and the same validation as any other `openai-compatible`
endpoint. None of these are changed for Kimi K3. If a response does not
satisfy the existing tool-call contract, the run fails rather than
falling back to another provider or backend. Kimi K3 uses thinking by
default and its response may carry a `reasoning_content` field
alongside the tool call. `ai-digest` reads only the final tool-call
arguments, and this configuration adds no Kimi-specific setting to
control, display, store or log that thinking output.

Kimi K3's thinking mode is not compatible with a named function tool
choice, so a request naming `build_report` explicitly is refused. The
`openai-compatible` backend instead sends `tool_choice="required"` for
every endpoint, and since `build_report` is the only tool it offers,
that still requires a `build_report` call from Kimi K3. No Kimi-specific
backend, setting or fallback exists for this.

### Renamed settings

The endpoint settings used to be spelled `ANTHROPIC_*` and `OPENAI_*`, one set
per backend. Both prefixes named a vendor for something that is a wire protocol:
an `anthropic-compatible` endpoint is regularly neither Anthropic nor operated
by it, and `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_BASE_URL`
are also the names the Anthropic SDK and other tools read from the environment
on their own, so a value exported for one of those decided where a digest was
sent. Only one endpoint is used at a time, so there is now one set of settings
for whichever is configured.

| Old | New |
|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | `SUMMARIZER_API_KEY` |
| `ANTHROPIC_AUTH_TOKEN` | `SUMMARIZER_AUTH_TOKEN` |
| `ANTHROPIC_BASE_URL`, `OPENAI_BASE_URL` | `SUMMARIZER_BASE_URL` |
| `ANTHROPIC_MODEL`, `OPENAI_MODEL` | `SUMMARIZER_MODEL` |
| `ANTHROPIC_MAX_RETRIES` | `SUMMARIZER_MAX_RETRIES` |
| `ANTHROPIC_THINKING_MODE` | `SUMMARIZER_THINKING_MODE` |
| `ANTHROPIC_TOOL_CHOICE_MODE` | `SUMMARIZER_TOOL_CHOICE_MODE` |
| `ANTHROPIC_TEXT_JSON_FALLBACK` | `SUMMARIZER_TEXT_JSON_FALLBACK` |
| `SUMMARIZER_BACKEND=claude` | `SUMMARIZER_BACKEND=anthropic-compatible` |
| `SUMMARIZER_BACKEND=openai` | `SUMMARIZER_BACKEND=openai-compatible` |

An old name is refused rather than read, and the message names its replacement:

```
ANTHROPIC_API_KEY is no longer read by ai-digest. Use SUMMARIZER_API_KEY.
```

Presence is what is refused, not the value: an exported but empty
`ANTHROPIC_BASE_URL` still says the host was set up for the old names. Unset it,
in `.env` and in whatever exported it — a systemd unit, a cron environment, a
shell profile — rather than blanking it. The check runs when endpoint settings
are resolved: `cli.py run` therefore refuses the stale name, while the viewer,
`list`, `render` and `demo` ignore it because their scoped loaders do not
resolve endpoint settings. The compatibility `load_config()` retains the same
refusal for tests and callers that deliberately resolve the full configuration.
The command line options moved the same way: `--anthropic-model` and
`--openai-model` are now `--summarizer-model`.

### Timeouts

Two timeout settings govern outgoing requests,
and they measure different things:

| Setting | Default | Bounds |
|---|---|---|
| `HTTP_TIMEOUT` | 60s | One collector or scraper request: an arXiv page, a feed, an article, an image |
| `SUMMARIZER_TIMEOUT` | 180s | SDK HTTP timeout for each summarization attempt, not a total wall-clock deadline |

`HTTP_TIMEOUT` is a hard wall-clock deadline for the whole fetch, DNS
resolution included, not a per-socket-operation allowance that a slow trickle
of bytes could otherwise stretch past its budget.

The summarization request is the longer of the two because it is not streamed:
the client waits until the last token of the answer exists, so what is being
waited for is the writing rather than the network. A day's worth of entries
condensed into `MAX_TOPICS` topics is the same work whether the feeds were busy
or quiet, and raising `MAX_OUTPUT_TOKENS` lengthens it.

`SUMMARIZER_TIMEOUT` is the SDK HTTP timeout setting for each summarization
attempt, not a hard wall-clock deadline for a complete attempt. Its read
timeout limits the wait for each incoming chunk, so an intermittently
responding server can keep an attempt running longer than that setting.
`SUMMARIZER_MAX_RETRIES` is the number of retries after the initial attempt.
`0` disables retries. At most `SUMMARIZER_MAX_RETRIES + 1` attempts are made.
`SUMMARIZER_TIMEOUT * (SUMMARIZER_MAX_RETRIES + 1)` is the sum of the nominal
timeout settings for that maximum number of attempts, not a guaranteed lower
or upper bound on elapsed time. Attempts can finish early, and SDK backoff,
jitter or server-requested delays such as `Retry-After` add waiting time.
Other stages of the run take time too. A cron interval longer than this
expression does not guarantee that the previous run has finished, so do not
rely on the interval alone to prevent overlapping runs. `HTTP_TIMEOUT` and
`SUMMARIZER_TIMEOUT` must be positive. `SUMMARIZER_MAX_RETRIES` must be zero
or greater. `cli.py run` validates these settings before collection.

### Japanese font

`AI_DIGEST_FONT_PATH` and `--font-path` name the font used by the image
generators, and the two modes this setting has do not blend into each other:

- **Unset or blank** (whitespace only counts as blank) asks for automatic
  detection. These locations are probed in order, and the first one Pillow can
  actually load as a font wins, skipping over one that is missing, a directory,
  or unloadable:

  ```
  /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc
  /usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf
  /usr/share/fonts/truetype/fonts-japanese-gothic.ttf
  /usr/share/fonts/truetype/vlgothic/VL-Gothic-Regular.ttf
  ```

When none of them is usable, the batch logs a warning once and keeps running
with the Pillow bitmap font. The HTML report stays correct, but the images lose
their text.

- **A nonblank value is an explicit request for exactly that path.** It must be
  a font Pillow can load, or the command fails rather than silently trying
  another candidate or falling back to the bitmap font:
  `AI_DIGEST_FONT_PATH=/does/not/exist.ttf` is a configuration error (exit `1`),
  and `--font-path /does/not/exist.ttf` is refused by the parser (exit `2`), in
  both cases before anything is collected or generated.

## Standalone use, no API key

Set `SUMMARIZER_BACKEND=plain` to run the whole pipeline without a credential of
any kind:

```sh
[ -f .env ] || cp .env.example .env
sed 's/^SUMMARIZER_BACKEND=.*/SUMMARIZER_BACKEND=plain/' .env > .env.new && mv .env.new .env
python cli.py run
```

The copy is guarded because step 4 already created `.env`, and an unconditional
`cp` here would overwrite the key configured there. `.env.example` already
defines `SUMMARIZER_BACKEND=anthropic-compatible`, so rewrite that line rather
than appending a second one: a file carrying the same key twice states two
different intentions, and which one wins is a property of the parser rather than
of the configuration. The command above is plain POSIX `sed` writing to a new
file, because in-place editing is spelled `sed -i` on GNU and `sed -i ''` on BSD
and macOS.

For a single run, setting the variable in the environment needs no edit at all,
since exported variables take precedence over `.env`:

```sh
SUMMARIZER_BACKEND=plain python cli.py run
```

In this mode:

- No summarization API is called, and `SUMMARIZER_API_KEY` can stay unset.
- Each collected entry becomes its own topic, newest first. There is no
  cross-entry clustering and no translation, so titles and bullets stay in
  whatever language the source published them in (English for most feeds,
  English abstracts for arXiv). The `category` label is taken from the entry's
  origin (the arXiv category or the feed title) instead of being chosen freely
  by a model.
- Topic illustrations are unaffected: image scraping and the Pillow fallback
  cards already run without a key. Without `--no-images`, a run still requests
  each source page and its image over HTTPS. Add `--no-images` to stop that
  scraping and only draw local cards, for a run that touches nothing but arXiv
  and the configured feeds.

This trades the quality of the Japanese summary and the topic grouping for zero
setup beyond `pip install -r requirements.txt`. Switch back to
`SUMMARIZER_BACKEND=anthropic-compatible` (or unset it, since that is the
default) whenever an API key becomes available again. Both backends write the
same `report.json` shape, and `cli.py render` works on reports produced by
either one.

## Usage

### Generate today's report

```sh
python cli.py run
```

The command collects the last 24 hours, summarizes them, writes
`data/reports/<today>/` — today in the host's local time zone, the day cron
actually ran it on, not UTC's — and exits with status 1 when nothing usable
could be produced, which makes failures visible in the batch's log output.

#### "no entry collected"

The error names the cause, so a quiet day and a broken network never look alike.
Every source that answered normally but had nothing recent to offer:

```
[INFO] ai_digest.collectors.arxiv: collected 0 arXiv papers from 5 of 5 categories (300 papers offered, look back 24 hours)
[INFO] ai_digest.collectors.news_rss: collected 0 news articles from 7 of 7 feeds (140 articles offered, look back 24 hours)
[ERROR] ai_digest.cli: no entry collected: 12 of 12 sources answered and offered 440 items, none of them published within the last 24 hours. Raise --lookback-hours or LOOKBACK_HOURS, or review ARXIV_CATEGORIES and NEWS_FEED_URLS.
```

Nothing reachable at all:

```
[WARN] ai_digest.collectors.arxiv: arXiv request failed for cs.AI: HTTPSConnectionPool(host='export.arxiv.org', port=443): Max retries exceeded
[ERROR] ai_digest.cli: no entry collected: all 12 sources failed, so nothing was read at all. Check the network connection, the proxy settings and the configured URLs (arXiv cs.AI: ...).
```

An empty window is expected, not a bug, and it is unrelated to
`SUMMARIZER_BACKEND`, since collection happens before summarization runs. Two
causes are common:

- **arXiv does not announce papers on weekends.** Friday through Sunday
  submissions are all announced on Monday, so `cli.py run` on a Saturday or
  Sunday routinely collects 0 arXiv papers.
- **The configured news feeds do not publish every day.** The configured feeds
  may go a day or more without new posts.

When only some sources fail, the run continues with the rest and logs a
`[WARN] ... continuing with N of M sources` line, so a single broken feed
neither hides the report nor passes unnoticed.

To work around a quiet day:

```sh
python cli.py run --lookback-hours 72   # widen the window instead of waiting
```

### Useful variants

```sh
python cli.py demo                    # build the bundled sample, no key needed
python cli.py run --date 2026-12-02 --lookback-hours 24   # collect a past day again
python cli.py run --no-images         # skip scraping, generate every card
python cli.py run --verbose           # debug level logging
python cli.py render 2026-07-25       # rebuild HTML and PNG from stored JSON
python cli.py list                    # print the stored report dates
python cli.py prune                   # list reports older than 90 days
python cli.py clean                   # list directories with invalid date names
```

`render` never calls the API, so it is the cheap way to try a layout change on
an existing report. A stored report holding more than six topics is refused as
corrupt: `render` exits with status `1` and leaves the report as it was, and the
viewer returns HTTP 404 for it. A topic image that does not resolve to a file
inside the report directory is left out of the page, while the rest of the topic
is kept.

`--date` and `render`'s `DATE` argument must name a real calendar date, not
merely a `YYYY-MM-DD`-shaped string: `--date 2026-02-31` is refused by the
parser with exit status `2`, before anything is collected or an API request is
made. Only the ASCII digits `0` to `9` are accepted, so a date written with
full width digits is refused as well. `run --date` also refuses a date after
today on the host's calendar the same way, since that day has not happened
yet. `demo --date` and `render DATE` accept any real date.

### Collecting a past date again

`run --date` names the date a report is filed under and also the period it
collects. The host's own calendar decides which of the three cases applies, in
the host's local time zone:

| `--date` | Report date | Window | End |
|---|---|---|---|
| left out | today | the `LOOKBACK_HOURS` up to the start of the run | included |
| today | today | the same as leaving it out | included |
| a past date | that date | the `LOOKBACK_HOURS` up to the midnight after that date | excluded |
| a future date | none | refused with exit status `2` | |

So a day whose run failed, because the network or a source was down past
midnight, can be collected again once the cause is fixed:

```sh
python cli.py run --date 2026-12-02 --lookback-hours 24
```

On a host in Japan this collects what was published from 2026-12-02 00:00 up
to, but not including, 2026-12-03 00:00 JST, which is 2026-12-01 15:00 to
2026-12-02 15:00 UTC, and replaces `data/reports/2026-12-02/` as a whole once
the new report is complete. `--lookback-hours 48` reaches back to 2026-12-01
00:00 JST instead. The window is a number of real hours, and the midnight is the
one the host's time zone has on that date, so a date with a daylight saving
change is handled with the offset in effect then: when midnight occurs twice
the earlier one ends the window, and when a change skips it the first instant
after the change does. A date the host's calendar skipped, or a window that
cannot be represented, is refused before anything is collected. An unattended
run without `--date` works exactly as before: its window ends at the moment it
started.

This is an incompatible change to `run --date`, which used to file the report
under the given date while still collecting the hours before the run. It
collects the day again. It does not reproduce the report the original run
would have written:

- A feed lists only what its publisher still keeps, so an article that has
  dropped off a feed cannot be collected any more, and one whose metadata has
  changed is read as it is now.
- arXiv is searched by the submission time of the window, but still returns at
  most `ARXIV_MAX_RESULTS` papers per category, without paging.
- The model answers anew, and `generated_at` records when the report was
  actually built, not the date it is filed under.

`report.json` records the window as `stats.collection_start` and
`stats.collection_end`, UTC with the precision collected, and the HTML, the
viewer and the summary image show it in UTC when the recorded window is valid.
Without a valid UTC window, the summary image shows a valid recorded length,
or the configured length for an older report without `lookback_hours`. An
invalid recorded length is shown as unknown, not as a demo or a configured
length. A demo is identified by its model. The HTML and viewer omit the UTC
period line when it cannot be established, and the stored statistics stay as
they are. A past report is still not reproducible, so the archive still needs
its backup.

### Pruning old reports

The archive grows by one directory a day. `prune` removes old reports when you
run it, and never on its own:

```sh
python cli.py prune                                              # list what would be deleted
python cli.py prune --apply                                      # delete it
python cli.py prune --keep-days 180 --apply                      # keep 180 days instead of 90
python cli.py prune --keep-days 180 --data-dir /path/to/reports  # another archive
```

`--keep-days N` keeps the most recent `N` calendar days, today included, and
defaults to `90`. Days are counted on the host's local calendar, read once
when the command starts: a report dated `d` is old when today less `d` is at
least `N` days. With the default on 2026-12-02, 2026-09-03 and earlier are old
and 2026-09-04 onwards is kept. With `--keep-days 1` only yesterday and earlier
are old. A date after today is always kept. The file times, `generated_at` and
the collection window of a report play no part, and neither do gaps between
stored dates. `--keep-days` must be a positive whole number. `0`, a negative
number or anything else is refused with exit status `2`. A number too large for
any date simply keeps everything.

Without `--apply` the command prints the archive, the days kept and the old
reports, oldest first, with their number, and changes nothing. With `--apply`
it deletes the date directory of each, with everything in it, prints each
date it deleted and the total, and exits `0`, as it does when nothing is old.
`--data-dir` and `--verbose` work as for every other command.

Only a real date directory directly under `DATA_DIR`, holding a `report.json`
that is a regular file the viewer can read, counts as a report. A corrupt or
mismatched report, a staging or backup directory, `.gitkeep`, a file, a symbolic
link, a directory whose `report.json` is a link, and any date directory that is
itself a mount point or contains a mount point are left alone. This includes
bind mounts on the same filesystem and mounted files. An archive on a mounted
volume remains usable: only mounts at or below a date directory exclude it.
Prune reads Linux `/proc/self/mountinfo` to establish that boundary.

An archive that does not exist, is not a directory or cannot be read, an
unknown mount state (including unreadable or malformed mountinfo), and a
deletion that fails are logged as errors and end the command with exit status
`1`. A mount found at or below a candidate during its recheck refuses that
removal before deletion starts. Deletion stops at the first failure and says
which reports were already deleted. A candidate that no longer qualifies as a
removable report at its recheck is refused. The recheck tests eligibility, not
whether the report is the same generation or has the same contents as when it
was listed. The directory that failed may be partly deleted, and nothing
deleted is restored.

Deletion cannot be undone, and collecting a date again does not bring its report
back, so back up what must be kept first.
Do not run `prune` while `run`, `demo`, `render`, `clean` or another `prune`
writes to the same archive: nothing locks against it. Keep the archive's mount
layout unchanged throughout the command, from preview or candidate selection
through removal. Prune does not lock the mount namespace.
The viewer remains available during pruning. It responds to requests for a
deleted date in the same way as requests for a date that has never been stored.
`prune` calls no API, makes no network request and needs no setting other than
`DATA_DIR`.

### Cleaning invalid date directories

Use `clean` to remove directories whose names are not real calendar dates in
ASCII `YYYY-MM-DD` form. This is independent of the age-based `prune` command:

```sh
python cli.py clean
python cli.py clean --apply
python cli.py clean --data-dir /path/to/reports
```

Without `--apply`, the command prints the archive's real path, the candidate
count and the names in sorted order, and changes nothing. With `--apply`, it
selects all candidates before removing any, checks each again just before
removal, removes the entire directory, and prints each removal and the total.
Only real directories directly under `DATA_DIR` are candidates. Every valid
date name is kept, including past and future dates, even if its report is
missing or corrupt. The presence or contents of `report.json` do not affect
selection. The command keeps files, symbolic links and directories beginning
with `.ai-digest-staging-` or `.ai-digest-backup-`. A mount at or anywhere below
a candidate excludes it, including bind mounts and mounted files. Links
inside a removed directory are removed as links, without following them.
Mount checks use Linux `/proc/self/mountinfo`, as for `prune`.

Use this command only on an archive dedicated to ai-digest. Other non-date
directories, including a manually created `backup` or `work` directory, are
eligible for removal.
The filesystem root is refused, including a bind mount of it. The archive path
is resolved through the filesystem before cleanup, preserving parent segments
after symbolic links. An unresolved path is refused.
Names containing control characters are escaped in the printed output. Review
the preview and back up what must be kept before requesting removal.

An empty selection, a preview and a complete removal exit `0`. An unreadable
archive, an unknown mount state, an entry inspection error or a failed or
refused removal exits `1`. Removal stops at the first failure, reports what
was removed and what was not attempted, and does not restore or retry anything.
A failed removal may leave a partly removed directory. `--keep-days` is not
an option of `clean` and is refused with exit `2`.

`clean` reads only `DATA_DIR`, calls no API and makes no network request. Do
not run it alongside `run`, `demo`, `render`, `prune` or another `clean` that
writes to the same archive, and keep the archive and mount layout unchanged
throughout the command. The viewer can continue serving. The command is
manual and is never run by the pipeline or on a schedule.

### Overriding a setting for one run

Every setting listed under [Configuration](#configuration), except the
credentials and `PORT`, can be given as an option named after its variable,
which wins over the environment and `.env` for that invocation only:

```sh
python cli.py run --lookback-hours 72 --max-topics 4
python cli.py run --summarizer-backend plain --no-images
python cli.py run --summarizer-model claude-opus-4-1 --max-output-tokens 8000
python cli.py render 2026-07-25 --font-path /usr/share/fonts/truetype/vlgothic/VL-Gothic-Regular.ttf
python cli.py list --data-dir /srv/ai-digest/reports
```

Which options a subcommand takes follows from what it does: `--data-dir` is
accepted everywhere, the collection and summarization settings by `run`, and
`--font-path` by the three subcommands that draw images. `cli.py run --help`
lists them with the variable each one replaces, and a run that overrides
anything logs what it replaced, so the log of a report says how it was produced.

`SUMMARIZER_API_KEY` and `SUMMARIZER_AUTH_TOKEN` deliberately have no option: a
command line is readable by every user of the host, through `ps`, so a
credential stays in the environment or in `.env`.

Values are validated by the parser, which refuses a look back window of `0`,
a window outside the representable UTC datetime range, a `run --date` after
today, or a model name given to `--summarizer-backend`, and exits with status 2
without collecting anything.
A valid option is not affected by an invalid value of the same setting in the
environment or `.env`. The other settings of the subcommand are still
validated, and an invalid one ends the run with exit status 1.

### Browse the reports

```sh
python app.py
```

Then open `http://127.0.0.1:3000/`. `app.py` binds `127.0.0.1` and reads
`PORT`, so the development server answers only on that address. The Debian
systemd example runs gunicorn on `127.0.0.1` too, behind nginx, while the
Heroku `Procfile` runs gunicorn bound to `0.0.0.0:$PORT` so Heroku's router
can reach it. The routes are:

| Route | Content |
|---|---|
| `/` | List of the stored report dates |
| `/reports/<date>` | Report of one day |
| `/reports/<date>/image` | Composite summary PNG of that day. Answered with 404 unless `summary.png` is a file inside that report directory |
| `/reports/<date>/assets/<file>` | One file from that report directory. Report pages use it for topic illustrations |
| `/healthz` | Plain text liveness response |

### Output of one run

```
data/reports/2026-07-25/
├── report.json     topics, sources and run statistics
├── summary.png     composite image of the whole day
├── index.html      standalone HTML copy of the report
├── style.css       stylesheet of the standalone copy
├── topic-1.png     illustration of the first topic
└── ...
```

`index.html` is self contained, so a day can also be published by copying its
directory to any static web server.

## When something fails

The batch reports a failure and exits with a status. An arXiv category that
returns HTTP 429 is retried up to twice, after 30 and 60 seconds. Other
collector failures are not retried. No half written report is left in the
archive. The viewer keeps serving what is already stored, because it never
depends on a run having succeeded.

### Exit codes of `cli.py`

| Code | Meaning |
|---|---|
| `0` | The command completed. `--help` and `--version` also end here |
| `1` | The command failed: nothing was collected, no topic could be built, a credential is missing, a configuration value is unsupported by the selected backend, or `prune` or `clean` could not read the archive or remove a directory |
| `2` | The command line itself was rejected by the parser, for example a count that is not a positive whole number, or a `run --date` after today. Nothing was collected and no request was made |

`deploy/ai-digest.cron` redirects both stdout and stderr into
`/var/log/ai-digest/run.log`, which turns these into the only monitoring the
batch needs. The log lines say which of these it was. The exit status itself
is not written to that file, only acted on by cron and by whatever ran the
command.

### What a failure says

Every failure names its cause at `ERROR` level and ends the run:

| Log line | Usually means |
|---|---|
| `SUMMARIZER_BACKEND is 'X'. It must be one of ...` | A typo in a setting. The run stops before collecting, so no request is made |
| `SUMMARIZER_BACKEND is 'claude', which named a vendor ...` | A value from before the rename. The message names its replacement, see [Renamed settings](#renamed-settings) |
| `ANTHROPIC_API_KEY is no longer read by ai-digest. Use SUMMARIZER_API_KEY.` | A setting from before the rename is still exported. See [Renamed settings](#renamed-settings) |
| `MAX_OUTPUT_TOKENS is 0. It must be a positive number.` | Same, for the output budget. `SUMMARIZER_TIMEOUT` is refused the same way |
| `SUMMARIZER_API_KEY or SUMMARIZER_AUTH_TOKEN is required.` | No credential is configured, and `SUMMARIZER_BACKEND` is not `plain` |
| `no entry collected: ...` | The window held nothing, or the sources could not be reached. The message distinguishes the two. See ["no entry collected"](#no-entry-collected) |
| `summarization failed: ...` | The request was made and produced no report. The `api response:` line logged beside it says what came back |
| `Model returned no build_report tool call` | The endpoint answered without calling the tool. See [When the endpoint returns no tool call](#when-the-endpoint-returns-no-tool-call) |
| `... so the report is truncated. Lower MAX_TOPICS or raise MAX_OUTPUT_TOKENS.` | The answer was cut off mid-object. A truncated report is refused rather than published in part |
| `the model returned no usable topic` | The response was received, but no usable topic remained after validation. `--verbose` dumps the whole response body |
| `no stored report for DATE` | `render` was given a date for which no report is stored |

A degraded source produces a `WARNING`, not a failed run. An unreachable feed,
a page that cannot be scraped, and a refused image each allow the run to
continue through the existing fallback behavior. For example,
`continuing with 11 of 12 sources. A total of 1 failed (...).` describes a run
that still wrote a report.

The viewer returns `404` for an unknown route, an invalid date, or a date
with no stored report. These cases deliberately have the same response,
because unauthenticated requests do not need to distinguish whether a
report exists.

### The shape of a log line

Both entry points configure logging once, to standard error, with the same
format:

```text
%(asctime)s [%(levelname)s] %(name)s: %(message)s
```

Python's `WARNING` level is displayed as `WARN`. The labels a run normally
shows are `[INFO]`, `[WARN]` and `[ERROR]`, and `--verbose` adds `[DEBUG]`.

A failure reproduced manually therefore has the same log format as a
scheduled run.

```text
2026-08-05 06:30:14,882 [INFO] ai_digest.collectors.arxiv: collected 24 arXiv papers from 3 of 3 categories (150 papers offered, look back 24 hours)
2026-08-05 06:30:52,410 [INFO] ai_digest.analyzer.summarizer: api response: id=msg_01 model=claude-sonnet-4-5 stop_reason=tool_use content_types=tool_use input_tokens=8123 output_tokens=2044
2026-08-05 06:30:52,415 [INFO] ai_digest.analyzer.summarizer: summarized 41 entries into 6 topics
```

The `api response:` line is the one to read when a run fails: `stop_reason` and
`content_types` say whether the model called the tool, wrote text instead, or
used the available output tokens for reasoning. The response body itself is
logged at `DEBUG` only, which `--verbose` turns on, because it runs into
thousands of tokens and would swamp the log file.

No credential appears at any level. A missing key is reported as missing, never
quoted, and neither the key nor the token is included in a message that names a
setting. The run's log output redacts the resolved endpoint credentials, even
when an API response or an SDK error echoes them. The response body remains
available at `DEBUG`, with the credentials redacted. A report containing a
recognized form of the configured endpoint credential is refused before
publication. The diagnostic does not quote the credential, and an existing
report for that date remains unchanged.

## Tests

The suite lives in `tests/` and uses `unittest` from the standard library, so
there is nothing to install beyond `requirements.txt`. Every test stubs the
network and the API clients: no outbound access, no API key and no `.env` are
needed, and nothing under `data/` is touched.

Run everything at once, from the repository root, with the virtual environment
active:

```sh
python -m unittest discover -s tests
```

The command discovers every `tests/test_*.py` and reports one summary for all of
them. It exits with status 0 only when all tests pass, which is what a cron job
or a CI step should check.

The repository root must be the working directory, because the tests import the
top level modules (`config`, `cli`, `ai_digest`) from there. Running a file
directly as `python tests/test_config.py` fails with `ModuleNotFoundError`,
since then only `tests/` is added to the import path. Always go through
`python -m unittest`.

Narrower selections use the same runner:

```sh
python -m unittest discover -s tests -v                          # name every test as it runs
python -m unittest tests.test_config                             # one module
python -m unittest tests.test_config.SummarizerBackendTest       # one class
python -m unittest tests.test_config.SummarizerBackendTest.test_accepts_plain
python -m unittest discover -s tests -p "test_c*.py"             # modules matching a pattern
```

| Module | Subject |
|---|---|
| `test_config.py` | environment driven settings and backend validation |
| `test_config_scope.py` | scoped configuration loading per execution path |
| `test_cli_options.py` | the command line overrides: one setting replaced at a time, list splitting, the absolute data directory, that every overridable name is a real field, that no credential has an option, and the values the parser refuses |
| `test_cli_run.py` | run preflight refusing invalid effective settings before collection, and the report date and window `run --date` selects |
| `test_collectors.py` | arXiv and RSS collection, look back window and the window a caller fixes, the arXiv submission date search of a past date, partial source failures |
| `test_dedup.py` | title normalization and duplicate removal |
| `test_transport.py` | the shared HTTPS-only request target and its redirect boundary |
| `test_storage.py` | report persistence, corrupt report handling, date validation, path traversal refusal, the reports prune may select and remove, and invalid date directory selection and removal |
| `test_report_publication.py` | staged publication and failure-atomic report replacement across run, demo and render, and a past date collected again end to end |
| `test_prune_command.py` | Tests cover prune options, the calendar boundary, preview and deletion, protected entries, links and mount points, archive and deletion failures, the setting scope, and an offline run with demo, list and the viewer. They also cover clean's independent options, selection, safety checks, preview and removal. |
| `test_urls.py` | accepted URL schemes and neutralization of unsafe stored links |
| `test_plain.py` | API free mechanical summarizer |
| `test_anthropic_compat.py` | Claude tool use call and its response parsing |
| `test_openai_compat.py` | OpenAI compatible tool call path |
| `test_tool_choice_and_fallback.py` | `SUMMARIZER_TOOL_CHOICE_MODE` and the fallback chain |
| `test_output_budget.py` | output token budget and truncated answers |
| `test_request_timeout.py` | the summarization timeout: its default, its refusal of a non-positive value, and that it reaches both SDKs |
| `test_resolver.py` | ar5iv figure and Open Graph scraping |
| `test_fallback.py` | line breaking of the fallback card: the configured width, an explicit break, the cap on the lines a card gets, and the ellipsis marking what was dropped |
| `test_compose_image.py` | the legend of the composite daily image: the order it keeps, the entries a narrow row drops, and the cap on how many it lists |
| `test_render_command.py` | the window a rebuilt image and page announce, read from the statistics the run stored rather than from the current configuration |
| `test_demo.py` | bundled demo report build |

A passing suite says nothing about the feeds or the API being reachable. Those
are exercised only by an actual `python cli.py run`.

## Deployment

### VPS

The viewer runs under gunicorn and systemd. The batch runs from cron. The two
share nothing but `DATA_DIR`, which is what keeps yesterday's report on the site
while a batch fails. The example unit sets the viewer's `DATA_DIR` and `PORT`
directly rather than sourcing the batch's `.env`, so its credential is never
part of the viewer's environment. gunicorn listens on `127.0.0.1` only, and
nginx provides HTTPS and access control.

[doc/DEPLOYMENT.md](doc/DEPLOYMENT.md) gives the complete Debian procedure:
installation, TLS, reader restrictions, the API compatibility settings, the
request budget, and the routine operations — key rotation, log rotation,
backing up the archive and rolling back.

[deploy/](deploy) holds the matching examples:

| File | Purpose |
|---|---|
| `ai-digest.service` | systemd unit for the viewer |
| `ai-digest.conf` | nginx server block, with TLS and the commented access restrictions |
| `ai-digest.cron` | crontab for the daily batch |

The archive is the one thing that cannot be rebuilt: a report is not
reproducible after the fact, because the feeds have moved on and the model would
answer differently. Back up `DATA_DIR`.

### Heroku

`Procfile` and `.python-version` are provided, so a deploy needs only the API key:

```sh
heroku create
heroku config:set SUMMARIZER_API_KEY=sk-ant-...
git push heroku master
```

The dyno file system is ephemeral. Reports written by a one off dyno disappear
on the next restart or deploy, and Heroku alone therefore cannot host the daily
archive. Treat a Heroku deployment as a demonstration of the viewer and run the
real pipeline on a VPS or locally, where `DATA_DIR` is persistent.

## Repository Structure

```
.
├── app.py                          Flask viewer
├── cli.py                          daily batch entry point
├── config.py                       environment driven settings
├── requirements.txt
├── Procfile                        Heroku process definition
├── .python-version
├── .env.example
├── .gitignore                      generated reports, .env and Python artifacts
├── .gitattributes                  diff settings for the documents under doc/
├── ai_digest/
│   ├── __init__.py                 Entry and Topic dataclasses, category colors
│   ├── dedup.py                    title similarity based deduplication
│   ├── storage.py                  report persistence and path handling
│   ├── collectors/
│   │   ├── arxiv.py                arXiv Atom API collector
│   │   └── news_rss.py             RSS and Atom collector
│   ├── analyzer/
│   │   ├── summarizer.py           shared API-backed prompt, tool schema and validation
│   │   ├── openai_compat.py        OpenAI compatible tool call
│   │   └── plain.py                API free mechanical summarizer
│   ├── demo/
│   │   ├── __init__.py             bundled demo report
│   │   └── sample_input.json       its entries and build_report payload
│   ├── images/
│   │   ├── resolver.py             ar5iv figure and Open Graph scraping
│   │   └── fallback.py             locally generated topic cards
│   └── render/
│       ├── build.py                static HTML rendering
│       ├── compose_image.py        composite summary PNG
│       ├── templates/              Jinja2 templates
│       └── static/style.css
├── tools/
│   └── capture_screens.py          screenshots of the viewer
├── deploy/
│   ├── ai-digest.service           example systemd unit for the viewer
│   ├── ai-digest.conf              example nginx server block
│   └── ai-digest.cron              example crontab for the batch
├── tests/                          unittest suite, standard library only
├── data/reports/                   generated reports, not tracked
└── doc/
    ├── REQUIREMENTS.md             what the system is required to do, and why
    ├── BASIC_DESIGN.md             how those requirements are met
    ├── DEPLOYMENT.md               Debian and nginx deployment
    ├── DEMO.md                     demo mode and the screenshots
    ├── POLICY.md                   implementation policy
    ├── VERSIONS                    repository version history
    ├── screenshots/                images embedded in this README
    ├── LICENSE.md
    ├── COPYING
    └── COPYING.LESSER
```

`tools/capture_screens.py` is a documentation helper. It is not imported by the
application, and `playwright`, which only that script needs, is deliberately
absent from `requirements.txt` so that neither the batch nor the viewer pulls in
a browser.

`app.py` imports nothing from `ai_digest.collectors` or `ai_digest.analyzer`.
That is what keeps the viewer free of a credential and of outbound access: it
cannot call an API because it does not carry the code that would. It also
resolves its configuration through `config.py`'s `load_viewer_config()`, which
reads only `DATA_DIR` and `PORT`, so a batch credential never becomes part of
the viewer's configuration or its process environment either.

### Adding a collector

`ai_digest/collectors/` holds everything that knows where the material comes
from. Above it, the pipeline works from a list of `Entry` objects and does not
care which source produced them.

1. Write `ai_digest/collectors/<name>.py` exposing
   `collect(..., lookback_hours, timeout, user_agent, window_end,
   end_inclusive) -> CollectionResult`, keeping what was published in the
   window `cli.py` fixes for every collector,
   filling `Entry` with `source_type`, `title`, `url`, `summary`, `published`
   (ISO 8601, UTC) and `origin`.
2. Export it from `ai_digest/collectors/__init__.py`.
3. Call it in `collect_entries()` in `cli.py`, and add its settings to
   `config.py`, to `.env.example` and to the table under
   [Configuration](#configuration).

Two rules are not negotiable, because the whole pipeline rests on them:

- **`collect()` never raises on a network error.** A source that cannot be
  reached contributes nothing, records its failure in the `CollectionResult` and
  lets the run continue. One misbehaving source must not end a run whose other
  sources answered.
- **Every request carries a timeout and the configured User-Agent.** An
  unattended run must not hang until the next one starts, and a host reading its
  own logs is entitled to know who is calling.

Nothing else changes. `dedup.py`, the summarizers, the image resolver and the
renderers are untouched by a new source, which is the point of `Entry`: what a
topic has to look like is not a property of where its material came from.

## The Japanese that stays

The repository is written in English — the code, the comments, the log messages
and the documents. The report is Japanese, because that is what it is for, and
five places carry Japanese as data rather than as text that happens to be
translated:

| Where | Why |
|---|---|
| `ai_digest/analyzer/summarizer.py` | `SYSTEM_PROMPT` and `build_prompt()` ask the model for Japanese titles, bullets and category labels. It is the instruction, so it is written in the language of the answer |
| `ai_digest/render/templates/` | The pages are `lang="ja"`: the viewer shows a Japanese report to a Japanese reader |
| `ai_digest/render/compose_image.py` | The headings, the legend and the disclaimer drawn into the composite image are the image's own text, not the model's, so they are written here |
| `ai_digest/analyzer/plain.py`, `ai_digest/images/fallback.py` | Japanese sentence enders in the sentence splitting pattern, and a Japanese glyph measured to size a line of text. They are load bearing: an English substitute would split the wrong sentences and measure the wrong height |
| `config.py` | One macOS CJK font path among the probed locations |

The screens being Japanese is the difference from a repository whose output is
Japanese but whose interface is not. Here the reader of the site and the reader
of the report are the same person.

## Demo and sample output

### Demo mode

```sh
python cli.py demo
python app.py
```

The demo builds a report from the sample bundled in `ai_digest/demo/`. It
collects nothing and calls no API, so it runs on a fresh clone with neither a
key nor outbound access, and it is the quickest way to see what a finished
report looks like. The result is a normal report under `DATA_DIR` (default
`data/reports/`), which the viewer lists next to the collected ones and marks
with `"model": "demo"` in its statistics.

```sh
python cli.py demo --date 2026-08-01   # file it under another date
python cli.py demo --input mine.json   # use another sample
```

The date defaults to the one recorded in the sample, so repeated runs overwrite
the same directory. To remove the demo, delete its date directory under the
`DATA_DIR` used when it was generated. Confirm that the directory holds the
demo report before deleting it. A custom sample whose recorded date is not a
real calendar date fails the command before anything is generated. [`doc/DEMO.md`](doc/DEMO.md) describes what the
demo replaces and how it differs from a collected report.

This is not the same as `SUMMARIZER_BACKEND=plain`, which still collects from
the network and only skips the API. See
[Standalone use, no API key](#standalone-use-no-api-key).

### Sample output

The composite PNG written for one day. It is drawn with Pillow rather than
screenshotted from the HTML, so the batch needs no headless browser:

![Composite summary image of one day](doc/screenshots/summary.png)

The same day in the Flask viewer, which shows the composite image first and then
one card per topic, each with its category label, its bullet points and its
sources:

![Report page of the viewer](doc/screenshots/report-desktop.png)

The archive index, the entry point of the viewer:

![Archive index of the viewer](doc/screenshots/index-desktop.png)

The checked-in screenshots include a collected report. To generate a comparable
report and browse it without a key or network collection, run:

```sh
python cli.py demo          # build the bundled sample report
python app.py               # browse it at http://127.0.0.1:3000/
```

See [Demo mode](#demo-mode) above and [`doc/DEMO.md`](doc/DEMO.md), which states
exactly which stages the demo replaces and how it differs from a collected
report.

## Primary Branch

This repository uses `master` as its primary branch name.

The name is used solely as a technical identifier, following the long-standing
convention historically used by Git. It does not express or imply any
association with racism, slavery, discrimination, or any political or social
ideology.

## License

This repository is dual licensed under the
[GPL version 3](https://www.gnu.org/licenses/gpl-3.0.html) or the
[LGPL version 3](https://www.gnu.org/licenses/lgpl-3.0.html), at your option.
For full details, please refer to [doc/LICENSE.md](doc/LICENSE.md). See also
[doc/COPYING](doc/COPYING) and [doc/COPYING.LESSER](doc/COPYING.LESSER) for the
complete license texts.
