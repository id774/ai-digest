# Requirements: a daily AI digest

## 1. Purpose of this document

This document states what the system is for, what it accepts, what it produces
and where its responsibility ends. It states requirements and the reasons behind
them, and deliberately holds no module name, no function name and no algorithm.

How those requirements are met — the composition, the flow of a run, the
structures that carry the material — belongs to
[`BASIC_DESIGN.md`](BASIC_DESIGN.md). How a change is carried out and judged
belongs to [`POLICY.md`](POLICY.md), the deployment procedure to
[`DEPLOYMENT.md`](DEPLOYMENT.md), and the bundled sample to
[`DEMO.md`](DEMO.md).

It stands on its own. Nothing in it is completed by a document in another
repository.

## 2. Name

`ai-digest`. The name is the output, not the technique: the repository exists to
produce a digest, and the collectors, the topic-editing backend and the image
drawing are how one is produced.

## 3. Purpose

**ai-digest collects AI related papers and news once a day, organizes them into
the topics worth knowing about, and stores the result as a daily report that can
be read then and later. API-backed topic editing produces Japanese headlines,
categories and bullets. `plain` keeps titles and bullets in the source language
and derives categories mechanically.**

It is not a list of articles and it is not a search system. It exists to remove
work the reader would otherwise repeat every day:

- visiting each source in turn,
- deciding which items are the same story,
- translating and editing English titles and abstracts when an API-backed
  topic editor is selected,
- choosing which of them matter,
- and keeping track of where each one came from.

**Not everything collected is shown.** The material is edited down to a bounded
number of topics that fit into one sitting. A digest that grows with its input
is the problem restated, not a solution to it.

**The report is not a substitute for the original.** It is the entrance to it:
the reader sees what happened, and follows the citation to the paper or the
article when it is worth their time. Every requirement about citations in
section 9 follows from that.

## 4. The problem

AI information is spread across arXiv, company blogs, research institutions and
news sites. Four properties of that material are what the system exists to
handle.

- **One result appears many times.** A paper, its institution's write-up, a
  company blog post and several news articles are published separately about the
  same work. **The number of items collected is not the number of things that
  happened.**
- **Duplication crowds out everything else.** Left in, one story occupies
  several of the report's limited slots and pushes a different, important topic
  out of the report entirely.
- **Translation alone does not help enough.** Rendering each article in Japanese
  leaves the reader with the same comparison, grouping and selection work they
  started with.
- **A human doing this daily is inconsistent.** What was checked and how it was
  judged drift from day to day. The system offers one path with the same inputs
  and the same output shape, run the same way every day.

## 5. What it is not

- **Not a news site.** No audience, no feed of its own, no comment, no account
  and no search.
- **Not a mirror.** It stores a topic representation and a citation. API-backed
  modes write the topic in Japanese. `plain` keeps source-language titles and
  bullets. It does not store, republish or serve the article or the paper the
  topic came from.
- **Not a scraper of pages written for humans.** Its material comes from the
  arXiv API and from RSS and Atom feeds, published for programmatic use. One
  narrow exception is bounded and optional: an illustration is looked for on the
  source page, and not finding one is an ordinary outcome. See section 14.
- **Not a chatbot.** There is no conversation and nothing a reader types reaches
  a model.
- **Not a fact checker.** The system reports what its sources published. It does
  not verify a claim, and the generated pages say so.
- **Not a database application.** The archive is plain files in a directory.

## 6. Who uses it, and where it runs

One reader, who is also the operator and the maintainer. There are no accounts,
no roles and no multi-user concerns.

A single Linux host — Debian or Ubuntu is the documented case — on Python 3.9 or
later, running two things with different lifetimes: **a batch that runs once a
day and exits**, and **a viewer that runs continuously** behind a web server.
The host needs outbound HTTPS to the sources and, unless the API free mode is
used, to the summarization endpoint, plus a CJK capable TrueType font, because
Japanese text can appear in the report images and must remain renderable.

All collection and illustration requests use HTTPS, and a redirect is followed
only when its resolved target is also HTTPS. A downgrade target is refused
before a plaintext request is sent. **A URL is HTTPS only when it also has a
usable host and port**: a scheme of `https` alone does not make a hostless or
malformed-port URL acceptable. This retrieval rule is separate from citation
compatibility: an ordinary absolute HTTP source link may remain in a report
even though the batch will not fetch it.

