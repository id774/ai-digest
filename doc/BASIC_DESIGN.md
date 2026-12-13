# Basic design: a daily AI digest

## 1. Purpose

This document states how the requirements in
[`REQUIREMENTS.md`](REQUIREMENTS.md) are met: what the system is composed of,
what each part is responsible for, how one run and one page proceed, and what is
stored between them.

It does not restate why anything is required, and it is not a walkthrough of the
source. Where a procedure is already written down — installing, operating,
diagnosing — it is named rather than copied: [`DEPLOYMENT.md`](DEPLOYMENT.md)
holds the deployment, [`DEMO.md`](DEMO.md) the bundled sample, and
[`POLICY.md`](POLICY.md) the rules a change is judged against. Where this
document and `POLICY.md` describe the same constraint, `POLICY.md` is the one a
change is measured against.

## 2. Design policy

The following decisions shape everything below.

- **Separate batch and viewer, one shared directory.** The batch writes,
  the viewer reads. The viewer cannot call an endpoint because it does not
  import the code that would, which is a stronger guarantee than a rule
  saying it must not.
- **The archive is plain files.** One directory per day, JSON and PNG. Anything
  that can read a file can read the archive.
- **`Entry` and `Topic` are the whole internal interface.** Everything below the
  collectors works from `Entry`, everything above the summarizers works from
  `Topic`. That is what makes a new source a change to one directory.
- **API-backed topic editors return structured responses, and the application
  supplies the source data.** Model-backed answers identify collected input
  items, and the real citation URLs are restored from collected data. The
  `plain` backend keeps the collected title and URL directly and does not ask
  a model for either one.
- **Settings are resolved in `config.py`, and each execution path resolves only
  what it uses.** No module below reads `os.environ`, every batch setting also
  has a command line option, and a setting outside a path's own scope cannot
  stop it.
- **Failure degrades where the material is optional and stops where the
  configuration is wrong.** A source, a scrape and an image each fall back. A
  setting the code has no branch for ends the run before any work is done.

## 3. Composition

The system separates into stages that each own one concern:

```text
   arXiv ─┐
          ├─ collect ─ normalize ─ deduplicate ─ edit into topics ─ verify
   feeds ─┘                                                    citations
                                                                    │
                                                                    v
                                                              illustrate
                                                                    │
                                                                    v
                                                              persist
                                                              ├─ report.json
                                                              ├─ index.html
                                                              ├─ style.css
                                                              └─ *.png
                                                                    │
                                                                    v
                                                                 viewer
```

Mapped onto processes:

```text
             cron (once a day)              systemd
                    |                          |
                    v                          v
                 cli.py                     gunicorn
        the pipeline above, then exit       └─ app.py, read only
                    |                          |     no credential
                    |         DATA_DIR         |
                    +------>  one dir per  <---+
                              day
                            config.py
                one loader per execution path, each
                resolving only the settings it uses
```

Both entry points resolve their configuration through `config.py`, and nothing
else configures either. Each asks for its own scope — the viewer for
`DATA_DIR` and `PORT`, a read-only subcommand for what it draws with, `run`
for the full batch scope — so a setting outside that scope cannot stop it. The
batch is the only writer of `DATA_DIR`, and the viewer opens no file whose
path it did not get from `ai_digest/storage.py`.

## 4. Repository layout

```text
.
├── cli.py                   the daily batch: subcommands, options, the pipeline
├── app.py                   the viewer: routes, read only
├── config.py                every setting, resolved once from the environment
├── requirements.txt         what the batch and the viewer need, and no more
├── .env.example             the settings, with no value that is a credential
├── ai_digest/
│   ├── __init__.py          Entry, Topic, CollectionResult, link guard, colors
│   ├── transport.py         HTTPS-only retrieval and redirect boundary
│   ├── dedup.py             mechanical duplicate removal
│   ├── storage.py           every path computation, and the report format
│   ├── collectors/          where material comes from
│   │   ├── arxiv.py         the arXiv Atom API
│   │   └── news_rss.py      RSS and Atom feeds
│   ├── analyzer/            how material becomes topics
│   │   ├── summarizer.py    the prompt, the tool schema, the validation
│   │   ├── openai_compat.py the OpenAI-compatible wire protocol, reusing the shared analyzer contract
│   │   └── plain.py         no model, no credential
│   ├── images/              one illustration per topic
│   │   ├── resolver.py      taken from the source, best effort
│   │   └── fallback.py      drawn locally, and the shared text helpers
│   ├── render/              what is published
│   │   ├── build.py         standalone HTML
│   │   ├── compose_image.py the daily summary PNG
│   │   ├── templates/       shared by the batch and the viewer
│   │   └── static/style.css
│   └── demo/                a complete report from bundled data
├── tools/capture_screens.py a documentation helper, not part of the app
├── deploy/                  systemd, nginx and cron examples
├── tests/                   unittest, offline, standard library runner
├── data/reports/            the archive, not tracked
└── doc/                     these documents
```

The browser driver used only by documentation capture and the API client used
only by the OpenAI-compatible backend are deliberately absent from
`requirements.txt`. A default installation carries neither optional dependency.

## 5. The common item form

Source specific structure is absorbed inside a collector. Above it, one
structure carries a collected item:

| Field | Holds |
|---|---|
| `source_type` | `paper` or `news` |
| `title` | the original title, usually English |
| `url` | the canonical URL of the item |
| `summary` | the abstract or feed summary, as plain text |
| `published` | the publication timestamp, ISO 8601, UTC |
| `origin` | a readable origin, such as the arXiv category or the feed title |

Nothing above the collectors knows that arXiv answers Atom or that a feed may be
RSS. A topic likewise carries only what a report needs: category, title,
bullets, sources as title and URL pairs, the image file name and where the image
came from. API-backed backends produce Japanese topic text. `plain` preserves
the source language.

`CollectionResult` carries the *outcome* of a collection pass beside its
entries — how many sources were asked, how many failed, how many items they
offered, how many fell outside the window, and one reason line per failure.
That is what lets the batch tell an unreachable network from a quiet weekend
without guessing, and two passes merge into one outcome so the pipeline
sees a single result.

## 6. Collection

arXiv and the news feeds are separate collectors with the same shape and the
same collection rules. The default sources are the five arXiv categories
`cs.AI,cs.LG,cs.CL,cs.CV,cs.CR`, 60 entries each, and seven RSS or Atom feeds
(OpenAI News, Google AI Blog, Hugging Face Blog, Google Research, Apple Machine
Learning Research, Microsoft Research and NVIDIA Developer Blog), all handled by
the existing arXiv and `news_rss` collectors. `config.py` holds these defaults
and resolves any override of them.

- **A collector never raises on a network error.** A source that cannot be read
  contributes nothing, records its reason in the outcome, and lets the run
  continue. One misbehaving source never invalidates the others.
- **Every request carries a timeout and the configured User-Agent.**
  `HTTP_TIMEOUT` bounds the whole fetch, not one socket operation: `https_get()`
  computes a single monotonic deadline before the first request of a hop chain
  and refuses to start the next hop, or to keep reading a response body, once
  it has passed, so a server that answers with one byte per timeout interval
  cannot hold a request open past the configured budget by resetting a
  per-read timer. The remaining budget of each hop is also passed to
  `transport.hard_deadline()`, a `SIGALRM`-based bound around DNS resolution,
  connecting, the TLS handshake and the read alike: `requests`' own `timeout=`
  argument never reaches `socket.getaddrinfo()`, so a name server that never
  answers would otherwise hold a hop open regardless of the budget computed
  for it. A signal delivered mid-syscall interrupts it outright, ending the
  operation there rather than letting it continue in the background past the
  deadline. The interrupt itself raises `FetchTimeoutError` instead of the
  call being silently retried.
