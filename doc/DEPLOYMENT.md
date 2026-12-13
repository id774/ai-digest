# Debian Deployment

This guide deploys ai-digest on Debian: the read only viewer behind nginx and
HTTPS, and the daily batch under cron. Run the commands from an account with
`sudo` access.

The two processes share nothing but `DATA_DIR`. The batch writes it and exits.
The viewer reads it and never calls an API. That separation is what this guide
installs, and it is why a failed batch leaves yesterday's report on the site.

## Before you begin

Prepare these values first:

- A DNS name whose `A` or `AAAA` record points to the server
- A credential, base URL and model for the configured API-backed summarization
  endpoint, unless the host is to run `SUMMARIZER_BACKEND=plain`
- A TLS certificate for the DNS name
- A decision about who may read the archive: nobody outside, Basic
  authentication, an IP range, or a VPN

Allow inbound TCP ports 80 and 443, and outbound HTTPS to `export.arxiv.org`,
to the configured feeds, to the publisher sites the scraper visits and to the
API endpoint. Do not expose gunicorn's port to another host.

## Install the service

Install the required packages:

```sh
sudo apt update
sudo apt install nginx git python3 python3-venv python3-pip fonts-noto-cjk
```

`fonts-noto-cjk` is not optional in practice. The images contain fixed Japanese
labels, and API-backed reports also contain Japanese topic text. Plain-mode
titles and bullets retain their source language. Without a CJK font the
Japanese text in the generated cards and composite summary image may appear
as empty boxes. The HTML report is unaffected by the image font setting.

Create an unprivileged account and install the repository:

```sh
sudo adduser --system --group --home /opt/ai-digest ai-digest
sudo -u ai-digest git clone https://github.com/id774/ai-digest.git /opt/ai-digest
cd /opt/ai-digest
sudo -u ai-digest python3 -m venv .venv
sudo -u ai-digest .venv/bin/pip install --upgrade pip
sudo -u ai-digest .venv/bin/pip install -r requirements.txt
```

`SUMMARIZER_BACKEND=openai-compatible` additionally needs the `openai` package.
It is deliberately absent from `requirements.txt` so that this optional backend
does not add its client dependency to a default installation:

```sh
sudo -u ai-digest .venv/bin/pip install openai
```

Create the environment file and edit it:

```sh
sudo -u ai-digest cp .env.example .env
sudo chmod 600 .env
sudo -u ai-digest sensible-editor .env
```