The image resolver's page and image scraping targets a page or a candidate
image named by material collected from outside, so its HTTPS requests must
also resolve to a public network address: a target whose host is a loopback,
private, link-local, unspecified, multicast or otherwise non-global address is
refused before the request is sent, on the initial target and on every
redirect hop alike, closing the path a scraped page could otherwise use to
reach the host's own internal network. A public IPv6 literal written in URL
brackets is checked and pinned by its unbracketed connection address.
Non-global IPv6 literals are refused before connection. Checking the address
a hostname resolves to is not enough on its own, since a name server can
answer a preflight lookup and the connection's own lookup differently.
**The address actually connected to must be one of the addresses checked**, not
a fresh answer a name server gives in between, or the check protects nothing.
**This must hold for a non-ASCII hostname too**, judged and pinned under the
same canonical form the connection layer actually resolves, not the raw string
a URL happens to spell it with, or a Unicode target's real connection would
never be checked at all. **An environment proxy must not be able to undo
this check**: the resolver's own requests bypass a configured proxy so that
the address checked is the address a connection actually reaches, rather
than one a proxy resolves on its own. The arXiv API and the configured RSS
and Atom feeds are not subject to this narrower rule. They keep the
HTTPS-only requirement above, together with a bound on how much of a
response body is read, so that an oversized or endless source fails that
source alone rather than exhausting memory, and a request-wide time budget -
DNS resolution included, not only the connection and the read - that a slow
trickle of bytes cannot extend past.

An image accepted for illustration must also be safe to decode: a picture
whose pixel count would exhaust the memory of the host is refused, at both
the threshold Pillow raises on and the lower one it only warns at, whether it
is being scraped for the first time or re-read from storage while a report is
rebuilt. A scraped image is adopted only when it decodes completely. One whose
header reads but whose body is incomplete is treated like any other unusable
image, so the next source is tried and a generated card is drawn when none
remains.

**A stored topic's image reference must not reach a file outside its own
report directory**, whether read while rendering, copied while re-rendering,
or requested through the viewer: an absolute path, a `..` escape, or a
symlink leading elsewhere is refused the same way a missing file is, and the
refusal degrades to no image, or to a 404, rather than serving or decoding
whatever it pointed to. A page, whether the standalone HTML or the viewer's,
shows no picture for such a reference and keeps the topic, the text and the
other pictures. `report.json` is not changed. The same holds for the summary
image: the viewer serves `summary.png` only when it is a file inside its
report directory.

**An explicit font setting must name a font file that can actually be loaded**,
or the command that read it fails rather than silently repairing the value by
trying another font. Best-effort detection, and the image fallback that draws
without CJK glyphs when nothing suitable is found, apply only when no explicit
font was requested.

A platform whose file system does not survive a restart can host the viewer as a
demonstration only. The archive is exactly what must survive.

## 7. Input

**Papers** from a configured set of arXiv categories, and **news** from a
configured list of RSS or Atom feeds. Both lists are settings: adding or
removing a source is configuration, not a code change.

The default papers come from five arXiv categories, in this order: `cs.AI`
(artificial intelligence), `cs.LG` (machine learning), `cs.CL` (computation and
language), `cs.CV` (computer vision) and `cs.CR` (cryptography and security),
with up to 60 entries asked for per category.

The default news comes from seven RSS or Atom feeds, in this order:

| Feed | URL |
|---|---|
| OpenAI News | `https://openai.com/news/rss.xml` |
| Google AI Blog | `https://blog.google/technology/ai/rss/` |
| Hugging Face Blog | `https://huggingface.co/blog/feed.xml` |
| Google Research | `https://research.google/blog/rss/` |
| Apple Machine Learning Research | `https://machinelearning.apple.com/rss.xml` |
| Microsoft Research | `https://www.microsoft.com/en-us/research/blog/feed/` |
| NVIDIA Developer Blog | `https://developer.nvidia.com/blog/feed` |

Both defaults can be replaced by configuration, and an empty feed list turns
news collection off. Which feeds are allowed is not restricted to the defaults.

Every non-empty NEWS_FEED_URLS item is an absolute HTTPS URL. A malformed or
non-HTTPS effective value, or one embedding credentials (userinfo), is a
configuration error before collection begins, and the error never quotes an
item that contains credentials.