- **Every collector request goes through one HTTPS transport boundary.**
  The initial target and each resolved redirect target must be absolute HTTPS.
  A downgrade is refused before the next request is sent. `is_https_url()`
  checks the parsed hostname and port as well as the scheme, so a URL with no
  host or an out-of-range port is refused the same way a plain `http://` one
  is, not treated as HTTPS merely because its scheme says so. Initial request
  targets and redirects containing URL credentials are refused before the
  affected request. Refusal messages do not quote the URL.
- **A response body is read through `transport.read_capped_content()`,**
  streamed and counted as it arrives rather than buffered by
  `response.content` in full, so a response past
  `MAX_COLLECTOR_RESPONSE_BYTES` (8 MiB) is refused as a source-local
  failure instead of being read to exhaustion first. Intermediate redirect
  bodies are closed without being read. The final response remains subject
  to the caller's body size limit.

```text
configured target
    -> HTTPS validation
    -> request without automatic redirects
    -> HTTPS redirect validation
    -> capped read of the response body
    -> response
```

This is a retrieval rule, not the citation rule of section 5's `is_safe_url()`
guard: a published entry link may still be an ordinary absolute `http` or
`https` URL, and rendering it is that guard's responsibility, not
`ai_digest/transport.py`'s.

**arXiv** is collected independently per category, sorted newest first, so the
age filter can stop as soon as older entries appear rather than reading a whole
page of results. Requests are spaced to stay inside the rate the API asks for.
When arXiv returns HTTP 429, the same category is retried up to twice after 30
and 60 seconds. If all three attempts return 429, that category becomes an
ordinary source failure and collection continues with the remaining sources.

**Feeds** are fetched with the HTTP client rather than handed to the parser by
URL, so that the timeout and the User-Agent apply to every source. Markup is
stripped from summaries and their length is capped, because a feed summary is
sometimes the whole article and only its beginning is useful for judging it.
A paper or news article without a nonblank title is skipped without
discarding the other entries from its source. The application does not invent
a title.

Both drop an item whose link is not an ordinary absolute web URL that names a
host, so an unsafe scheme never enters the archive in the first place.
`is_safe_url()` also refuses an empty host, a netloc holding only a port or
user information, and an invalid port. `safe_url()` applies the same test to a
link already stored, so it is shown as no link. An article or paper link
containing URL credentials (userinfo) is not collected or published. A stored
legacy link of that kind renders as no link.

### Time normalization

Parsed publication timestamps are read as **UTC**, which is what the feed parser
returns, and compared against a UTC window derived from the configured one.
The batch fixes the end of the window `E` once, before the first collector
starts, and hands the same `E` and the same inclusion rule to both, so neither
window drifts with the moment its collector happens to start. An ordinary run,
without `--date` or with today's date, ends at the moment the run started and
keeps an entry when `E - LOOKBACK_HOURS <= published <= E`. A past `--date`
ends at the midnight after that date and keeps an entry when
`E - LOOKBACK_HOURS <= published < E`. The start is always inside the window.
An entry dated at or after the end it is denied is counted with the others
outside the window and does not stop the scan of the rest of its source. An
entry whose parsed time a `datetime` cannot represent, such as year 0 or 10000,
is dropped alone with a warning naming no URL: it neither fails its source nor
counts as outside the window. An entry without a usable publication timestamp
is dropped with a warning. It does not fail its source or count as outside the
collection window. The comparison itself never consults the host's
local time zone, so the window is the same number of real hours on every host.
Only where the end of a past date's window lies depends on the host's calendar,
as section 14 describes. A collector called without `E` takes the current UTC
time, as it always did.

arXiv keeps its request for an ordinary run: the bare category, from the first
position, `ARXIV_MAX_RESULTS` papers sorted by submission date in descending
order. For a past date the category is combined with
`submittedDate:[YYYYMMDDHHMM TO YYYYMMDDHHMM]`, which the API reads in whole UTC
minutes: the start is rounded down and the end up, so that rounding only widens
the search and never loses an instant of the window, and the exact window is
applied to what comes back. A response that ignores the range is filtered all
the same. The per-category limit, the absence of paging, the three-second
spacing and the HTTP 429 retries are unchanged, so a busy past day can still
exceed what one request returns. A feed is read in whatever order it lists its
items, so a past date is limited to what the publisher still lists.

The same window travels onward — its start, end and length into the prompt, the
HTML, the summary image and the stored statistics — so the window that was
applied and the window that is announced cannot drift apart.

## 7. Mechanical deduplication

Applied to the merged entries before any model is involved, and before the
candidate selection of section 8.

- **Exact URL match** — the first occurrence is kept.
- **Title similarity** — titles are reduced to a comparison key by NFKC
  normalization, case folding, and dropping everything that is neither a letter
  nor a digit, which absorbs full width and half width forms, case, punctuation
  and runs of whitespace. Two keys are the same story when a sequence match
  ratio reaches **0.85**, or when they are identical.

The first occurrence survives, so **input order decides the winner**: the
pipeline collects papers before news, which makes the paper outrank the
reporting about it.

This is a low cost pre-filter, not a semantic judgement. It removes unmistakable
repetition and leaves everything else to the topic editing stage, which is what
section 10 of the requirements asks for.

## 8. The topic editing interface

Topic editing is one interchangeable stage with a fixed contract:

```text
  input   deduplicated entries, in order of preference
  output  a list of topics
```

Every backend satisfies it, so the illustration, storage and rendering stages
never learn which produced the report. A backend is selected by
`SUMMARIZER_BACKEND`, and exactly one runs per invocation — the backends are
the API-backed routes plus the mechanical `plain` route, never a failover
chain.

| Backend | Editing |
|---|---|
| `anthropic-compatible` | a Messages API tool call — the default |
| `openai-compatible` | a Chat Completions tool call |
| `plain` | mechanical, no model and no credential |

**The `anthropic-compatible` and `openai-compatible` backends share one
candidate selection of at most 60 entries**
made before building the request. The deduplicated entries are split by kind
into papers and news, each keeping the order deduplication left it. The basic
allocation is 45 papers and 15 news articles, taken from the front of each
kind. Places a kind cannot fill are given to the other kind, and when fewer than
60 entries remain all of them are taken. The selection is then laid out papers
first, then news. Because deduplication keeps the paper where a paper and
reporting about it collide, the split does not undo that rule.

That single selected list numbers the candidates in the prompt and is the list
`source_indexes` are resolved against during citation restoration, so a cited
number always names the entry the model was shown. The allocation fixes which
candidates the model can consider at all. It is not a quota on topics, which the
model still ranks by importance up to `MAX_TOPICS`. The mechanical backend
applies no such selection: it takes the most recent of all deduplicated entries
by publication time, up to `MAX_TOPICS`.

## 9. The model backends

`summarizer.py` owns the material shared by the API-backed routes: the system
prompt, the prompt builder, the `build_report` tool schema, and the validation.
The OpenAI-compatible module reuses those shared definitions and translates the
tool definition into the other protocol's function-tool form, reads the answer
from the tool call arguments, and validates identically — so
**a report does not differ by the route it took.** Its SDK is imported inside
the call, because only that backend needs it.

The OpenAI-compatible backend translates `BUILD_REPORT_TOOL` into one function
tool, offers that tool alone, and requires a tool call with
`tool_choice="required"`. Because `build_report` is the only available tool,
requiring a tool preserves the same output contract without selecting a
provider-specific named function choice.

### What the model is asked for

The prompt numbers every candidate and asks for topics in decreasing importance.
The tool schema requires the following fields per topic:

| Field | Asked for |
|---|---|
| `category` | a short Japanese label suited to the day, not from a fixed list |
| `title` | a Japanese headline, within 40 characters |
| `bullets` | 2 to 4 Japanese bullets, each one sentence within 60 characters |
| `source_indexes` | the numbers of the input items it rests on, most important first, up to 3 |

The prompt names the configured window and the configured topic count, because a
prompt announcing a window the request does not carry describes material the
model cannot see. A run names the window by its UTC start and end together with
its length, so a past date is never described as the hours before now.