At minimum set one credential — `SUMMARIZER_API_KEY`, or
`SUMMARIZER_AUTH_TOKEN` with `SUMMARIZER_BASE_URL` for a compatible endpoint.
Set `SUMMARIZER_BACKEND=plain` instead to run without any credential at all, at
the cost of translation and clustering. A host upgraded from an earlier release
must unset the `ANTHROPIC_*` and `OPENAI_*` variables wherever they were
exported: `cli.py run` refuses to start while one of them is present and names
its replacement. In this deployment, `.env` supplies the batch settings. The
viewer unit supplies `DATA_DIR` and `PORT` directly. `config.py` may parse
`.env` for the viewer, but its scoped loader ignores endpoint settings, so a
stale legacy name here stops only the batch, never the site. Every setting is
listed in [`.env.example`](../.env.example) and under
[Configuration](../README.md#configuration).

`chmod 600` is part of the step rather than an afterthought. The file holds a
credential and is read by one service user. `.env` is ignored by Git and must
never be committed.

Give the archive a home. The default `DATA_DIR` is `data/reports` under the
installation directory, which the service user already owns. Point it elsewhere
when the archive belongs on another volume:

```sh
sudo -u ai-digest mkdir -p /opt/ai-digest/data/reports
```

Run the offline checks, then build a report without making an API call:

```sh
sudo -u ai-digest .venv/bin/python cli.py --version
sudo -u ai-digest .venv/bin/python -m unittest discover -s tests
sudo -u ai-digest .venv/bin/python cli.py demo
sudo -u ai-digest .venv/bin/python cli.py list
```

`demo` builds a report from the sample bundled in the repository: it collects
nothing, calls no API and needs no key, so it confirms the installation, the
font and `DATA_DIR` before a credential is involved. `list` printing a date is
the success condition. See [`DEMO.md`](DEMO.md).

## Start the viewer

Review [`deploy/ai-digest.service`](../deploy/ai-digest.service) before copying
it. Its user and paths must match the installation. The unit sets `DATA_DIR`
and `PORT` directly in its `Environment=` lines. Those exported values take
precedence over matching `.env` entries, and the viewer's scoped loader ignores
batch-only settings. `ExecStart` binds gunicorn to that same `PORT` rather than
a separate literal. If the default port 3000 is unavailable, change `PORT`
in the unit. Use the same port in the nginx `proxy_pass` directive and in
all loopback health check commands below.

```sh
sudo cp deploy/ai-digest.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ai-digest
sudo systemctl status ai-digest
curl --fail --silent http://127.0.0.1:3000/healthz
```

The expected health response is `ok`. It reads no report and calls no API, so
it answers even on a host whose archive is empty.

Read startup and request errors with:

```sh
sudo journalctl -u ai-digest --since today
```

The viewer needs no credential, and its unit is not given one:
`load_viewer_config()` resolves only `DATA_DIR` and `PORT`. `config.py` may
parse `.env` into a plain dictionary, but settings outside the viewer's scope
are neither exported into its process environment nor stored in its Config.
The sample systemd unit supplies `DATA_DIR` and `PORT` directly, so a batch
credential in `.env` is not part of the viewer's effective configuration. A
viewer that cannot reach the API cannot make a request.

## Schedule the batch

The batch is not a systemd service. It runs once, writes one day and exits, and
cron is what says when.

```sh
sudo mkdir -p /var/log/ai-digest
sudo chown ai-digest:ai-digest /var/log/ai-digest
sudo -u ai-digest crontab deploy/ai-digest.cron
sudo -u ai-digest crontab -l
```

[`deploy/ai-digest.cron`](../deploy/ai-digest.cron) runs `cli.py run` at 06:30
local time. The cron entry deliberately:

- It `cd`s into the installation directory first, because `.env` is found
  relative to the repository root and cron loads no profile.
- It redirects both stdout and stderr into `/var/log/ai-digest/run.log`, so
  cron has no output left to mail regardless of `MAILTO`. Watch that log file
  (or the batch's exit status) to notice a broken feed or an expired key
  without anyone watching the site.

Run it once by hand before trusting the schedule. An API-backed backend starts
one summarization request before any configured SDK retry. `plain` starts none:

```sh
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py run'
```

A second run for the same date replaces that day's report rather than appending
to it, so repeating the command is safe.

## Configure nginx and TLS

Edit a copy of [`deploy/ai-digest.conf`](../deploy/ai-digest.conf) before
enabling it. Replace the server name and the certificate paths with real values.
If the unit uses a port other than 3000, use that port in the upstream address
in proxy_pass.

```sh
sudo cp deploy/ai-digest.conf /etc/nginx/sites-available/ai-digest.conf
sudo sensible-editor /etc/nginx/sites-available/ai-digest.conf
sudo ln -s /etc/nginx/sites-available/ai-digest.conf /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

The sample assumes a certificate already exists and redirects port 80 to HTTPS.
Debian's Certbot packages can obtain and renew one when that is preferred.
Follow the certificate provider's current instructions rather than copying an
old command. Run `nginx -t` before every reload.

## Restrict access

The archive is a read only site with no login and no form. Decide who may read
it before it is published, because the reports quote and link the sources they
were built from.

- **Nobody outside**: bind gunicorn to `127.0.0.1` and reach it over an SSH
  tunnel or a VPN. Then no nginx block is needed at all.
- **Basic authentication**: uncomment the `auth_basic` directives inside the
  sample's active `location /`. Create the file with
  `htpasswd -c /etc/nginx/ai-digest.htpasswd NAME`.
- **An IP range**: uncomment the `allow`/`deny` directives inside the same
  `location /` instead.

Whichever is chosen, gunicorn keeps listening on `127.0.0.1` only, so the
restriction cannot be walked around by addressing the port directly.

## Verify the complete path

```sh
curl --fail --silent http://127.0.0.1:3000/healthz
curl --fail --silent -o /dev/null https://digest.example.net/
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py list'
```

Then open the site and follow a date from the archive index. A report page shows
the composite image first and one card per topic. Cards whose illustration is a
generated card rather than a scraped image are expected: scraping is best
effort, and a publisher changing its markup degrades the look of a report, never
its availability.

## API integration

### What the batch asks of the endpoint

The `anthropic-compatible` backend calls the Messages API with a tool
named `build_report`, and reads the answer from the `tool_use` block.
An Anthropic-compatible endpoint must therefore support `tools` and
return `tool_use` responses. Being compatible with the Messages API is
not enough on its own.

Where an endpoint differs, the difference is a setting rather than a code path:

| Setting | For an endpoint that |
|---|---|
| `SUMMARIZER_TOOL_CHOICE_MODE=any` | drops a named `tool_choice` but honours a demand for some tool |
| `SUMMARIZER_TOOL_CHOICE_MODE=auto` | honours neither, and must be asked through the prompt |
| `SUMMARIZER_THINKING_MODE=disabled` | thinks until the output budget is gone and never reaches the tool call |
| `SUMMARIZER_TEXT_JSON_FALLBACK=enabled` | writes the right JSON as text instead of calling the tool |
| `SUMMARIZER_BACKEND=openai-compatible` | is more reliable over Chat Completions than over the Messages API |

Change one setting per run, so that the run which succeeds says which setting
did it. [When the endpoint returns no tool
call](../README.md#when-the-endpoint-returns-no-tool-call) gives the order to
try them in.

### Request budget

With an API-backed backend, one `cli.py run` starts one summarization request
and configured SDK retries may add requests. With `plain`, it starts none.

| What | Requests |
|---|---:|
| One `cli.py run` with `anthropic-compatible` or `openai-compatible` | 1 initial request |
| One `cli.py run` with `plain` | 0 |
| Each SDK retry (`SUMMARIZER_MAX_RETRIES`, default 2) | 1 more |
| `cli.py demo`, `cli.py render`, `cli.py list` | 0 |
| Every page of the viewer | 0 |

`SUMMARIZER_MAX_RETRIES=0` makes a run cost exactly one request, which is what
comparing two endpoint settings needs on a plan that counts them.

Collection, deduplication, image scraping, the fallback cards and the composite
image all run without an API key. Only the summarization stage calls the API,
which is why `SUMMARIZER_BACKEND=plain` removes the cost entirely.

### Timeouts

`SUMMARIZER_TIMEOUT` (default 180 seconds) is the SDK HTTP timeout setting
for each summarization attempt, not a complete-attempt wall-clock deadline.
The read timeout limits the wait for each incoming chunk, so one attempt can
run longer while data continues arriving. `SUMMARIZER_MAX_RETRIES` (default 2)
counts retries after the initial attempt. `0` means no retries. There can be
at most `SUMMARIZER_MAX_RETRIES + 1` attempts. The expression
`SUMMARIZER_TIMEOUT * (SUMMARIZER_MAX_RETRIES + 1)` is the sum of the nominal
attempt timeout settings, not an elapsed-time floor or ceiling. Early
completion, SDK backoff, jitter, `Retry-After` and other stages of the run
prevent it from bounding the total time. A cron interval longer than that
expression does not guarantee that the previous run has ended. Do not rely
on the interval alone to prevent overlapping runs.
`HTTP_TIMEOUT` (default 60 seconds) is a separate limit and applies to the
collectors and the scraper, whose requests are many and short.

### Calling ai-digest from another system

ai-digest exposes no JSON API. The viewer's routes return HTML and images and
are not a contract.

What is stable is the archive on disk. `data/reports/<date>/report.json` holds
the topics, the sources and the run statistics, and `index.html` in the same
directory is self contained, so one day can be published by copying its
directory to any static web server. Read the files. Do not scrape the viewer.

## Routine operations

After changing Python code, pull and restart the viewer. The batch picks up the
change at its next run:

```sh
cd /opt/ai-digest
sudo -u ai-digest git pull
sudo systemctl restart ai-digest
```

After changing dependencies, install them before restarting:

```sh
sudo -u ai-digest .venv/bin/pip install -r requirements.txt
sudo systemctl restart ai-digest
```

In this deployment, changing batch settings in `.env` never requires
restarting the viewer: its unit supplies `DATA_DIR` and `PORT` directly, and
settings outside the viewer's scope are not used by it. The batch reads `.env`
on every run, so it needs no restart step of its own either. Changing
`DATA_DIR` or `PORT` in the unit's `Environment=` lines requires
`systemctl daemon-reload` followed by a restart. If PORT changes, update the
nginx upstream address and the loopback health check URL to match. Changing
the nginx block requires `nginx -t` and a reload.

**Rotate the API key** by replacing it in `.env`. The viewer does not use the
key: although `config.py` may parse `.env`, the credential is outside the
viewer scope and is neither exported nor stored in its Config. Nothing needs
restarting on the viewer's account. The next batch run is the first thing that
exercises the new key, so run `cli.py run` by hand to confirm it rather than
waiting for cron. Never put a key on a command line: `ps` is readable by every
user of the host, which is why no credential has a command line option.

**Rotate the batch log.** `deploy/ai-digest.cron` appends to
`/var/log/ai-digest/run.log`, which nothing truncates on its own:

```sh
sudo tee /etc/logrotate.d/ai-digest >/dev/null <<'EOF'
/var/log/ai-digest/run.log {
    weekly
    rotate 8
    compress
    missingok
    notifempty
    create 0640 ai-digest ai-digest
}
EOF
```

**Back up `DATA_DIR`.** It is the archive, and nothing else holds it: a report
is not reproducible after the fact, because the feeds have moved on and the
model would answer differently. Collecting a past date again, described under
[When a run fails](#when-a-run-fails), writes a new report for that day.
It does not bring the earlier one back, and it replaces it once it succeeds.
Set `archive_dir` to the absolute path of the archive actually used by the
batch and the viewer. The example uses the default installation path. Run the
backup when no command is writing to the archive. The backup destination is
owned by root, so this command uses elevated privileges only for the backup.

```sh
archive_dir=/opt/ai-digest/data/reports
sudo sh -c 'umask 077; tar czf "$1" -C "$2" .' sh \
    "/var/backups/ai-digest-$(date +%F).tar.gz" "$archive_dir"
```

The archive contains the contents of `DATA_DIR`. Restore them into the
intended archive directory, not into a fixed path relative to the clone.
Preserve the ownership and permissions required by the batch and viewer.

Back up `.env` securely as well. The virtual environment and the clone are both
reproducible and need no backup.

**Roll back** by checking out the previous revision and restarting. Reports
already written are not touched by a rollback. `cli.py render DATE` redraws one
from its stored JSON when a rendering change has to be undone in place.

**Prune old reports** by hand when the archive has grown more than you want to
keep. Look at what would go first, then delete it:

```sh
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py prune'
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py prune --apply'
```

The first command only lists the reports older than the days kept, 90 by
default or `--keep-days N`, counted on the host's local calendar with today
included. The second deletes the selected date directories. A mount at or
below a date directory excludes that whole report, including bind mounts and
mounted files.
Prune needs readable Linux `/proc/self/mountinfo` to check that boundary.
It makes no API request and costs nothing. Deletion cannot be undone, and
collecting a date again does not bring its report back, so take the backup
above first if any of those reports must be kept.
Run it at a time when the scheduled batch is not running and no `run`, `demo`,
`render`, `clean` or other `prune` is writing to the archive, because nothing
locks the archive against two commands writing to it at once. Keep the
archive's mount layout unchanged throughout the command. Prune does
not lock the mount namespace.
The viewer can keep serving meanwhile. Pruning is not meant to be scheduled: it
is run when an operator decides to.

**Clean invalid date directories** by hand if a dedicated report archive
contains directories with invalid date names. Preview first, then remove:

```sh
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py clean'
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py clean --apply'
```

The command keeps valid date names, files, symbolic links, internal staging
and backup directories, and any directory with a mount at or below it. Other
non-date directories may be removed, including manually created backup
folders. Use only a dedicated archive and back up anything that must be kept.
The filesystem root is refused, including a bind mount of it. An archive path
that cannot be resolved through the filesystem is refused. As with `prune`,
keep the archive and mount layout unchanged, run no concurrent archive writer,
and run the command only when an operator chooses to. It needs no API or
network access.

## When a run fails

The batch says why in its log and exits `1`. The following failures are worth
telling apart before reaching for a setting:

- **`no entry collected`** — the sources were reached and had nothing recent,
  or could not be reached at all. The message distinguishes the two. arXiv
  announces nothing on weekends, so this is expected on a Saturday and a Sunday.
- **`summarization failed`** — the request was made and did not produce a
  report. The `api response:` line logged next to it carries the stop reason and
  the block types, which is what decides the next setting to try.
- **`the model returned no usable topic`** — the response was received,
  but no usable topic remained after validation. Read it with `--verbose`,
  which dumps the whole response body.

`cli.py render DATE` and `cli.py demo` never call the API, so they are the cheap
way to test everything downstream of the summarizer while it is being sorted
out. [When something fails](../README.md#when-something-fails) lists the exit
codes and the log lines in full.

Once the cause is fixed, a day whose scheduled run failed can be collected
again by naming it, with the window length the schedule uses:

```sh
sudo -u ai-digest sh -c 'cd /opt/ai-digest && .venv/bin/python cli.py run --date 2026-12-02 --lookback-hours 24'
```

A past date collects the `LOOKBACK_HOURS` before the midnight after it in the
host's time zone, that midnight excluded: on a host in Japan, 2026-12-02 00:00
up to 2026-12-03 00:00 JST. Today's date, or none, collects the hours before the
run as the schedule does, and a later date is refused. The report of that date
is replaced as a whole only when the new one is complete, and a failure leaves
whatever it held, and every other date, as it was. The result is what the
sources still offer for that day, which may be less than they offered then: a
feed drops older articles, and arXiv still returns at most
`ARXIV_MAX_RESULTS` papers per category. Take a backup first if the report
already stored for that date must be kept.