A paper or news article without a nonblank title is skipped without discarding
the other entries from its source. The application does not invent a title.
An entry without a usable publication timestamp is dropped with a warning. It
does not fail its source or count as outside the collection window.

Only material published inside a **look back window** is kept — twenty four
hours by default, and configurable, because a quiet weekend is answered by
widening the window rather than by waiting. The window reaches back from its
end and never forward. The end of an ordinary run is the moment the run
starts: an entry dated after it is not kept, while one dated exactly at it or
exactly at the far edge of the window is.

**The report date selects the window.** A run reads the host's clock once, and
takes from that one reading both the host's local calendar date and the moment
it starts. With no explicit date, or with the host's current date, the report
is filed under that date and the window ends at the moment the run starts,
inclusive. With an earlier date, the report is filed under that date and the
window ends at the midnight after it in the host's local time zone, exclusive,
so that a day lost to a failure that lasted past midnight can be collected
again once the failure is resolved. A date after the host's current date is
refused before anything is collected. The start of the window is its end less
the configured number of hours, in real elapsed time, and is inclusive. The
midnight is the one the host's time zone has on that date, with the offset in
effect then: when it occurs twice the earlier one is the end, and when a change
of offset skips it the first instant after the change is. A date the host's
calendar skipped, or a boundary that cannot be represented, is refused rather
than guessed. The date and the window, once decided, hold for the whole run
however long it takes.

Collecting a date again is not reproducing it. A feed offers only what it
still lists, arXiv still returns at most its configured number of papers per
category, the model answers anew, and the report records when it was actually
generated. The previous report of that date is replaced as a whole only when
the new one is complete.

A collection window must be a positive whole number of hours and must not
extend before the earliest representable UTC datetime when subtracted from
the end of the window. An effective setting outside that range is refused
before collection or summarization, with exit status 1 for a configuration
error or 2 for an invalid command-line option. Rendering a stored report does
not perform that subtraction and retains its positive-integer check.

**The configured window must be applied consistently.** It governs the actual
collection, what the model is told it is looking at, what the HTML says, what
the summary image announces, and what the stored statistics record. Every
source is held to the same start and end, and a run records both in UTC, so
that what it announces names the period itself rather than the hours before
the moment it is read. A report that announces one window and was built from
another is wrong even when every figure in it is right.

**Publication timestamps must be interpreted correctly**, and the host's local
time zone must not silently shorten or lengthen the window. "The last N hours"
must mean N hours on every host.

**The report date is the host's local calendar date.** An unattended run with
no explicit date names the archive directory after the host's own local
calendar date — the day cron actually started it on — not UTC's, which could
otherwise file it a day early or a day late around the date boundary. Whether
an explicit date is today, past or future is decided on that same calendar.
The window collected, and what the stored statistics record as generated, are
held and recorded in UTC regardless.

**arXiv does not announce on weekends.** A run on a Saturday or a Sunday
routinely collects no papers at all. That is an ordinary state and must not look
like a fault.

Nothing a reader submits is an input. The viewer has no form, no upload and no
route that writes.

## 8. The daily process

One run performs the whole sequence, and **generating summary text is not the
end of it**:

1. collect papers and news,
2. absorb the differences between sources into one common form,
3. remove the obvious duplicates,
4. edit the deduplicated entries into topics through the configured backend,
5. with an API-backed backend, group and rank related entries and write Japanese
   headlines, categories and bullets. With `plain`, keep one entry per topic,
   preserve the source language and derive the category from the origin,
6. attach the originating sources to each topic,
7. give each topic an image,
8. store the structured data,
9. generate the HTML report,
10. generate the daily summary image,
11. leave it all readable afterwards.

**A day's report is complete only when the citations, the images, the storage,
the HTML and the image generation have all finished.** A run that summarized
successfully and then failed to store or render has not produced that day's
report.

## 9. Citations

Each topic carries the papers or articles it was built from, and the reader can
follow them to the original.

**A model must never invent a citation URL.** In API-backed modes it is asked
which of the numbered input items a topic rests on. The application looks those
items up in what it actually collected and takes the real URL and title from
there. The model supplies the correspondence and the application supplies the
address. In `plain`, each topic keeps the collected entry's real title and URL
directly.