### Compatibility settings

Endpoints that speak a protocol do not all behave like the vendor that
defined it, so the following compatibility behaviours are named settings
rather than inferred:

| Setting | Shapes |
|---|---|
| `SUMMARIZER_THINKING_MODE` | whether a thinking parameter is sent at all |
| `SUMMARIZER_TOOL_CHOICE_MODE` | whether the tool is named, merely demanded, or left to the model |
| `SUMMARIZER_TEXT_JSON_FALLBACK` | whether a report written as JSON text is read when no tool call came back |

The defaults leave the request unchanged from what the reference implementation
expects. The text fallback stays off until a raw response has shown that an
endpoint really answers that way, and a run that takes it logs a warning naming
the setting that allowed it. The fallback reads only a response that ended
normally: a text block cut off by `max_tokens` is refused even when it happens
to parse, exactly as a `build_report` call cut off there is, because an answer
that reached the budget is not known to be complete.

These three settings are compatibility controls for the `anthropic-compatible`
backend only. The `openai-compatible` backend has no compatibility setting of
its own: it always offers `build_report` as its sole tool and always requires
a tool call, so no provider, model or base URL is inspected to pick a
different request shape.

### The mechanical backend

Each deduplicated entry becomes one topic. Entries are ordered by publication
time, newest first, and taken up to the topic limit. The title is the original,
unchanged. Bullets are the summary split into sentences — on both English and
Japanese terminators — capped at 4 and truncated with an ellipsis beyond 160
characters, falling back to the title when a summary yields nothing. The
category is the entry's origin: the arXiv category for a paper, the feed for an
article.

The difference from the API backends is confined to this stage and nowhere else.

## 10. Validating the answer and restoring citations

The parsed tool arguments produced by the API-backed backends, and the bundled
sample data representing such an answer, pass through one shared validation
function before citation restoration. The mechanical `plain` backend does not
produce tool arguments: it builds `Topic` values directly from collected `Entry`
values, so there is no model-supplied citation to validate or restore.

The answer is untrusted input, so every field is checked by type rather than
repaired: a field of the wrong shape drops the topic it belongs to, or the
whole answer when the payload itself is not an object, instead of being
coerced with `str()` into the type expected. It enforces, in order:

- **the payload must be an object, and its `topics` field a list**. Otherwise
  no topic is produced.
- **Each raw topic must itself be an object**. Anything else is dropped.
- Topics beyond the configured limit are dropped.
- **`title` must be a nonblank string**. Anything else drops the topic.
- **`category` must be a string**. Anything else drops the topic, and a
  blank one becomes a neutral label rather than an empty one.
- **`bullets` must be a list**. Anything else drops the topic. A usable
  bullet is a nonblank string - a non-string entry is left out, never
  stringified - and the usable ones are whitespace-normalized and capped
  at 4. **A topic left with fewer than 2 is dropped**.
- **`source_indexes` must be a list**. Anything else drops the topic. A
  usable index is an integer inside the range of the candidate list,
  `bool` explicitly excluded since it is otherwise a subclass of `int`.
  Anything else is ignored. Up to 3 are kept, chosen by validity first: the
  list is walked in order and the first 3 usable indexes are taken, so an
  invalid entry ahead of a valid one costs nothing, instead of capping the
  raw list to its first 3 entries before checking which are usable.
- **A topic left with no usable source is dropped** with a logged warning.

Citation restoration is the point of the index scheme:

```text
   model        returns source_indexes  ->  [3, 17]
   application  looks them up in the candidate list it sent
                takes each entry's real title and url
                writes those into the topic
```

The model never supplies a URL, so it cannot invent one, and an index pointing
outside the candidate list simply yields no source. A topic that loses all of
its sources this way is dropped rather than published without provenance.

An answer carrying no usable topic at all is a failed run, not an empty report.

## 11. Illustration

Per topic, the sources are tried in order until one yields an image. Otherwise a
card is drawn.

The resolver reads the figure of a paper from its HTML rendering, or the image an
article declares for social sharing. A source is recognized as an arXiv paper by
its parsed hostname - `arxiv.org` or a subdomain of it - and the start of its
path, `/abs/<id>` or `/pdf/<id>`, not by searching the whole URL for that text
as a substring: an unrelated host that merely carries `arxiv.org/abs/...`
somewhere in its own path or query, a redirector or a tracking link, must not
be misread as an arXiv citation and pointed at the wrong ar5iv rendering.
The resolver enforces a page-byte cap, an image-byte cap, and a minimum image
side **while reading** rather than after buffering, so oversized or unusable
material is rejected before it is fully retained, and a decoder refusing an
image is an ordinary "no image" rather than the end of a run. Pillow's own
decompression bomb guard is two thresholds, not one: past the higher one it
raises, and past the lower one it only warns. The resolver turns that warning
into the same refusal as the error, scoped to the one decode with
`warnings.catch_warnings()`, never by changing the process-wide warning filter
other code relies on. `render`'s composer applies the identical guard when it
re-pastes a stored topic illustration to redraw the summary image, so a file
that passed the resolver's own cap once cannot be made to decode as a
decompression bomb just because it is already on disk.

A scraped image link that cannot be resolved to a URL is only an unusable
candidate, and the next candidate or the card is used. An image URL with
userinfo is not fetched. A later safe image candidate may be tried, and
otherwise a local card is used. Image credits contain no userinfo.

The resolver reaches a page or an image through the same shared HTTPS
transport boundary as section 6's collectors, `https_get()`'s `target_pin`
hook, with a stricter check of its own layered on top: the host of the
initial target, and of every resolved redirect target, must resolve to a
public network address. A loopback, private, link-local, unspecified,
multicast or otherwise non-global address is refused before the request for
it is sent, whether it is a literal IP in the URL or one among the addresses
a DNS name resolves to. A name that fails to resolve is refused the same way.

Checking a hostname's resolved address is not, by itself, a guarantee about
the address a connection actually reaches: the lookup that validates a target
and the lookup requests performs when it opens the connection are two
separate DNS queries, and a name server free to answer them differently -
DNS rebinding - could pass the first with a public address and let the
second, unvalidated one answer with a private one. `target_pin` closes that
gap by pinning, not only validating: for the life of one wrapped request, a
resolution of the validated hostname can return only the address set already
checked, monkey-patching `socket.getaddrinfo()` for that hostname alone and
restoring it once the request returns. The original hostname still decides
TLS SNI, certificate validation and the `Host` header. Only the address a
connection actually reaches is fixed, and it is provably one already found
public. This closes the path a scraped page could otherwise use to redirect
the resolver's own request into the host's internal network, a risk the
collectors do not carry: they request the arXiv API and the operator's own
configured feeds, never a target named by material collected from outside.
An HTTP article citation is never fetched for illustration, an HTTP image
candidate is never downloaded, and every one of these refusals degrades to
the normal fallback card rather than the run.

The hostname validated, resolved and pinned is the one
`canonical_connect_hostname()` derives, not the raw string a URL happens to
spell it with: requests IDNA-encodes a non-ASCII host through the same
`urllib3.util.parse_url()` before it ever reaches `socket.getaddrinfo()`, so
pinning the original Unicode string would leave the real connection's own
lookup, for the encoded form, unpinned and free to answer a rebound address
instead. Resolving, validating and pinning under that identical canonical
form is what keeps a Unicode scraping target covered by the same guarantee
as an ASCII one.
For an IPv6 literal URL, the brackets are URL syntax only:
canonical_connect_hostname() returns the unbracketed address that the
connection layer actually passes to getaddrinfo(), so public literals are
accepted and non-global literals are refused under the same pin.

Pinning alone is not enough when an environment proxy is configured: a
`requests.Session` that trusts `HTTPS_PROXY` and similar variables hands the
connection to the proxy, which then performs its own, unpinned resolution of
the real destination, letting a proxied request reach exactly the private
address the pin was meant to rule out. The resolver's session disables
`trust_env`, bypassing any configured proxy for its own scraping requests,
so the pin it computed is the address every one of its own connections
actually uses. Collectors keep the default, proxy-aware session: the targets
they request are the operator's own configuration, not material a scraped
page could redirect.

```text
configured target
    -> HTTPS validation
    -> resolve and validate every address as public
    -> pin DNS resolution of this hostname to those addresses
    -> request without automatic redirects
    -> unpin
    -> HTTPS redirect validation
    -> repeat from resolve, for the redirect target
    -> response
```

The fallback draws a panel in the category colour with the label and the
headline wrapped to the width, and it also owns the font loading, measuring and
wrapping helpers the summary image reuses. It is where the missing-CJK-font
warning is emitted once. Without such a font the HTML stays correct and only the
images lose their text.

A downloaded image is adopted only when Pillow decodes all of it, not merely
its header: a truncated picture is refused inside the resolver like any other
unusable one, so the next citation is tried and the card is drawn when none
remains, and one such image never fails the batch.

Every topic ends this stage with an image file name and a credit recording
whether the image came from a source or the local fallback.

## 12. Persistence

`ai_digest/storage.py` owns **every path computation of the application** and
the report format.

```text
<DATA_DIR>/<YYYY-MM-DD>/report.json    the structured record of the day
<DATA_DIR>/<YYYY-MM-DD>/summary.png    the daily summary image
<DATA_DIR>/<YYYY-MM-DD>/topic-N.<ext>  one illustration per topic
<DATA_DIR>/<YYYY-MM-DD>/index.html     the standalone copy
<DATA_DIR>/<YYYY-MM-DD>/style.css      its stylesheet
```

`report.json` is the authoritative record. The HTML and the images are derived
from it and are kept in the same directory.

```json
{
  "date": "2026-07-25",
  "topics": [
    {
      "category": "...",
      "title": "...",
      "bullets": ["...", "..."],
      "sources": [{"title": "...", "url": "https://..."}],
      "image": "topic-1.png",
      "image_credit": "generated"
    }
  ],
  "stats": {
    "collected": 41,
    "deduplicated": 38,
    "topics": 6,
    "model": "...",
    "lookback_hours": 24,
    "collection_start": "2026-07-24T21:30:13.418052+00:00",
    "collection_end": "2026-07-25T21:30:13.418052+00:00",
    "generated_at": "2026-07-25T21:30:14+00:00"
  }
}
```

`stats.model` records how a report was produced — a model name, `plain`, or
`demo` — which lets all three kinds of day sit in one archive as one format.

`stats.collection_start` and `stats.collection_end` are the UTC start and end of
the window a run collected, ISO 8601 with the precision they were taken at, and
`lookback_hours` is the real time between them. `generated_at` is when the
report was built, never derived from them nor from the date it is filed under. A
demo report records neither instant. A report stored before they existed is
still read as it is, and nothing is added to it. `stored_collection_window()`
returns the two instants only when both are UTC datetimes lying exactly
`lookback_hours` apart, and returns nothing for a demo report or for anything
else. A valid recorded length can still be shown alone, and no instant is
ever inferred. The summary image distinguishes a missing length, for which
the configured fallback is used, from a present but invalid length, for which
the period is unknown. A demo is identified by its model.

The following properties of this module carry weight:

- **The date pattern is anchored** so that a trailing newline cannot make a date
  from a URL name a directory of its own, and so a path traversal segment
  never reaches the file system as part of one.
- **A report date must be a real calendar date, not merely a string shaped
  like one.** `is_valid_date()` checks the anchored `YYYY-MM-DD` pattern
  first, written with the ASCII digits `0` to `9` only, so that full width and
  other non-ASCII digits never name an archive directory, for the path-safe
  canonical form, and only then parses the result
  for calendar validity with the standard library, so `2026-02-31` is
  refused even though it matches the pattern. It is the single source of
  truth every path computation, lookup and listing in this module builds
  on — `report_dir()`, `ensure_report_dir()`, `load_report()`,
  `summary_image_path()`, `list_dates()` and `publication_workspace()` all
  call it, directly or through `report_dir()` — so calendar validity and
  path safety are checked exactly once, in exactly one place, for every
  route a date reaches this module by. The CLI's explicit `--date` and
  `DATE` arguments are validated against the same function at the
  `argparse` boundary, described in section 14, so the same string is
  accepted or refused the same way whether it names a URL segment or a
  command line argument.
- **The reader is defensive.** A missing file, an unreadable one, a syntax
  error, a payload that is not a mapping, topics that are not a list of
  mappings, statistics that are not a mapping, or a topic that will not rebuild
  all mean "no report". The viewer turns that into a 404, so one corrupt day
  cannot take the archive down. A JSON document that exceeds the decoder's
  recursion limit, or contains a string that cannot be encoded as UTF-8 in
  the stored report, is also treated as corrupt. An impossible calendar date
  reaches this same defensive path, since `report_dir()` raising `ValueError`
  for it is caught where every other lookup failure is.
- **A stored asset is resolved through `report_local_asset_path()` alone.**
  A topic's `image` field is untrusted by the time a consumer opens it —
  read from `report.json` on disk, or named in a URL path segment — so an
  absolute path, a `..` escape, a name carrying a path separator, or a symlink
  resolving outside the report directory is refused the same way a missing file
  is. `compose_image.py`'s card renderer, `copy_existing_report()`'s re-render
  staging copy, and `app.py`'s `/reports/<date>/assets/<file>` route all
  resolve a stored asset through this one function, so an unsafe reference
  degrades to no image or a 404 instead of reaching the file system on the
  caller's behalf. `summary_image_path()` resolves `summary.png` through it
  too, so `/reports/<date>/image` cannot serve a symlink leading outside the
  report. The pages apply the same test before rendering:
  `build.with_local_images()` hands the shared template a copy of the topics
  from which an unsafe image is removed, for the standalone HTML and the viewer
  alike, and the stored topics and `report.json` stay as they were.
- **A stored report above six topics is unreadable.** `load_report()` returns
  `None` for it, as for any corrupt report, because the summary image draws six
  cards at most. The viewer returns HTTP 404 and `render` exits 1 without
  touching the stored files. Nothing is cut down to six. `list_dates()` still
  counts a date by its shape and its `report.json`, not by what the file holds.

Listing returns only directories that are named like a date, hold a report,
*and* name a calendar date that actually exists, newest first.

### Report publication

`report.json`, the topic images, the summary image and the HTML are never
written into `<DATA_DIR>/<date>` one at a time. `ai_digest/storage.py` provides
a publication workspace: a staging directory created beside the date
directories, on the same file system as `DATA_DIR`, that is not named like a
date and is therefore invisible to `list_dates()`, to `load_report()` and to
every other date-validated lookup while it exists. `run`, `demo` and `render`
each generate every artifact their command needs inside that staging
directory, and only once all of them exist is `<DATA_DIR>/<date>` replaced by
it, as a single directory swap:

- **A date not yet published** gets the staging directory renamed into place.
  A run that fails before that rename removes the staging directory and
  leaves no `<DATA_DIR>/<date>` at all — there is no point at which a reader
  can observe a half-written report.
- **A date that already holds a complete report** keeps that report exactly
  as it is for as long as the new one is being staged. Publishing it moves the
  previous directory aside under a backup name first, so that a failure
  renaming the new tree into its place can restore the previous one. The
  previous tree is only discarded once the new one has taken its place. This
  is a directory replacement, not an append: whatever artifact only the
  previous report had — a stale topic image, for instance — does not survive
  into the replaced directory.
- **A publication failure that can be rolled back** restores the previous
  report and fails the command. One that cannot be rolled back still fails
  the command, and keeps the previous report's backup copy on disk instead of
  discarding it, so the two directories that exist afterward are the evidence
  of what happened rather than a silently lost report.