- A reference to an input item that does not exist is discarded.
- **A topic with no valid citation is not published.** A block of text without a
  traceable origin is worse than one fewer topic.

## 10. Deduplication

Two kinds of duplication exist and they are handled by two different means, on
purpose.

- **Obvious duplication is removed mechanically, before any model is
  involved**: the same URL, or titles that differ only in how they are written.
- **Duplication that requires understanding** — different titles covering the
  same research or event — is handled by API-backed topic editing, which
  compares meaning. `plain` intentionally performs no semantic grouping.

Separating them buys four things: less material sent to an endpoint, a smaller
bill, less distortion of the importance judgement by the same story appearing
repeatedly, and no dependence on a model for a decision that can be made
deterministically.

Where a paper and reporting about it collide, **the paper is kept as the primary
source.**

## 11. Topic editing

Where a model is used, it is not asked to summarize each article separately. It
is given the candidates together and asked to compare them. Its responsibilities
are:

- group papers and articles that are semantically close into one topic,
- read the titles and abstracts,
- write a Japanese headline,
- write Japanese bullet points,
- name a category that suits the content,
- rank the candidates by importance relative to each other,
- reduce them to the number of topics that can be displayed,
- and say which input items each topic rests on.

**An API-backed editor receives a balanced candidate set.** After mechanical
deduplication, at most 60 candidates are sent. The basic allocation is 45 papers
and 15 news articles, each kind taken in its existing order of preference. When
one kind has fewer candidates than its allocation, the unused places go to the
other kind. When fewer than 60 candidates remain, all of them are sent. For
example:

| Papers available | News available | Sent |
|---|---|---|
| 100 | 100 | 45 papers, 15 news |
| 30 | 100 | 30 papers, 30 news |
| 100 | 5 | 55 papers, 5 news |
| 0 | 100 | 0 papers, 60 news |
| 20 | 10 | 20 papers, 10 news |

The selected candidates are presented papers first, then news, and the numbers
the model cites refer to exactly that list. The allocation decides only which
candidates the model can consider. It is not a quota on the report: the model
still chooses up to six topics by importance, and the allocation is not
configurable.

**Importance is relative, not absolute.** It is a ranking within the configured
sources, the configured window and the candidates actually collected — not a
judgement about the AI field as a whole.

**The answer must arrive as validated structure, not prose**, so that nothing
has to be recovered from free text by guesswork, and so that a partial or
malformed answer can be refused rather than published.

## 12. How much is shown

The report is limited to an amount that can be read every day. **These limits
come from what a reader will actually get through, not from what the system
could process.**

| Limit | Value |
|---|---|
| Candidates sent to an API-backed topic editor | 60, allocated 45 papers and 15 news with unused places reassigned |
| Topics in a report | 6 |
| API-backed bullet points per topic | 2 to 4, one sentence each |
| Plain-mode bullet points per topic | 1 to 4, taken mechanically from the source summary |
| Citations kept per topic | 3 |
| Headline length asked from an API-backed editor | within 40 characters |
| Bullet length asked from an API-backed editor | within 60 characters |

Six topics is also what the daily summary image holds, so the report and the
image agree without either being trimmed to fit the other. A stored report with
more than six topics is therefore unreadable as a whole: the viewer answers 404
and `render` fails, rather than drawing six cards beside a longer page.

## 13. Categories

Category labels are chosen to suit the day's content rather than picked from a
fixed list, because the themes that matter change from day to day and a fixed
enumeration would flatten them.

This favours the readability of one day's report. **It does not promise that a
label means the same thing across months**, and long term statistics keyed on
category names are not something this design supports. See section 21.

Colour must follow from the label, and must be stable — the same label always
the same colour, in every report and after every restart.

Where no model is used, the category comes instead from something mechanically
available: the arXiv category for a paper, the feed's origin for an article.

## 14. Illustrations

Every topic carries an image, and there is no state in which one does not.

An image is taken from the paper or the article when a usable one can be
obtained. When it cannot — unreachable, resolving to a non-public address,
malformed or unresolvable as a URL, too large, too small, not decodable — **a
card is drawn locally from the headline and the category instead.**

**The condition of an external site or image is never a condition of the run
succeeding.** A publisher changing its markup degrades the look of a report,
never its availability, and a locally drawn card is a normal outcome rather than
a degraded one.