`render` reaches this same workspace from a stored report instead of from a
fresh collection: it copies the authoritative `report.json`, and only the
topic images its own topics reference, into staging untouched — never the
stored directory's every file, so a stale image, `summary.png`, `index.html`
or `style.css` a previous version left behind does not survive into the
rebuild — regenerates the summary image and the HTML there, and publishes
the same way, so a failed re-render never changes the report that was
already on disk.

What this design guarantees is failure-atomic replacement for a handled
failure: an ordinary Python exception, or a rename the operating system
refuses, leaves the previous report exactly as it was, or names the backup
that still holds it. It is not a crash-safe filesystem transaction: each
individual `os.rename()` is atomic on its own, but the two-rename replacement
of an already-published date - moving the old tree aside, then moving the
new one into place - is not one atomic step as a whole. A process killed, or
a host that crashes, between those two renames can leave `<DATA_DIR>/<date>`
absent until the run is repeated. Nothing in this design journals across that
gap or restores it automatically. This scope is deliberate: the repository is
a single unattended daily batch, not a database, and a rerun is always the
next scheduled run away.

The staging and backup directories are managed by `ai_digest/storage.py`
alone, the module that already owns every path computation of the
application. No other module builds one of their paths, and the viewer never
sees or serves one, because its routes only ever resolve a validated
`YYYY-MM-DD` name.

## 13. HTML and the summary image

Both are generated from the stored topics, so the page and the image cannot be
assembled from different material.

The HTML renderer uses the same templates as the viewer and copies the
stylesheet beside the output. One flag decides whether asset URLs point at
neighbouring files or at the viewer's routes. Autoescaping and the link filter
are registered where the environment is created, and the viewer registers the
same two on its own, so both escape by identical rules. The collection period
is shown the same way: `collection_period()` is registered in both, and turns
what `stored_collection_window()` vouches for into a line naming the UTC start,
the UTC end and the length. The text names UTC rather than converting it, so it
reads the same wherever the page is opened, and it stops at seconds while the
stored values keep their precision. A report it does not vouch for shows no such
line, and its statistics are listed as before.

The summary image is drawn directly with Pillow rather than screenshotted from
HTML, which is what keeps a browser out of the dependencies, at the cost of
computing the layout instead of leaving it to a CSS engine. It carries a header
with the date and the configured window, a legend mapping each category to its
colour, a three column grid of numbered cards, and a footer with the run's
metadata and a disclaimer. Legend entries are chosen before they are drawn, so a
row too narrow for every category drops the trailing ones rather than the
leading, most important ones. Three columns is why six topics fills the grid
exactly.

A report that records its window names it in the header as its UTC start and
end with the length, in place of the scope sentence, which leaves the legend
the room it had, and the footer's 対象期間 gives the length alone. A report that
records a valid length but no valid UTC window keeps the "過去 N 時間" texts
it always had. An older report without `lookback_hours` uses the configured
length as before. A non-demo report with a present length that is not a
positive integer (excluding bool) shows "収集期間: 不明" in the header and
"不明" in the footer's 対象期間. Both texts are chosen in one place, so the
header and the footer cannot disagree. The recorded statistics are not changed.

A demo report has no collected window to announce — `stats.model == "demo"`
is what names it one, not merely the absence of a numeric `lookback_hours`,
since a report stored before that field existed still lacks it — so the
header and the footer's 対象期間 show a fixed "デモサンプル" label instead of
formatting `None` hours into the fixed window text. The footer's データソース
is derived from what the report's topics actually cite — an arXiv hostname,
a non-arXiv hostname, both, or neither — rather than a fixed string, so an
arXiv-only or a news-only report is not described as drawing from sources it
does not.

Category colour is derived from the label by a hash written in the package
rather than the builtin one, which is salted per process and would recolour the
archive on every restart.

## 14. The batch

Subcommands:

| Subcommand | Does |
|---|---|
| `run` | the whole pipeline for one date |
| `demo` | the same from the bundled sample, collecting nothing and calling nothing |
| `render` | rebuild the HTML and the image from a stored report |
| `list` | print the stored dates |
| `prune` | list the reports older than the days kept, and delete them with `--apply` |
| `clean` | list directories with invalid date names, and delete them with `--apply` |

`--version` and `--help` print and exit. Every setting except the two
credentials and the viewer's port also has an option named after its variable,
applied over the resolved settings for one invocation. A test asserts that every
overridable name is a real settings field and that no credential appears among
them. Which options a subcommand takes follows from what it does: the archive
directory everywhere, the collection and endpoint settings on `run`, the font on
the three subcommands that draw. A run that overrode something logs what it
replaced, so the log of a report says how it was produced.

`run --date`, `demo --date` and `render DATE` all take `report_date()` as their
`argparse` type, which calls `ai_digest.storage.is_valid_date()` — the same
function `report_dir()` uses — and raises `ArgumentTypeError` for anything it
refuses. An impossible explicit date therefore never reaches a handler at all:
`parse_args()` exits `2` before `main()` loads any configuration or a single
source is collected, which is what keeps a mistyped `--date` from causing a
network request or an API call. `demo` reads its date from the bundled or a
custom sample when `--date` is not given. That date bypasses the parser, so
`command_demo()` checks it with the same `is_valid_date()` before staging,
illustrating or writing anything, failing the command instead.

`run`'s own implicit date, `--date` left out, is the host's local calendar
date rather than UTC's: cron starts it on the host's own clock, and the two
can name different days around the date boundary depending on how far the
host's zone sits from UTC. The collected window and `generated_at` are held and
recorded in UTC.

For `run`, `parse_args()` then fixes the date and the end of the window from a
single reading of the clock, so the two can never straddle a midnight between
two readings:

| `--date` | Report date | End of the window | End included |
|---|---|---|---|
| left out | the host's current date | the reading itself | yes |
| the host's current date | that date | the reading itself | yes |
| an earlier date | that date | the midnight after it on the host | no |
| a later date | refused, usage and exit `2` | | |

Whether a date is earlier, current or later is decided on the host's local
calendar, never UTC's. The midnight after a past date is found from the offsets
the host's time zone has around it, read through the standard library's local
time conversion rather than the current offset: when it occurs twice the
earlier instant is the end, and when a change of offset skips it the first
instant after the change is. A date the host's calendar skipped, or a boundary
that cannot be represented, is refused as an `argparse` error rather than
guessed. The start is the end less `LOOKBACK_HOURS` of real time, so a day with
a daylight saving change still spans the configured number of hours. An
explicit `--lookback-hours` that cannot be subtracted from the end is refused by
the parser too, with exit `2`. An effective `LOOKBACK_HOURS` from the
environment or `.env` that cannot is a configuration error, exit `1`, before
anything is collected, and one that `--lookback-hours` replaces is not read at
all. The date and window, once fixed, hold for the rest of the run however long
it takes, and `demo`, `render` and `list` never compute either.

### One run, in order

1. **Validate the settings needed before collection** — that the effective
   `LOOKBACK_HOURS` fits before the end of the window, then the backend name.
   For the openai-compatible backend, whether the optional `openai`
   package can even be imported, before collecting entries for a run
   that was always going to fail when building its client. Then the credential,
   model, retry budget, output budget and timeout, and for the
   anthropic-compatible backend the three protocol options, then the
   effective `NEWS_FEED_URLS` as HTTPS targets. Nothing has been collected
   and no request has been made at this point.
2. **Collect**, papers then news, both within the same window, merged into
   one outcome. The date, the UTC start and end and the length are logged
   once at `INFO` before the first request.
3. **Nothing collected?** Log which of the four cases it was, naming the
   window that was searched, and fail.
4. **Some sources failed?** Warn, naming how many, and continue.
5. **Deduplicate.**
6. **Edit into topics** through the selected backend. Any exception — network,
   quota, protocol alike — is a logged summarization failure. An answer that
   validates into no topic fails too.