An HTTP article citation is not fetched for illustration. When no HTTPS
retrieval path yields an image, the normal locally drawn card is used.

An image URL with userinfo is not fetched. A later safe image candidate may be
tried, and otherwise a local card is used. Image credits contain no userinfo.

## 15. Running without a model

The system must remain usable where no summarization API is available. A
**plain** mode produces a daily report without any semantic editing and without
any credential.

Available in plain mode: arXiv collection, RSS and Atom collection, mechanical
deduplication, images, structured storage, HTML generation, the daily summary
image, and browsing what is stored.

Not performed in plain mode: semantic grouping, translation and Japanese
editing, content based category naming, and model ranking. The paper and news
allocation of section 11 does not apply either: plain mode selects the most
recent deduplicated entries by publication time, up to the configured number of
topics.

**A model is not a required dependency of the system.** It is an interchangeable
stage that raises the quality of the topic editing, and everything before and
after it is unchanged by its absence.

A bundled sample goes one step further and builds a complete report without
collecting anything either, so that a fresh clone can be seen working — settings
loading, storage, HTML, images, and the viewer reading the result — with no
external service at all. It must be possible to direct that output somewhere
other than the real archive.

**A custom sample given in the bundled one's place is untrusted input, not a
trusted local file.** A malformed shape — the wrong JSON type at the top
level, a missing or unreal date, entries that are not a list of usable
objects — must fail the command cleanly, the same way a malformed live
answer does, rather than reaching the rest of the pipeline as an uncaught
exception.

## 16. The summarization endpoint

The topic editing backend is interchangeable, and the current design recognizes
three: **plain**, **anthropic-compatible** and **openai-compatible**.

- **A backend names a wire protocol, not a vendor.** An endpoint speaking a
  protocol is regularly neither the company that defined it nor operated by it.
- **One endpoint per run.** Several are not configured at once, and there is no
  automatic failover between them. Selecting a backend is an operator's
  decision, not a recovery mechanism.
- Connection target, credential, model, retry count and timeouts are
  settings. **An explicitly configured connection target must be HTTPS, name
  a usable host, have a valid port when present, and contain no URL
  credentials (userinfo)**. A non-HTTPS, malformed or credential-bearing
  endpoint is a configuration error before anything is collected. Its
  value is never quoted in application logs or errors.
- **A backend's own optional dependency, when it needs one, is checked
  before anything is collected too.** The openai-compatible backend needs
  a package that is not installed by default. Its absence must fail the
  run immediately, the same as a missing credential or an invalid setting,
  not only when summarization begins after collection has already finished.

**Settings are read strictly**: an unknown value stops the run before anything
is collected, rather than being read as the default, because a typo must not
silently send a run that was meant to stay offline through a paid API. A setting
that has been renamed is refused by its old name, with its replacement named,
rather than being quietly read as its successor. The same holds for every
numeric setting: the default is used only when it is unset or blank, and an
explicit value that is not a whole number, or that falls outside the setting's
range, is a configuration error rather than a silent fallback to the default.
This strictness applies to a setting an execution path actually uses. A
malformed or superseded value of a setting it does not use is not that path's
concern, and does not stop it. A malformed value that a valid command line
option replaces is not read either, but a superseded name is refused regardless.

## 17. What is produced

One directory per day, holding at least:

- the structured report data,
- the HTML report,
- its stylesheet,
- the daily summary image,
- one image per topic.

The HTML copy is self contained enough that a day can be published by copying
its directory to a static web server.

## 18. Browsing what is stored

A stored date can be selected and its report read.

**Browsing re-runs nothing**: no collection, no endpoint call, no summary
generation. It works from stored data alone.

**A failed run must not remove what is already there.** Reports stored
successfully before today keep being readable while today's run is broken.

## 19. Failure

The batch runs unattended, so how it fails is part of what it is.

**Continue** — a partial failure that still leaves a usable report:

- some sources could not be read — unreachable, a TLS failure, or an HTTP
  downgrade refused before a plaintext request — but others yielded valid items,
- some external images could not be obtained, including one whose scraped link
  cannot be resolved to a URL,
- some entries lacked a usable publication timestamp and were
  dropped without counting their source as failed,
- some individual topics returned by an API-backed model were malformed.

**Fail** — nothing worth storing was produced:

- no valid item was collected from any source,
- no usable topic survived topic editing,
- an API-backed answer could not be interpreted when an API-backed backend
  was selected,
- storing the report failed,
- a required artifact could not be generated.

An empty report is never written as a success, and no half written report is
left in the archive for any failure the process itself detects and handles -
a generation error, a failed rename, an OS-level publication failure. This is
not a guarantee against the process itself being killed or the host crashing
mid-publish. The staged-replacement design in `doc/BASIC_DESIGN.md` states
exactly what is and is not covered.

**When nothing was collected, the diagnosis must distinguish at least three
cases** — the sources could not be reached, the sources answered and had nothing
in the window, and no source was configured at all — because the operator's next
action differs in each, and one message covering all three leaves them guessing.

Success and failure must be distinguishable by exit status, and the log must
name the cause.

## 20. Records

Each run records how many items were collected, how many remained after
deduplication, how many topics were produced, the model label used for the run
(`plain` when no model is used), the length of its window and its start and
end in UTC, and when it was generated. A report stored before the start and
end were recorded is still read, and shows only the length it holds: neither
instant is inferred for it.

**Full auditability is not a goal.** Why each candidate was accepted or
rejected, and how the model reached its ranking, are not reconstructed or
stored. The record exists to show the scale of a run and what it finished with.

## 21. Non-goals

ai-digest is not a search platform that stores everything and indexes it. None
of the following is a central requirement:

- long term storage of the full text of collected articles,
- a full text search index,
- keyword search over past reports,
- long term statistical analysis over a fixed category scheme,
- complete audit or reproduction of the model's reasoning,
- making the report sufficient so that the original need not be read,
- removing old reports automatically or on a schedule, or enforcing a
  retention period: removal happens only when an operator asks for it.

**What is stored is that day's reading**, and the archive is a sequence of those
days.

## 22. Configuration

Settings are managed in one place, and the summarization settings are one
`SUMMARIZER_*` family rather than one family per vendor — a variable named after
a vendor is also the one other tools read from the environment on their own, so
a value exported for something else could decide where a digest was sent and
what it was billed to.

The settings cover at least: the backend, the credential, the endpoint
base URL, the model, the retry count, the summarization timeout, the
protocol compatibility options, the look back window, the output token
limit, the HTTP timeout, the viewer port, the archive directory, the
sources, and the display limits.

**The main settings can be overridden from the command line for one run**, so
that a change can be tried without editing anything, and a run that overrode
something says so in its log. Credentials are the exception in section 23.
A setting has one effective value, taken from the command line, then the
exported environment, then `.env`, then the default. A valid command line value
makes a malformed value of the same setting in a lower source irrelevant, so it
does not stop the run. A malformed value of any setting the command line did not
replace still does.

**Each execution path depends only on the settings it actually uses.** The
viewer depends on the archive location and its own port. Printing the stored
dates depends on the archive location alone. Rebuilding a stored report or the
bundled sample depends on what they draw with. Only the full
collect-and-summarize run depends on the endpoint settings. A setting outside
that dependency being malformed, missing, or carrying a superseded name must
not stop an execution path that never reads it.

Collector and scraper requests use a network-request limit, while an API-backed
summarization request uses a longer summarization limit, because that wait
covers the writing as well as the network. The summarization limit is the
SDK's HTTP timeout setting for each attempt, not a wall-clock deadline for a
whole attempt, and retries add further attempts and delays. The product of
that limit and the maximum number of attempts is therefore neither a lower nor
an upper bound on the elapsed time, and a scheduled interval longer than it
does not guarantee that the previous run has ended. **Every API request
carries an explicit timeout setting instead of the SDK default.**

## 23. Security

- **Only the batch needs the endpoint credential.** The viewer is built so that
  it does not need one and cannot use one, and its configuration dependency
  does not include it: a credential sitting in the batch's configuration
  source reaches neither the viewer's resolved settings nor its process
  environment.
- **A credential is not passed on the command line**, because a command line is
  readable by every user of the host. It comes from the environment or from a
  local ignored file.
- A file holding a credential has restricted permissions.
- A credential is never committed, never logged at any level, and never quoted
  in an error message, and that includes credentials embedded in a feed URL.
  Its absence is reported as absence.
- A report containing a recognized form of the configured endpoint credential
  is refused before publication. The diagnostic does not quote the credential,
  and an existing report for that date remains unchanged.