7. **Begin a publication workspace**, only now that there is something to put
   in it: a staging directory beside the archive dates, not yet visible as any
   report.
8. **Illustrate** into staging, so that the stored topics carry their image
   file names.
9. **Store** `report.json` in staging, with the topics and the run statistics.
10. **Render** the summary image and the standalone HTML into staging.
11. **Publish** the complete staging directory as `<DATA_DIR>/<date>`. A date
    not yet published gets it for the first time. One that already holds a
    complete report is replaced by it as a whole.
12. **Succeed.**

A failure at step 8, 9, 10 or 11 removes the staging directory and leaves
whatever `<DATA_DIR>/<date>` held before step 7 — nothing, or a previously
published complete report — exactly as it was, and the command fails.

`demo` enters at step 8 with topics built from the sample and validated by the
same function. `render` reaches the same publication workspace from a stored
report instead: it copies the authoritative `report.json`, and only the
topic images its topics reference, into staging unchanged — never a stale
file the stored directory otherwise still holds — performs step 10 there,
and publishes the same way, which is why it costs nothing beyond redrawing
and is the cheap way to try a layout change. The window it announces is read
from the statistics the original run stored, not from the current
configuration, so a rebuild does not relabel history, and a rebuild that
fails leaves the stored report untouched. The UTC start and end are named only
as `stored_collection_window()` vouches for them, and an older report keeps
showing its length.

### The sample

The bundled sample replaces exactly the stages that need outbound access —
collection, topic editing, and illustration — and nothing downstream. Its
payload is the tool call arguments a live endpoint would have returned, so it
goes through the same validation, and it is data rather than a recording of
one response, so a demo run costs nothing and always uses the same input.
Fonts and Pillow differ between hosts, so identical pixels are not guaranteed.
`--data-dir` directs the output somewhere other than the real archive.
[`DEMO.md`](DEMO.md) states what it replaces and how it differs from a
collected report.

A custom `--input` sample is untrusted structured input even though it comes
from local disk: `demo.build_topics()` checks its shape before building
anything from it — the top level an object, `date` a real calendar date,
`entries` a non-empty list of objects each with a nonblank `title` and a
safe absolute `http` or `https` `url` — raising `ValueError` on the first
violation rather than letting a malformed one reach `Entry.from_dict()` or
`is_valid_date()` as an uncaught `AttributeError` or `TypeError`. Its
`build_report` object is not checked here. It goes through the same
`to_topics()` validation a live tool call's answer does.

### Pruning old reports

`prune` removes old reports when an operator runs it, and is never run by the
pipeline. `--keep-days`, a positive whole number defaulting to `90`, and
`--apply` are its own options, beside the `--data-dir` and `--verbose` every
subcommand takes. A zero, negative or non-numeric value is refused by the
parser with exit `2`, before any setting is read. It resolves its archive
through `load_list_config()` and the existing overrides, so `DATA_DIR` keeps its
precedence and normalization and is the only setting read: no endpoint,
credential, font or batch setting can stop it, and it reaches no network.

The responsibilities split along the existing boundary:

- `cli.py` reads the host's local date once, when the command starts, so a run
  crossing midnight neither gains nor loses a candidate, and passes that date,
  the days kept and the archive to storage. It prints the archive's real path,
  the days kept, the candidates oldest first and their number, then either says
  that nothing was deleted or deletes them one by one, printing each, and
  returns the status.
- `prunable_dates()` in `ai_digest/storage.py` scans the real directory of the
  archive and returns, oldest first, the dates whose age in calendar days,
  today less the date, is at least the days kept. The comparison works on
  whole days, so a value far beyond the date range keeps everything instead of
  overflowing. A candidate must be a real date directory holding a regular
  `report.json` that `load_report()` accepts. `lstat()` checks the date
  directory, its parent and `report.json` without following their final path
  components. The device and inode comparison with the parent is retained.
  Before inspecting `report.json`, the mount check also reads
  `/proc/self/mountinfo` in the current Linux mount namespace, decodes the
  kernel's path escapes and compares filesystem paths at component boundaries.
  A mount at the date directory or anywhere below it excludes that entire
  directory, including same-filesystem bind mounts and mounted files. Mounts
  at the archive itself or its ancestors do not exclude its reports. After
  `lstat()` confirms that `report.json` is a regular file, the shared report
  reader `_read_report()` uses `stat()` and `open()` to check and read it.
  Staging and backup directories, files, corrupt or mismatched reports and
  anything else that is not a report are left alone. `list_dates()` is
  unchanged and is not used for this selection.
- `remove_report()` repeats the report and mount checks with freshly read
  mount information before removing a date directory. A mount at or below
  the date directory or a failed eligibility recheck refuses removal before
  `shutil.rmtree()` is called. The candidate list contains dates, not report
  identities or snapshots of their contents. A replacement that still meets
  the eligibility checks is not distinguished from the original report.
  When the checks pass, `shutil.rmtree()` removes the whole directory,
  removing symbolic links as links without following them. This is the only
  place `prune` changes anything.

Every candidate is chosen before the first removal. An archive that is missing,
is not a directory or cannot be listed, an entry that cannot be examined,
missing, unreadable or malformed mountinfo, and a failed or refused removal
are logged at `ERROR` and end the command with exit `1`.
Removal stops at the first failure, and the message names the date, the
reason, the reports already removed and those not attempted, and says that the
failed directory may be partly removed. Nothing is restored or retried. An empty
archive, nothing to remove and a repeated run all exit `0`. Without `--apply`,
nothing is created, changed or removed.

The archive format, the other subcommands and the viewer are unchanged. A
removed date is simply absent, so the viewer answers it as it answers any date
never stored.
`prune` must not run while `clean` or another command writes to the same
archive. The archive's mount layout must remain unchanged throughout the
command. These are conditions of operation, not locks it takes.

### Cleaning invalid date directories

`clean` is a separate subcommand accepting `--apply`, `--data-dir` and
`--verbose`, and uses `load_clean_config()`. It does not accept `--keep-days`
or consult the clock. `command_clean()` obtains all candidates from
`prunable_invalid_dates()` before removing any, prints the archive's real
path, count and names in sorted order, and returns without writing unless
`--apply` is given.

The clean loader and command line override preserve parent segments in the
archive path. Storage checks the original path through the filesystem and
uses its real path. An unresolvable path is refused. The filesystem root is
refused by pathname or by matching its device and inode, including bind
mounts of the root, both before selection and before each removal.

`prunable_invalid_dates()` scans its immediate children. A candidate is a
real directory whose name fails `is_valid_date()`, does not start with the
staging or backup prefix, and is neither a mount point nor the ancestor of
one. It uses `lstat()` on the candidate and archive, compares device and
inode, and uses the existing Linux mountinfo check. It does not read
`report.json`. Valid calendar dates, files, links and reserved directories
remain outside the candidate set. Mounts on the archive or its ancestors
are allowed.

`remove_invalid_date_directory()` refuses any argument that is not a single
basename, checks the same eligibility conditions again with fresh mount
information, and removes the complete directory using `shutil.rmtree()`.
Links inside it are removed as links. Eligibility is rechecked, not the
identity or contents of the directory. The CLI escapes non-printable names
in output without changing the names used for filesystem operations.

Success, inspection errors, removal errors and partial removals follow the
same exit status and stop-on-first-failure conventions as `prune`. The
archive must be dedicated to ai-digest, since an unrelated non-date directory
inside it can qualify. The filesystem root cannot be cleaned. The archive
and mount layout must remain unchanged, and no command may write to the same
archive concurrently. No locking, retry, restoration or automatic execution
is introduced. The viewer remains read-only and continues serving.

## 15. The viewer

Five routes, no credential, no outbound access, nothing that writes:

| Route | Serves |
|---|---|
| `/` | the stored dates, newest first |
| `/reports/<date>` | one report, rendered from its JSON |
| `/reports/<date>/image` | the summary image of that day |
| `/reports/<date>/assets/<file>` | one file from that report directory. Report pages use it for topic illustrations |
| `/healthz` | a plain text liveness response |

It imports nothing from the collectors or the analyzers. **That absence is the
design**: the viewer cannot call an endpoint because it does not carry the code
that would.

One page is: validate the date, load the stored report, 404 when it is missing
or corrupt, rebuild the topics, render through the autoescaping environment with
every link passed through the guard. There is no query, no cache and no state
between requests — one settings object resolved at import, and the file system
for everything else.

A missing route, an invalid date, and an absent report all return the same
404 response. An unauthenticated request does not need to distinguish
whether a report exists.

## 16. Settings

Resolved from the environment, with an optional `.env` read underneath it, so
that **an exported variable takes precedence over the file**. Command line
options sit above both and apply to one invocation:

```text
   command line option  >  exported environment variable  >  .env  >  default
```

A setting has one effective value, and only that value is validated. The
command line is parsed first, and its overridden settings are passed to the
scoped loader, which does not read them from the environment or `.env`. A
malformed lower value of such a setting therefore cannot stop a run, while a
malformed value of a setting that no option replaced still does. A superseded
variable name is refused regardless, because that is a separate rule about
presence rather than about the value.

### Execution scope

`config.py` resolves configuration per execution path rather than all at once:
a scope names the settings one path is allowed to depend on, and a loader
resolves exactly that scope and nothing past it.

| Loader | Used by | Resolves |
|---|---|---|
| `load_viewer_config()` | `app.py` | `DATA_DIR`, `PORT` |
| `load_list_config()` | `cli.py list`, `cli.py prune` | `DATA_DIR` |
| `load_clean_config()` | `cli.py clean` | `DATA_DIR` |
| `load_render_config()` | `cli.py render` | `DATA_DIR`, `AI_DIGEST_FONT_PATH`, `LOOKBACK_HOURS` |
| `load_demo_config()` | `cli.py demo` | `DATA_DIR`, `AI_DIGEST_FONT_PATH`, `MAX_TOPICS` |
| `load_run_config()` | `cli.py run` | every batch and endpoint setting except `PORT` |

`LOOKBACK_HOURS` belongs to `render` as well as `run`, because it is what a
stored report predating that statistic falls back on when its window is
redrawn. `demo` does not resolve it at all, since it collects nothing and
records no window of its own. `PORT` belongs to the viewer alone: `run`
never resolves it, so an invalid one cannot stop a batch run, exactly as a
malformed batch setting
cannot stop the viewer. `load_config()`, which resolves every setting `PORT`
included, still exists for compatibility and for a test exercising a setting
on its own, but no execution path calls it. `cli.py` calls the loader its
subcommand registered, and `app.py` calls `load_viewer_config()` directly.

Every scoped loader reads `.env` through `dotenv_values()`, which parses the
file into a plain dictionary instead of exporting each line into
`os.environ` the way `load_dotenv()` does. A lookup then checks the exported
environment first and that dictionary second, which keeps the precedence
chain above intact while it also keeps a setting the running scope never
asked for — a summarizer credential, most pointedly — out of the process
environment of a process that has no business holding it, the viewer above
all.

The settings module performs no network access and touches no file beyond
`.env`, so it is safe to import anywhere. Beyond holding values it does four
things.

- **Refuses superseded names, within the scope that resolves them.** A
  variable from before the `SUMMARIZER_*` rename is refused with its
  replacement named, and *presence* is refused rather than value — an
  exported but empty one still says the host was set up for the old names.
  These are endpoint settings, so only `load_run_config()` checks for them:
  a legacy name left over from before the rename must not stop the viewer or
  an offline subcommand that never reads the setting it replaced. Superseded
  backend values are answered the same way.
- **Reads every numeric setting strictly, in the loader itself.** An unset or
  blank value uses the setting's default. An explicit value is parsed as a
  whole number and checked against the setting's range before `Config` is
  built, so a value that is not a number, or falls outside its range, stops
  the load instead of being silently replaced by the default. For collection,
  the maximum `LOOKBACK_HOURS` is the number of whole hours between the
  current UTC time and the earliest representable UTC datetime. The batch
  loader and the `run` option parser use the same range calculation. A past
  `--date` ends its window earlier, so the parser checks an explicit
  `--lookback-hours` against that end as well, and `command_run()` checks the
  effective value with `validate_lookback_window()` before collecting. `render`
  retains the positive-integer check because it only labels a report period.
  The command line option of a setting enforces the same range as its
  corresponding configuration value. Only the exit code differs, `2` from the
  parser against `1` from a failed load. This still only reaches a setting the
  running scope actually resolves.
- **Normalizes a command line override the same way its environment
  equivalent is resolved.** `apply_overrides()` trims `--data-dir`,
  `--summarizer-base-url`, `--summarizer-model` and `--user-agent` before
  applying them, matching the `.strip()` the loaders already apply to
  `DATA_DIR`, `SUMMARIZER_BASE_URL`, `SUMMARIZER_MODEL` and `USER_AGENT`.
  A token option — `--summarizer-backend`, `--summarizer-thinking-mode`,
  `--summarizer-tool-choice-mode`, `--summarizer-text-json-fallback` — is
  trimmed and lower-cased at the `argparse` boundary the same way
  `_env_token()` normalizes the setting from the environment, before
  either one's `choices` check runs. Only then does a blank scalar
  override clear to the same unset/default state a blank environment
  value already means, rather than the literal blank string.
- **Validates by concern, on demand.** Backend, credential, model, endpoint
  target, retry budget, output budget, timeout and protocol options are
  separate checks, and the batch calls the ones the selected backend needs
  before collecting. The endpoint target check is what keeps the
  openai-compatible backend from reaching the SDK with no base URL of its
  own: the anthropic-compatible one accepts an empty one by design, so only
  the former can fail this check. An explicitly set `SUMMARIZER_BASE_URL` is
  checked with the same `is_https_url()` the transport boundary uses,
  whichever backend is selected, so a plain `http://` endpoint or a
  malformed one is refused before collecting rather than reached later.
  The same check rejects URL userinfo on either API backend before collection,
  without quoting the configured endpoint value.
- **Validates `NEWS_FEED_URLS` as HTTPS targets only after `apply_overrides()`.**
  The loaders read it as an ordinary list, unchecked.
  `Config.validate_news_feed_urls()` is called on the effective value `run` is
  about to collect from, so an invalid lower-priority environment or `.env`
  value never blocks a valid `--news-feed-urls` override for that invocation.
  A `NEWS_FEED_URLS` item embedding userinfo is refused the same way, by
  position and without quoting the item. A collector handed one anyway
  neither requests it nor reports its userinfo.
- **Resolves font paths using `is_usable_font_path()` as the single
  usability check.** A usable path names an existing file that Pillow can
  load as a scalable font. The same check applies to every execution path
  that resolves a font path through this module.
  An unset or blank `AI_DIGEST_FONT_PATH` is automatic mode: `CJK_FONT_CANDIDATES`
  is probed in its existing order, skipping a candidate that is missing or
  unusable, and `None` is returned when none is, which the image generators
  already treat as no CJK font installed. A nonblank value is an explicit
  request for exactly that path: `resolve_font_path()` returns it unchanged
  when usable and raises otherwise, never falling through to a probed
  candidate or to the bitmap font. `--font-path` enforces the same check at
  the `argparse` boundary, through `is_usable_font_path()` directly, so
  `apply_overrides()` uses the value the parser already accepted instead of
  resolving it again.

One defaulting decision lives here: the anthropic-compatible backend falls back
on a known model where none is configured, the openai-compatible one has nothing
to fall back on, and the empty value travels to the validator that refuses the
run by name.

### Request budgets