- **Where the viewer is exposed, access control belongs to the layer in front of
  it** — TLS, authentication, an address restriction, a VPN — as the environment
  requires. The application provides none of its own.

Further rules follow from rendering other people's text in a browser:

- **Text from outside is material, never instruction.** A feed entry, a scraped
  page, an abstract and a model answer are summarized or stored as data. A
  sentence inside one of them that addresses the system is part of the material.
- **A link is published only when it is an absolute ordinary web URL that names
  a host**, whatever route put it into the archive. A URL with an empty host or
  an invalid port is dropped when collected, and shown as no link when it is
  found in a stored report. An article or paper link containing URL credentials
  (userinfo) is not collected or published. A stored legacy link of that kind
  renders as no link.
- **A request target or redirect that embeds URL credentials is refused.**
  Initial request targets and redirects containing URL credentials are refused
  before the affected request. Refusal messages do not quote the URL.
- **A report date is `YYYY-MM-DD`, written with the ASCII digits `0` to `9`,
  naming a real calendar date, not merely a string of that shape.** A date
  written with full width or other non-ASCII digits is refused, and an archive
  directory so named is not a report. `2026-02-31` is refused exactly as a
  traversal attempt is. A date arriving from a URL is validated before it names
  anything on disk, and a value that fails is refused rather than repaired.
  An explicit date given to the batch is rejected before any work begins,
  not once collection or an API request is already underway. A date given to
  `run` must not be after the host's current date, since that window has not
  happened yet. The demo and the re-rendering of a stored report take any real
  date.

## 24. Operation

The batch runs on a schedule, unattended, and the viewer runs independently of
it. Neither waits on the other.

**A stored report cannot be assumed to be regenerable.** The sources change what
they publish and a model's answer is not deterministic, so a day that must be
kept is kept by backing up the generated data itself, not by planning to rebuild
it later.

**Old reports are removed only when an operator asks.** Over a long time the
archive grows, taking disk space and lengthening the report index, so the batch
offers a manual way to remove reports by age. It is an operation an operator
chooses to run, not a retention period the application enforces.

The following rules apply to age-based removal.

- **Input.** The number of calendar days to keep, ninety by default, a positive
  whole number, and the archive, chosen as every other command chooses it. No
  new setting, environment variable or confirmation prompt is added.
- **What is old.** The host's local date is read once, when the command starts.
  A report dated `d` is old when the host's date less `d` is at least the days
  kept, so the most recent days, today included, and any later date are kept.
  The age of a file, the time a report was generated and the period it
  collected play no part, and neither do gaps between stored dates.
- **What is a report.** Only a real date directory directly under the archive,
  named with a real calendar date, holding a `report.json` that is a regular
  file and that the stored report reader accepts, in any format it accepts.
  Anything else — a corrupt or mismatched report, a staging or backup directory,
  a file, a symbolic link or a directory whose `report.json` is a link — is left
  alone. A mount point at or anywhere below a date directory excludes that
  whole directory, including a same-filesystem bind mount or a mounted file.
  Mounts at the archive or its ancestors do not exclude its reports. No link
  is followed during deletion.
- **Preview first.** Without an explicit request to remove, the command lists
  the archive, the days kept and the old reports, oldest first, with their
  number, and changes nothing. With it, every old report is chosen first, then
  each is checked again and its whole date directory removed, and the command
  says which were removed and how many.
- **Success.** Nothing to remove, a preview and a complete removal all succeed.
  Running it again after a removal succeeds with nothing to remove.
- **Failure.** An archive that is missing, is not a directory or cannot be
  read, an entry that cannot be examined, a mount state that cannot be
  determined from Linux `/proc/self/mountinfo`, and a failed or refused removal
  end the command with exit status `1` and an error naming the cause.
  Removal stops at the first failure, after saying which reports were already
  removed. A mount found during the recheck refuses the removal before deletion
  starts. A candidate that no longer qualifies as a removable report at its
  recheck is refused. The recheck establishes eligibility, not the identity or
  contents of the report selected earlier. A directory whose removal failed
  may be partly removed, and nothing removed is restored.
  A value of days that is not a positive whole number is refused by the command
  line with exit status `2`.