Two timeout settings serve different purposes. `HTTP_TIMEOUT` bounds the
whole collector or scraper fetch, including DNS resolution, by a hard
wall-clock deadline. `SUMMARIZER_TIMEOUT` is passed to the SDK as the HTTP
timeout setting for each summarization attempt. It is not a hard deadline
for the elapsed time of the attempt: an HTTP read timeout measures the wait
between incoming chunks, and retries add separate attempts and delays.
`SUMMARIZER_MAX_RETRIES` is the nonnegative retry count after the initial
attempt, so the maximum attempt count is `SUMMARIZER_MAX_RETRIES + 1`.
Multiplying that count by `SUMMARIZER_TIMEOUT` yields neither a lower nor
an upper bound on actual elapsed time. `HTTP_TIMEOUT` and
`SUMMARIZER_TIMEOUT` must be positive, while `SUMMARIZER_MAX_RETRIES`
may be zero. Invalid values are rejected before collection. The full
settings table and defaults are in the README.

## 17. Failure isolation and exit status

Isolation is arranged per stage: a collector localizes failure to one source, the
image stage localizes it to one topic through the fallback card, validation
localizes a malformed answer to one topic, the mechanical backend allows
operation with no endpoint at all, publication localizes a failure to the
report being staged, and the viewer keeps serving stored days while a run
fails.

| Situation | Result |
|---|---|
| one source unreachable | warning, run continues, report written |
| a page that will not scrape | warning, a card is drawn |
| an image refused or too large | a card is drawn |
| one malformed topic in the answer | warning, that topic dropped |
| no CJK font installed | one warning, images lose text, HTML stays correct |
| every source unreachable | error, run fails |
| no item inside the window | error, run fails |
| no usable topic after editing | error, run fails |
| a structured answer that cannot be read | error, run fails |
| a setting the code has no branch for | error before collecting, run fails |
| an artifact cannot be built or published in staging | error, run fails, any previously published report is left exactly as it was |

| Exit code | Meaning |
|---|---|
| `0` | the command completed. `--help` and `--version` end here too |
| `1` | the command failed: nothing collected, no topic, a missing credential, a setting no backend can serve, or an archive `prune` or `clean` could not read or a directory it could not remove |
| `2` | the command line was rejected by the parser. Nothing was collected and no request was made |

Exit 2 is the parser's, which is what makes a typo in an option cost nothing.
Exit 1 always follows a logged error naming the cause. A schedule entry that
mails on non-zero output turns these into the only monitoring the batch needs.

## 18. Logging

Both entry points configure logging once, to standard error, in one format, so
that a failure reproduced by hand reads exactly like the one written to the
log file. Status never goes to standard output.

The line recording what an endpoint answered — its stop reason and content types
— is at info level, because it is the line an operator reads when a run fails.
The response body is at debug level only, because it runs to thousands of tokens
and would swamp a mail. No credential appears at any level.
For `run`, the log handlers redact the resolved endpoint credentials before
emission, including values echoed in API responses, SDK logs and exceptions.
The request and response data used by the pipeline are left unchanged.
A report containing a recognized form of the configured endpoint credential is
refused before publication. The diagnostic does not quote the credential, and
an existing report for that date remains unchanged.
An overridden SUMMARIZER_BASE_URL is logged by setting name only, with its
value redacted. Invalid endpoint errors do not quote the URL.

## 19. Security design

Four measures, each in one place so that none can be half applied.

- **Untrusted text is material.** Feed entries, scraped pages, abstracts and
  model answers are quoted into a prompt or stored as data, never followed as
  instructions.
- **Untrusted text is not markup.** Both renderers escape by the same rules and
  never bypass escaping.
- **Links are guarded twice.** The collectors refuse to store one that is not an
  absolute ordinary web URL or that embeds URL credentials, and the template
  filter neutralizes one that is already stored, so a report written before
  the filter existed, or edited by hand, cannot put another scheme or a
  credential into an anchor.
- **Paths are computed in one module**, and a date from a URL is validated
  before it names a directory.

The credential is needed by the batch alone and is read from the environment or
`.env` only, never from an option. `load_viewer_config()` never resolves it, so
the deployed viewer unit does not source the batch's `.env` at all (see
Execution scope in section 16, and Deployment shape below). The application
provides no authentication of its own. Restricting who may read the viewer
belongs to the reverse proxy, which is where the deployment examples put it.

## 20. Deployment shape

Enough to understand the structure. The procedure is
[`DEPLOYMENT.md`](DEPLOYMENT.md).

```text
   cron ──> cli.py run ──> writes DATA_DIR
                              ^
                              │ reads
   nginx ──> gunicorn ──> app.py
```

An unprivileged dedicated user, a virtual environment, the batch on a schedule,
the viewer under an application server bound to localhost, a reverse proxy in
front for TLS and access control, a persistent `DATA_DIR`, and log rotation.
`deploy/` holds the three examples this shape needs — a unit, a server block and
a crontab — and nothing else.

**The two share nothing but `DATA_DIR`**, which is what keeps yesterday's report
on the site while a batch fails. The example unit, `deploy/ai-digest.service`,
sets `DATA_DIR` and `PORT` directly rather than sourcing the batch's `.env`, so
the credential it holds is never part of the viewer's environment. `ExecStart`
reads the port back from that same declaration instead of a second, separately
maintained literal. The batch, run from cron, still reads `.env` in the
repository root as its own configuration source.

### Backup

`DATA_DIR` is the unit of history. Feeds change what they publish and a model's
answer is not deterministic, so a past report cannot be assumed reproducible.
Keeping a day means backing up the generated data rather than planning to
regenerate it. `run --date` with a past date collects that day again from what
the sources still offer, which recovers a day a failed run lost, but it does
not restore the report an earlier run wrote, and it replaces that report when
it succeeds.

## 21. Test design

The suite runs on the standard library's runner from the repository root, and
every test stubs the network and the API clients: no outbound access, no
credential, no `.env`, and nothing under the archive touched.

The modules map onto this design one for one — settings and backend validation,
the command line overrides, execution scope isolation, collection and partial
failure, persistence and its refusals, report publication and its rollback on
a same-date failure, link schemes, each of the three backends, the protocol
options and the fallback chain, the output budget, the request timeout,
scraping, the card's line breaking, the summary image legend, the report date
and window a run selects, their boundaries under fixed clocks and time zones,
the window a rebuild announces, the sample, and the reports `prune` selects
and removes and the invalid date directories `clean` selects and removes,
against a temporary archive whose every byte, and a sentinel
beside it, is compared before and after. A passing suite says nothing about
the
sources or the endpoint being reachable.

## 22. Mapping to the requirements

| Requirement | Where it is met |
|---|---|
| §7 sources and the window | the two collectors, given one window fixed from the report date in §14. Its start, end and length carried into prompt, HTML, image and statistics |
| §7 time zone correctness | timestamps read as UTC, compared against a UTC cut-off |
| §8 the daily process | the twelve ordered steps of §14, publishing the staged report only at the last-but-one step |
| §9 citations | the index scheme and its restoration in §10 |
| §10 deduplication | §7 mechanically. The model for the rest |
| §11 topic editing | the tool schema and the shared prompt in §9 |
| §12 display limits | 60 candidates (45 papers and 15 news with reassignment), 6 topics, 4 bullets, 3 citations, enforced at validation |
| §13 categories | freely chosen labels. Colour from a package-local hash |
| §14 illustrations | resolver then fallback card, per topic |
| §15 running without a model | the mechanical backend and the bundled sample |
| §16 the endpoint | one backend per run. Strict settings and refused legacy names |
| §17 what is produced | the five artifacts per day in §12 |
| §18 browsing | the viewer, reading stored data only |
| §19 failure | the isolation table and the exit codes in §17 |
| §20 records | the statistics block of `report.json` |
| §22 configuration | the precedence chain, the execution scope table and the two budgets in §16 |
| §23 security | the four measures in §19, and the viewer's configuration scope in §16 |
| §24 operation | the deployment shape and the backup unit in §20, and `prune` and `clean` in §14 |
| §25 tests | §21, offline by construction |