- **What stays as it is.** No endpoint, network, credential, font or batch
  setting is needed, and none can stop it. Every other command, the archive
  format and the viewer stay as they are, and the viewer treats a removed date
  as it treats any date that was never stored.
  It must not run while another command writes to the same archive, and the
  archive's mount layout must remain unchanged throughout the command. These
  are conditions of operation, not locks the command takes.
  A removed report cannot be rebuilt by collecting its date again, so what must
  be kept is backed up first.

**Directories with invalid date names can also be removed on an explicit
request.** This is separate from age-based removal. Only real directories
immediately under the archive whose names are not valid ASCII YYYY-MM-DD
calendar dates qualify, regardless of their contents. Valid date names,
including future dates, files, symbolic links, internal staging and backup
directories, and any directory with a mount at or below it are kept. The
filesystem root is refused, including its bind mounts. The archive path is
resolved according to the filesystem, and an unresolved path is refused.
The archive must be dedicated to ai-digest because clean can remove other
non-date directories. The preview lists the candidates in name order without
changing anything. Explicit removal checks each candidate again,
stops at the first failure and reports the removed and
unattempted directories. The same success and failure conventions as for
age-based removal apply. No link is followed during removal. This operation
needs only the archive setting, runs offline and is never scheduled. It must
not run alongside any writer of the same archive, and the archive and mount
layout must remain unchanged during the operation.

## 25. Tests

The suite runs offline: no network, no credential, no local configuration file,
and nothing in the archive is touched. A passing suite says nothing about the
sources or the endpoint being reachable, and must not be read as if it did.

## 26. Simplicity

The system is one person's daily batch job and a page to read it on, and should
stay that size. Not wanted: a database, a queue, a scheduler beyond the system
one, a client side framework, a build step, an account system, or a second
archive format. Every dependency earns its place, and one that only an optional
route or a documentation helper needs is not installed by default.

A new source of material is the one extension the design invites, and it must
stay a change that touches collection and nothing else: **what a topic looks
like is not a property of where its material came from.**

## 27. Acceptance conditions

1. A run on a fresh clone with no credential produces a complete report, and the
   bundled sample produces one with no network at all.
2. A run collects, deduplicates, edits into topics, cites, illustrates, stores
   and renders, and exits with a success status only when all of that finished.
3. A run that collected nothing fails, and its message distinguishes unreachable
   sources, an empty window, and no source configured.
4. A run whose sources partly failed still produces a report and says which
   failed.
5. Every topic in every report has at least one valid citation, at least one
   bullet point, and an image.
6. No citation URL in any report originates from a model rather than from
   collected data.
7. The configured window is the one applied, named in the request, shown in the
   HTML and the image, and recorded in the statistics.
8. The window means the same number of hours regardless of the host's time zone.
   A past report date collects the hours before the midnight after it on the
   host's calendar, a future one is refused, and today or no date collects the
   hours before the run.
9. A misconfigured endpoint stops the run before anything is collected, and a
   setting from before a rename is refused by name.
10. The viewer serves the whole archive with no credential and no outbound
    access available, and keeps serving the previous day while a run fails.
11. A corrupt stored report does not break the viewer.
12. No credential appears in any log line, error message, report or committed
    file.
13. A stored day can be re-rendered without calling any endpoint.
14. The whole test suite passes offline.
15. A run with no source setting collects from the five default arXiv categories
    and the seven default feeds, and a source that fails alone does not stop it.
16. With enough of both kinds collected, an API-backed editor is sent 45 papers
    and 15 news articles. When fewer of one kind are available, the unused
    places go to the other. The `plain` backend ignores this allocation.
17. A link, request target, redirect or image URL that carries URL credentials
    (userinfo) is neither collected, requested nor published, and no log line
    or error message quotes it.
18. Asked to remove old reports, the batch lists the stored reports older than
    the days kept, ninety by default, oldest first, and changes nothing unless
    removal is asked for explicitly. It then removes those date directories
    whole and nothing else, exits `0` when there is nothing to remove, and
    exits `1`, naming what it already removed, when the archive cannot be read
    or a removal fails.
19. Asked to clean invalid date directories, the batch lists only qualifying
    directories in name order and changes nothing unless explicitly asked to
    remove them. Removal leaves every valid date, reserved directory, file,
    symbolic link and mounted subtree protected, and exits `1` on an unsafe
    archive, an inspection failure or a failed or refused removal.
