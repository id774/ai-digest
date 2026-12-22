#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# cli.py: Daily batch entry point of ai-digest
#
#  Description:
#  This script runs the daily pipeline of ai-digest:
#
#      collect (arXiv API + news RSS)
#        -> deduplicate by title similarity
#        -> edit into topics with the configured topic-editing backend
#        -> resolve one image per topic (scrape, else generate)
#        -> build report.json, the images and the HTML in a staging
#           directory, then publish it as the report under DATA_DIR
#
#  It is meant to be started once a day from cron, and is independent
#  from the Flask viewer: the viewer only reads what this script wrote,
#  so a failed run never takes the site down, and a run that fails
#  while building or publishing a report leaves the previously stored
#  report, if any, exactly as it was.
#
#  The 'demo' command stores a report built from the sample bundled in
#  ai_digest/demo, skipping collection and summarization, so that the
#  viewer has something to show before an API key is configured.
#
#  The 'prune' command removes old reports when the operator asks for
#  it. It lists reports older than the retention period and changes nothing
#  unless --apply is given. It is never run by the pipeline itself.
#
#  The 'clean' command lists directories with invalid date names and
#  removes them only with --apply, independently of report age.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Every setting of config.py can also be given as an option except
#  SUMMARIZER_API_KEY and SUMMARIZER_AUTH_TOKEN, which are deliberately
#  excluded from the command line, and PORT, which only the viewer reads.
#  Each option overrides the environment and .env for one invocation:
#
#      python cli.py run --lookback-hours 72
#
#  Usage:
#      python cli.py run [--date YYYY-MM-DD] [--no-images] [OVERRIDE ...]
#                        [--verbose]
#      python cli.py demo [--date YYYY-MM-DD] [--input FILE]
#                         [OVERRIDE ...] [--verbose]
#      python cli.py render DATE [OVERRIDE ...] [--verbose]
#      python cli.py list [--data-dir DIR] [--verbose]
#      python cli.py prune [--keep-days N] [--apply] [--data-dir DIR]
#                          [--verbose]
#      python cli.py clean [--apply] [--data-dir DIR] [--verbose]
#      python cli.py -h | --help
#      python cli.py -v | --version
#
#  Options:
#  - run
#      Execute the whole pipeline and store a new report.
#  - demo
#      Store a report built from the sample shipped in ai_digest/demo,
#      without collecting anything and without calling the API. Use it
#      to see a finished report before configuring a key.
#  - render DATE
#      Rebuild the HTML and the summary image of a stored report,
#      without collecting or calling the API again.
#  - list
#      Print the dates of the stored reports.
#  - prune
#      List the stored reports older than --keep-days calendar days,
#      counted on the host's local calendar with today included, and
#      delete their date directories only when --apply is given. It
#      needs no API, no network and no setting other than DATA_DIR.
#  - clean
#      List non-date directories in the dedicated archive, excluding
#      reserved names, links and mounts. Remove candidates only with --apply.
#  - --keep-days N
#      Calendar days of reports 'prune' keeps, today included. A
#      positive whole number, 90 by default.
#  - --apply
#      Make 'prune' or 'clean' delete what it lists. Without it, nothing
#      changes.
#  - --date YYYY-MM-DD
#      Date the report is filed under. Defaults to today in the host's
#      local time zone for 'run', and to the date recorded in the
#      sample for 'demo'. For 'run' it also selects what is collected:
#      today, or no date, collects the LOOKBACK_HOURS up to the start
#      of the run, both ends included. A past date collects the
#      LOOKBACK_HOURS up to the midnight after it in the host's time
#      zone, that midnight excluded, so a day missed by a failed run
#      can be collected again later, as far as the sources still offer
#      it. A date after today on the host's calendar is refused.
#  - --input FILE
#      Sample used by 'demo' instead of the bundled one.
#  - --no-images
#      Skip the scraping stage and generate every topic card locally.
#      Useful for a quick run or on a host without outbound access to
#      the publisher sites.
#  - --verbose
#      Log at debug level instead of info.
#
#  Setting overrides, each naming the variable it replaces:
#  - Any command: --data-dir DIR (DATA_DIR)
#  - 'run', 'demo' and 'render': --font-path PATH (AI_DIGEST_FONT_PATH)
#  - 'run' and 'demo': --max-topics N (MAX_TOPICS)
#  - 'run' only:
#      --lookback-hours N (LOOKBACK_HOURS)
#      --arxiv-categories LIST (ARXIV_CATEGORIES)
#      --arxiv-max-results N (ARXIV_MAX_RESULTS)
#      --news-feed-urls LIST (NEWS_FEED_URLS), every non-empty item
#          must be an absolute HTTPS URL
#      --summarizer-backend NAME (SUMMARIZER_BACKEND)
#      --summarizer-model NAME (SUMMARIZER_MODEL)
#      --summarizer-base-url URL (SUMMARIZER_BASE_URL)
#      --summarizer-max-retries N (SUMMARIZER_MAX_RETRIES)
#      --summarizer-thinking-mode MODE (SUMMARIZER_THINKING_MODE)
#      --summarizer-tool-choice-mode MODE
#          (SUMMARIZER_TOOL_CHOICE_MODE)
#      --summarizer-text-json-fallback MODE
#          (SUMMARIZER_TEXT_JSON_FALLBACK)
#      --max-output-tokens N (MAX_OUTPUT_TOKENS)
#      --summarizer-timeout SECONDS (SUMMARIZER_TIMEOUT)
#      --http-timeout SECONDS (HTTP_TIMEOUT)
#      --user-agent STRING (USER_AGENT)
#
#  SUMMARIZER_API_KEY and SUMMARIZER_AUTH_TOKEN have no option on
#  purpose: a command line is readable by every user of the host, so a
#  credential belongs in the environment or in .env.
#
#  Exit Codes:
#  - 0: The command completed.
#  - 1: The command failed, for example because no entry was collected,
#       because no topic could be built, because the credential is
#       missing, because SUMMARIZER_BACKEND,
#       SUMMARIZER_THINKING_MODE or SUMMARIZER_TOOL_CHOICE_MODE holds
#       an unknown value, because the effective NEWS_FEED_URLS holds a
#       non-HTTPS item, because a setting this project no longer
#       reads is still exported, or because 'prune' or 'clean' could not
#       read the archive or remove a directory.
#  - 2: The command line was rejected, for example because an option
#       expecting a positive number received something else, or because
#       'run --date' names a date after today on the host's calendar.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt
#  - SUMMARIZER_API_KEY or SUMMARIZER_AUTH_TOKEN must be set for the
#    'run' command, unless SUMMARIZER_BACKEND=plain is used
#
#  Version History:
#  v3.0 2026-12-22
#       Show log levels in brackets and display WARNING as WARN, which
#       changes the format of every log line.
#  v2.9 2026-12-13
#       Refuse publication of reports containing a recognized endpoint
#       credential.
#  v2.8 2026-12-04
#       Add a separate manual command to clean invalid date directories.
#  v2.7 2026-12-03
#       Redact endpoint credentials echoed in run logs and API errors, and
#       distinguish invalid stored collection lengths from demo reports.
#  v2.6 2026-12-02
#       Align run --date with its collection window, refusing future dates,
#       an incompatible change, and add manual pruning of old reports.
#  v2.5 2026-11-15
#       Reject --lookback-hours outside the UTC datetime range, an incompatible
#       change to accepted option values.
#  v2.4 2026-11-11
#       Redact summarizer endpoint URL values in override logs.
#  v2.3 2026-11-07
#       Skip environment settings the command line replaces, an incompatible
#       change to how a setting is resolved: a lower invalid value is ignored.
#  v2.2 2026-09-23
#       Incompatible: use host-local implicit dates and number-only --version.
#       Also preflight openai and trim SUMMARIZER_BASE_URL.
#  v2.1 2026-09-22
#       Incompatible: normalize scalar overrides: trim, clear blanks and
#       lower-case tokens. Stop recording demo lookback_hours.
#  v2.0 2026-09-12
#       Incompatible: reject --max-topics values above the six-topic limit.
#  v1.9 2026-09-08
#       Incompatible: reject non-HTTPS --news-feed-urls values.
#  v1.8 2026-09-06
#       Incompatible: scope configuration and reject invalid dates and
#       unusable explicit font paths before work begins.
#  v1.7 2026-09-06
#       Stage 'run', 'demo' and 'render' reports and publish them only
#       once complete, instead of writing the date directory in place.
#  v1.6 2026-09-05
#       Incompatible: require SUMMARIZER_BASE_URL on openai-compatible
#       instead of allowing the SDK default endpoint.
#  v1.5 2026-08-05
#       Name the endpoint options and settings after the summarization stage instead of a vendor: --anthropic-* and --openai-* become one
#       --summarizer-* set, matching the SUMMARIZER_* variables they override, and one credential serves whichever backend is selected.
#  v1.4 2026-08-05
#       Bound the summarization request with SUMMARIZER_TIMEOUT, and check it before anything
#       is collected, so that an endpoint which never answers cannot hold a nightly run open.
#  v1.3 2026-08-04
#       Accept every non-credential setting as a CLI option, and record the
#       lookback window so 'render' redraws with the matching period.
#  v1.2 2026-08-03
#       Pass the look back window to the summarizers and to the summary image, so that both describe the period actually collected.
#       Report why a run collected nothing, distinguishing sources that could not be reached from sources that offered nothing recent.
#  v1.1 2026-08-02
#       Reject an unknown SUMMARIZER_BACKEND before collecting anything, and run
#       the OpenAI-compatible backend when selected.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import argparse
import json
import logging
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional

from ai_digest import CollectionResult, Topic, __version__, demo
from ai_digest.analyzer import openai_compat, plain, summarizer
from ai_digest.collectors import arxiv, news_rss
from ai_digest.dedup import deduplicate
from ai_digest.images import fallback, resolver
from ai_digest.render import build, compose_image
from ai_digest.storage import (ReportPublicationError, copy_existing_report,
                               is_valid_date, list_dates, load_report,
                               prunable_dates, prunable_invalid_dates,
                               publication_workspace,
                               remove_invalid_date_directory, remove_report,
                               report_dir, stored_collection_window,
                               write_report_json)
from config import (BASE_DIR, DEFAULT_USER_AGENT, LOOKBACK_HOURS_RANGE,
                    MAX_REPORT_TOPICS, SUMMARIZER_BACKENDS,
                    SUMMARIZER_TEXT_JSON_FALLBACK_MODES,
                    SUMMARIZER_THINKING_MODES, SUMMARIZER_TOOL_CHOICE_MODES,
                    Config, is_usable_font_path, load_clean_config,
                    load_demo_config, load_list_config, load_render_config,
                    load_run_config, max_lookback_hours, split_csv,
                    validated_news_feed_urls)

logger = logging.getLogger("ai_digest.cli")

# Config fields an option may replace. Every option is named after the
# field it sets, so argparse stores it under that name and no table of
# its own is needed. An option left out stays None and changes nothing.
OVERRIDABLE_FIELDS = (
    "summarizer_base_url",
    "summarizer_model",
    "summarizer_thinking_mode",
    "summarizer_tool_choice_mode",
    "summarizer_text_json_fallback",
    "summarizer_max_retries",
    "max_output_tokens",
    "summarizer_timeout",
    "summarizer_backend",
    "arxiv_categories",
    "arxiv_max_results",
    "news_feed_urls",
    "lookback_hours",
    "max_topics",
    "font_path",
    "data_dir",
    "http_timeout",
    "user_agent",
)

# Hours on either side of a local midnight at which the offsets in
# effect around it are read. A UTC offset is at most a day, so every
# offset that can make the host's clock read that midnight is seen.
MIDNIGHT_PROBE_HOURS = 26


def configure_logging(verbose: bool) -> None:
    """ Send timestamped logs to stderr, quiet enough for cron. """
    # Display WARNING as WARN here rather than at import time, because
    # the name applies to the whole process.
    logging.addLevelName(logging.WARNING, "WARN")
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )
    # The HTTP stack is chatty at debug level and adds nothing here.
    logging.getLogger("urllib3").setLevel(logging.WARNING)


class _CredentialLogFilter(logging.Filter):
    """ Redact the resolved endpoint credentials from emitted log records. """

    def __init__(self, *credentials: Optional[str]) -> None:
        super().__init__()
        variants = set()
        for credential in credentials:
            if not credential or not credential.strip():
                continue
            for value in (credential, credential.strip()):
                if not value:
                    continue
                for text in (value, "Bearer " + value):
                    variants.add(text)
                    variants.add(repr(text)[1:-1])
                    variants.add(repr(text.encode(
                        "utf-8", errors="surrogatepass"))[2:-1])
                    for ascii_only in (True, False):
                        encoded = json.dumps(
                            text, ensure_ascii=ascii_only)[1:-1]
                        variants.add(encoded)
                        variants.add(json.dumps(
                            encoded, ensure_ascii=ascii_only)[1:-1])
        # A log can use repr() on an already serialized response. Account for
        # either quote delimiter, as surrounding text can change repr's choice.
        for text in tuple(variants):
            displayed = repr(text)
            quote = displayed[0]
            other = '"' if quote == "'" else "'"
            escaped = displayed[1:-1]
            variants.add(escaped)
            variants.add(escaped.replace("\\" + quote, quote)
                         .replace(other, "\\" + other))
        # Match longer forms first, treating credential characters literally.
        ordered = sorted(variants, key=lambda value: (-len(value), value))
        self._pattern = (re.compile("|".join(map(re.escape, ordered)))
                         if ordered else None)

    def filter(self, record: logging.LogRecord) -> bool:
        """ Keep the record, with sensitive values removed before emission. """
        if self._pattern is None:
            return True
        try:
            message = record.getMessage()
            exception = record.exc_text
            if record.exc_info and not exception:
                exception = logging.Formatter().formatException(record.exc_info)
            stack = record.stack_info
        except Exception:
            # Logging's own formatting error output can expose the original args.
            message = "log record could not be formatted"
            exception = stack = None
        record.msg = self._pattern.sub("<redacted>", message)
        record.args = ()
        record.exc_text = (self._pattern.sub("<redacted>", exception)
                           if exception else exception)
        record.exc_info = None
        record.stack_info = (self._pattern.sub("<redacted>", stack)
                             if stack else stack)
        return True

    def contains_credential(self, value: Any) -> bool:
        """ Return True when a report value contains a credential form. """
        if self._pattern is None:
            return False
        if isinstance(value, str):
            return self._pattern.search(value) is not None
        if isinstance(value, dict):
            return any(self.contains_credential(item)
                       for item in value.values())
        if isinstance(value, (list, tuple)):
            return any(self.contains_credential(item) for item in value)
        return False


@contextmanager
def _redact_run_logs(*credentials: Optional[str]) -> Iterator[None]:
    """ Protect run log handlers, including handlers added by SDKs. """
    log_filter = _CredentialLogFilter(*credentials)
    handlers = []
    previous_factory = logging.getLogRecordFactory()

    def protect(handler: logging.Handler) -> None:
        if handler not in handlers:
            handler.addFilter(log_filter)
            handlers.append(handler)

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = previous_factory(*args, **kwargs)
        logger = logging.getLogger(record.name)
        while logger is not None:
            for handler in logger.handlers:
                protect(handler)
            if not logger.propagate:
                break
            logger = logger.parent
        if logging.lastResort is not None:
            protect(logging.lastResort)
        return record

    try:
        for handler in logging.getLogger().handlers:
            protect(handler)
        if logging.lastResort is not None:
            protect(logging.lastResort)
        logging.setLogRecordFactory(factory)
        yield
    finally:
        logging.setLogRecordFactory(previous_factory)
        for handler in handlers:
            handler.removeFilter(log_filter)


def positive_int(value: str) -> int:
    """ Parse an option that accepts a number of one or more. """
    return bounded_int(value, 1)


def non_negative_int(value: str) -> int:
    """ Parse an option that also accepts zero. """
    return bounded_int(value, 0)


def bounded_int(value: str, minimum: int,
                maximum: Optional[int] = None,
                maximum_reason: Optional[str] = None) -> int:
    """
    Parse an integer option, rejecting anything below minimum.

    When maximum is given, anything above it is rejected the same way,
    at the parser boundary, before the value ever reaches config load,
    collection or an API call. maximum_reason, when given, explains the
    maximum in the error, which then does not quote the value.
    """
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "'{0}' is not a whole number".format(value))
    if number < minimum:
        raise argparse.ArgumentTypeError(
            "{0} is below the minimum of {1}".format(number, minimum))
    if maximum is not None and number > maximum:
        if maximum_reason is not None:
            raise argparse.ArgumentTypeError(
                "the value is above the maximum of {0}, because {1}".format(
                    maximum, maximum_reason))
        raise argparse.ArgumentTypeError(
            "{0} is above the maximum of {1}".format(number, maximum))
    return number


def lookback_hours_int(value: str) -> int:
    """
    Parse --lookback-hours, bounded by the representable UTC datetime range.

    The maximum is max_lookback_hours(), the same bound load_run_config()
    applies to LOOKBACK_HOURS, read when the option is parsed.
    """
    return bounded_int(value, 1, max_lookback_hours(), LOOKBACK_HOURS_RANGE)


def max_topics_int(value: str) -> int:
    """
    Parse --max-topics, bounded to what the summary image grid can draw.

    run and demo share this bound, so a report's HTML, report.json and
    fixed 3x2 summary.png always describe the same topic set. No
    workaround truncates a larger value back down at render time.
    """
    return bounded_int(value, 1, MAX_REPORT_TOPICS)


def report_date(value: str) -> str:
    """
    Parse an explicit report date, rejecting one that cannot exist.

    A date used to be accepted whenever it merely looked like
    YYYY-MM-DD, so '2026-02-31' reached collection and summarization
    before anything noticed. is_valid_date() is the same calendar
    check storage.py uses for every stored report, so a date the
    parser accepts is one the archive can actually hold.
    """
    if not is_valid_date(value):
        raise argparse.ArgumentTypeError(
            "'{0}' is not a real YYYY-MM-DD date".format(value))
    return value


def font_path_option(value: str) -> str:
    """
    Parse an explicit --font-path option, rejecting an unusable one.

    The option is only present when the operator gave it, so unlike
    AI_DIGEST_FONT_PATH there is no 'unset' meaning to fall back on:
    a blank value is refused rather than treated as automatic mode,
    and a value naming a font Pillow cannot load is refused as well,
    at the parser boundary rather than being probed away to a
    different font later.
    """
    if not value.strip():
        raise argparse.ArgumentTypeError("the font path must not be blank")
    if not is_usable_font_path(value):
        raise argparse.ArgumentTypeError(
            "'{0}' is not a font file Pillow can load".format(value))
    return value


def news_feed_urls_option(value: str) -> List[str]:
    """ Parse and validate HTTPS news-feed overrides. """
    urls = split_csv(value)
    try:
        return validated_news_feed_urls(urls)
    except RuntimeError as error:
        raise argparse.ArgumentTypeError(str(error))


def token_option(value: str) -> str:
    """
    Normalize a choice option the same way _env_token() normalizes the
    same setting from the environment, before argparse's own choices
    check runs, so surrounding whitespace or case does not make an
    option rejected that the equivalent environment value accepts.
    """
    return value.strip().lower()


# Scalar string options where an explicit blank is not "leave this
# alone" but a request to clear a configured value back to what the
# same setting means when it is blank in the environment or in .env:
# each factory below mirrors that field's own resolution in config.py.
# font_path, the list options and the choice options keep their own
# existing semantics and are not in this table.
_BLANK_OVERRIDE_DEFAULTS: Dict[str, Callable[[], Any]] = {
    "data_dir": lambda: os.path.abspath(
        os.path.join(BASE_DIR, "data", "reports")),
    "summarizer_base_url": lambda: None,
    "summarizer_model": lambda: "",
    "user_agent": lambda: DEFAULT_USER_AGENT,
}

# Scalar string options config.py also trims when it reads them from
# the environment or .env. Trimmed here first so a value differing
# from its environment equivalent only by surrounding whitespace is
# not treated as a different, nonblank override, and so the same
# trimmed value is what gets validated and, for summarizer_base_url,
# handed to the SDK. Credentials are excluded on purpose: an override
# has none, and config.py does not trim SUMMARIZER_API_KEY or
# SUMMARIZER_AUTH_TOKEN either.
_TRIMMED_STRING_FIELDS = ("data_dir", "summarizer_base_url",
                         "summarizer_model", "user_agent")


def overridden_fields(args: argparse.Namespace) -> List[str]:
    """ Return the names of the config fields the command line gave. """
    given = vars(args)
    return [name for name in OVERRIDABLE_FIELDS
            if given.get(name) is not None]


def apply_overrides(config: Config, args: argparse.Namespace) -> Config:
    """
    Replace the settings the command line gave, and only those.

    An option left out is None and keeps whatever the environment or
    .env configured, so an invocation without overrides behaves as it
    did before they existed. An option given as an explicit blank
    string is not left out, though: for the fields in
    _BLANK_OVERRIDE_DEFAULTS, it clears a nonblank environment or
    .env value back to that field's own unset/default state, the same
    state a blank value in the environment already means, rather than
    holding the literal blank string. The replacements are logged,
    because a report has to stay explainable from the run that wrote
    it. The value of summarizer_base_url is the one exception: it is
    logged as <redacted>, since a URL may embed credentials.
    """
    given = vars(args)
    overrides: Dict[str, Any] = {}
    for name in OVERRIDABLE_FIELDS:
        value = given.get(name)
        if value is None:
            continue
        if isinstance(value, str) and name in _TRIMMED_STRING_FIELDS:
            value = value.strip()
        if (name in _BLANK_OVERRIDE_DEFAULTS and isinstance(value, str)
                and not value.strip()):
            value = _BLANK_OVERRIDE_DEFAULTS[name]()
        overrides[name] = value
    if not overrides:
        return config

    if "data_dir" in overrides:
        if getattr(args, "command", None) == "clean":
            if not os.path.isabs(overrides["data_dir"]):
                overrides["data_dir"] = os.path.join(
                    os.getcwd(), overrides["data_dir"])
        else:
            overrides["data_dir"] = os.path.abspath(overrides["data_dir"])
    # font_path_option() already validated and returned the exact path
    # the parser accepted. It is used as is, never re-resolved.

    logger.info("command line overrides: %s", ", ".join(
        "{0}={1}".format(
            name,
            "<redacted>" if name == "summarizer_base_url"
            else _display_name(overrides[name])
            if getattr(args, "command", None) == "clean" and name == "data_dir"
            else overrides[name])
        for name in sorted(overrides)))
    return replace(config, **overrides)


def _now() -> datetime:
    """
    Return the current instant as an aware UTC datetime.

    'run' reads it once, and takes both the host's local date and the
    end of an ordinary window from that single reading, so the two can
    never straddle midnight between two reads of the clock.
    """
    return datetime.now(timezone.utc)


def _host_date(moment: datetime) -> date:
    """ Return the host's local calendar date at an aware instant. """
    return moment.astimezone().date()


def local_midnight_after(day: date) -> datetime:
    """
    Return, in UTC, the first instant the host's calendar is past day.

    The offset is the one the host's time zone applies on that date, not
    the current one. The instants that read midnight on the host are
    found from every offset in effect around it: when midnight occurs
    twice, the earlier one is the boundary, and when a change of offset
    skips it, the boundary is the first instant that exists after the
    skip. Only the standard library's view of the host's local time is
    used.

    Raises:
        ValueError: day does not exist on the host's calendar, or the
            boundary or its offset cannot be represented.
    """
    try:
        following = day + timedelta(days=1)
        midnight = datetime(following.year, following.month,
                            following.day, tzinfo=timezone.utc)
        offsets = set()
        for hours in range(-MIDNIGHT_PROBE_HOURS, MIDNIGHT_PROBE_HOURS + 1):
            try:
                offsets.add((midnight + timedelta(hours=hours))
                            .astimezone().utcoffset())
            except (OverflowError, OSError, ValueError):
                # Ignore probes outside the datetime range. The remaining
                # probes still see the offsets.
                continue
        if not offsets:
            raise ValueError("no offset can be read")
        wall = midnight.replace(tzinfo=None)
        readings = [midnight - offset for offset in offsets
                    if (midnight - offset).astimezone()
                    .replace(tzinfo=None) == wall]
        if readings:
            end = min(readings)
        else:
            # Midnight is skipped: search the instant the date turns,
            # which lies between the readings of the two offsets.
            low = midnight - max(offsets)
            end = midnight - min(offsets)
            if _host_date(low) >= following or _host_date(end) < following:
                raise ValueError("no unique change of date")
            while end - low > timedelta(seconds=1):
                middle = low + (end - low) // 2
                if _host_date(middle) >= following:
                    end = middle
                else:
                    low = middle
        if _host_date(end - timedelta(seconds=1)) != day:
            raise ValueError("the date does not exist on this host")
    except (OverflowError, OSError, ValueError) as error:
        raise ValueError("cannot find the midnight after {0} on this "
                         "host: {1}".format(day.isoformat(), error))
    return end


def settle_run_window(parser: argparse.ArgumentParser,
                      args: argparse.Namespace, now: datetime) -> None:
    """
    Fix the report date and the end of the collection window of a run.

    One reading of the clock, now, decides both. Without --date, or with
    the host's current local date, the report is filed under that date
    and the window ends at now, inclusive. A past date ends its window
    at the midnight after it, exclusive. A date the host's calendar has
    not reached yet is refused, as is a --lookback-hours that cannot be
    subtracted from the end, through parser.error(): usage and exit
    status 2, before any setting is loaded or any source is read.

    Sets args.date, args.window_end (UTC) and args.end_inclusive.
    """
    today = _host_date(now)
    day = date.fromisoformat(args.date) if args.date else today
    if day > today:
        parser.error("argument --date: {0} has not begun on this host's "
                     "calendar, where today is {1}".format(
                         day.isoformat(), today.isoformat()))
    if day == today:
        end = now
    else:
        try:
            end = local_midnight_after(day)
        except ValueError as error:
            parser.error("argument --date: {0}".format(error))
    hours = args.lookback_hours
    if hours is not None and hours > max_lookback_hours(end):
        parser.error("argument --lookback-hours: the value is above the "
                     "maximum of {0} for this date, because {1}".format(
                         max_lookback_hours(end), LOOKBACK_HOURS_RANGE))
    args.date = day.isoformat()
    args.window_end = end
    args.end_inclusive = day == today


def collect_entries(config: Config, window_end: datetime,
                    end_inclusive: bool) -> CollectionResult:
    """
    Collect papers and news, papers first.

    The order matters for deduplication: when a paper and an article
    about it collide, the paper is the one kept as primary source. Both
    collectors are given the same end, fixed before the first of them
    starts, so neither window drifts with the time it starts at.
    """
    papers = arxiv.collect(
        config.arxiv_categories, config.arxiv_max_results,
        config.lookback_hours, config.http_timeout, config.user_agent,
        window_end, end_inclusive,
    )
    news = news_rss.collect(
        config.news_feed_urls, config.lookback_hours,
        config.http_timeout, config.user_agent,
        window_end, end_inclusive,
    )
    return papers.merge(news)


def describe_empty_collection(result: CollectionResult,
                              lookback_hours: int,
                              window: Optional[str] = None) -> str:
    """
    Explain why a collection pass produced no entry.

    An empty run has three distinct causes, and a single message that
    lists every possible one leaves the reader to guess which applies.
    The counters of the pass separate them: nothing configured, nothing
    reachable, or sources that answered and had nothing recent to offer.
    The failure reasons of the unreachable sources are appended, since
    they say whether the host, the URL or the network is at fault.

    window, when given, names the period that was searched, such as
    'between <start> and <end>' in UTC, in place of the last
    lookback_hours, which a past report date did not search.
    """
    if result.sources_total == 0:
        return ("no source configured. Set ARXIV_CATEGORIES or "
                "NEWS_FEED_URLS.")

    detail = ", ".join(result.failures)
    if result.sources_failed == result.sources_total:
        return ("no entry collected: all {0} sources failed, so nothing was "
                "read at all. Check the network connection, the proxy "
                "settings and the configured URLs ({1}).".format(
                    result.sources_total, detail))

    if result.items_seen == 0:
        reached = ("{0} of {1} sources responded but returned no items. "
                   "Check ARXIV_CATEGORIES and NEWS_FEED_URLS.".format(
                       result.sources_read, result.sources_total))
    else:
        scope = ("within the last {0} hours".format(lookback_hours)
                 if window is None else window)
        reached = ("{0} of {1} sources responded and returned {2} items, none "
                   "of them published {3}. Raise --lookback-hours or "
                   "LOOKBACK_HOURS, or review ARXIV_CATEGORIES and "
                   "NEWS_FEED_URLS.".format(
                       result.sources_read, result.sources_total,
                       result.items_seen, scope))
    if result.sources_failed:
        return ("no entry collected: {0} The remaining {1} could not be read "
                "({2}).".format(reached, result.sources_failed, detail))
    return "no entry collected: {0}".format(reached)


def attach_images(topics: List[Topic], report_dir: str, config: Config,
                  scrape: bool = True) -> None:
    """
    Give every topic an illustration, in place.

    Scraping is attempted on the sources of the topic in order. The
    first usable image wins. When every attempt fails, or when scraping
    is disabled, a card is generated locally so that no topic is left
    without an image.
    """
    for index, topic in enumerate(topics, start=1):
        stored = None
        if scrape:
            for source in topic.sources:
                found = resolver.resolve(source.get("url", ""),
                                         config.http_timeout,
                                         config.user_agent)
                if found is None:
                    continue
                content, extension, credit = found
                filename = "topic-{0}.{1}".format(index, extension)
                with open(os.path.join(report_dir, filename), "wb") as handle:
                    handle.write(content)
                stored = (filename, credit)
                break

        if stored is None:
            filename = "topic-{0}.png".format(index)
            card = fallback.generate_card(topic.title, topic.category,
                                          config.font_path)
            card.save(os.path.join(report_dir, filename), format="PNG")
            stored = (filename, "generated")

        topic.image, topic.image_credit = stored
        logger.info("topic %d image: %s (%s)", index, topic.image,
                    topic.image_credit)


def _model_label(config: Config, use_api: bool) -> str:
    """ Name the model a report was built with, for its statistics. """
    return config.resolved_model if use_api else "plain"


def _summary_period(stats: Dict[str, Any], default_hours: int
                    ) -> Optional[int]:
    """
    Return the lookback window compose_image.compose() should announce.

    None names a demo report, identified by its model even when it
    carries a stale lookback_hours. A live report without that field
    falls back on default_hours. A recorded value that is not a positive
    integer (excluding bool) names an unknown period, not a demo or a
    period inferred from the current configuration.
    """
    if stats.get("model") == "demo":
        return None
    hours = stats.get("lookback_hours", default_hours)
    if not isinstance(hours, int) or isinstance(hours, bool) or hours < 1:
        return compose_image.UNKNOWN_LOOKBACK_HOURS
    return hours


def build_and_publish_report(config: Config, date: str, topics: List[Topic],
                             stats: Dict[str, Any], scrape: bool) -> bool:
    """
    Complete one report in a staging directory, then publish it.

    Every artifact is generated in the staging directory a publication
    workspace provides, and <DATA_DIR>/<date> is replaced by it as a
    whole only once every one of them exists. A run that fails partway
    through never leaves a half-written or mixed-version report where a
    complete one used to be, or should now be.

    Returns:
        True once the report is published. False when generation or
        publication failed. Either failure is logged before returning.
    """
    credential_filter = _CredentialLogFilter(config.summarizer_api_key,
                                             config.summarizer_auth_token)
    if (credential_filter.contains_credential(stats)
            or any(credential_filter.contains_credential(topic.to_dict())
                   for topic in topics)):
        logger.error("refusing to publish a report containing a credential")
        return False
    try:
        with publication_workspace(config.data_dir, date) as staging_dir:
            attach_images(topics, staging_dir, config, scrape=scrape)
            if any(credential_filter.contains_credential(topic.to_dict())
                   for topic in topics):
                raise ValueError(
                    "refusing to publish a report containing a credential")
            write_report_json(staging_dir, date, topics, stats)
            compose_image.compose(
                date, topics, staging_dir, config.font_path,
                _summary_period(stats, config.lookback_hours),
                window=stored_collection_window(stats))
            build.write_report_html(staging_dir, date, topics, stats)
    except ReportPublicationError as error:
        logger.error("publishing the report for %s failed: %s", date, error)
        return False
    except Exception as error:  # generation can fail in more ways than one
        logger.error("building the report for %s failed: %s", date, error)
        return False
    return True


def command_run(args: argparse.Namespace, config: Config) -> int:
    """
    Execute the whole pipeline for one date.

    settle_run_window() has already fixed the date and the end of the
    window from one reading of the host's clock: the host's local date
    and the start of the run without --date or with today's date, or
    the given past date and the midnight after it. The start is that
    end less the effective LOOKBACK_HOURS, and the same start and end
    reach both collectors, the prompt, report.json, the HTML and the
    summary image, however long the run takes. generated_at is the
    moment the report was actually built, never the date it is filed
    under.
    """
    date = args.date
    window_end = args.window_end
    try:
        config.validate_lookback_window(window_end)
    except RuntimeError as error:
        logger.error("%s", error)
        return 1
    window_start = window_end - timedelta(hours=config.lookback_hours)
    try:
        config.validate_summarizer_backend()
    except RuntimeError as error:
        logger.error("%s", error)
        return 1

    use_anthropic = config.summarizer_backend == "anthropic-compatible"
    use_openai = config.summarizer_backend == "openai-compatible"
    use_api = use_anthropic or use_openai
    if use_openai and not openai_compat.package_available():
        logger.error(
            "SUMMARIZER_BACKEND=openai-compatible needs the openai "
            "package, which is not part of requirements.txt. Install it "
            "with 'pip install openai'."
        )
        return 1

    try:
        if use_api:
            config.validate_summarizer_auth()
            config.validate_summarizer_model()
            config.validate_summarizer_base_url()
            config.validate_retry_budget()
            config.validate_output_budget()
            config.validate_summarizer_timeout()
        if use_anthropic:
            config.validate_protocol_options()
    except RuntimeError as error:
        logger.error("%s", error)
        return 1

    try:
        config.validate_news_feed_urls()
    except RuntimeError as error:
        logger.error("%s", error)
        return 1

    window = (window_start, window_end)
    searched = "between {0} and {1}".format(
        window_start.isoformat(), window_end.isoformat())
    logger.info("collecting for %s: published %s, %s, %d hours",
                date, searched,
                "inclusive" if args.end_inclusive else "end excluded",
                config.lookback_hours)
    collection = collect_entries(config, window_end, args.end_inclusive)
    collected = collection.entries
    if not collected:
        logger.error("%s", describe_empty_collection(
            collection, config.lookback_hours, searched))
        return 1
    if collection.sources_failed:
        logger.warning("continuing with %d of %d sources. A total of %d "
                       "failed (%s).",
                       collection.sources_read, collection.sources_total,
                       collection.sources_failed,
                       ", ".join(collection.failures))

    unique = deduplicate(collected)
    try:
        if use_anthropic:
            topics = summarizer.summarize(
                unique,
                api_key=config.summarizer_api_key,
                model=config.resolved_model,
                max_topics=config.max_topics,
                base_url=config.summarizer_base_url,
                auth_token=config.summarizer_auth_token,
                thinking_mode=config.summarizer_thinking_mode,
                tool_choice_mode=config.summarizer_tool_choice_mode,
                text_json_fallback=(
                    config.summarizer_text_json_fallback == "enabled"),
                max_retries=config.summarizer_max_retries,
                max_output_tokens=config.max_output_tokens,
                timeout=config.summarizer_timeout,
                lookback_hours=config.lookback_hours,
                window=window,
            )
        elif use_openai:
            # The OpenAI SDK sends its api_key as a Bearer token, which
            # is the header SUMMARIZER_AUTH_TOKEN names, so either
            # spelling of the credential describes the same request.
            topics = openai_compat.summarize(
                unique,
                api_key=(config.summarizer_api_key
                         or config.summarizer_auth_token or ""),
                model=config.resolved_model,
                max_topics=config.max_topics,
                base_url=config.summarizer_base_url,
                max_retries=config.summarizer_max_retries,
                max_output_tokens=config.max_output_tokens,
                timeout=config.summarizer_timeout,
                lookback_hours=config.lookback_hours,
                window=window,
            )
        else:
            topics = plain.summarize(unique, config.max_topics)
    except Exception as error:  # network, quota and protocol errors alike
        logger.error("summarization failed: %s", error)
        return 1
    if not topics:
        logger.error("the model returned no usable topic")
        return 1

    stats = {
        "collected": len(collected),
        "deduplicated": len(unique),
        "topics": len(topics),
        "model": _model_label(config, use_api),
        "lookback_hours": config.lookback_hours,
        "collection_start": window_start.isoformat(),
        "collection_end": window_end.isoformat(),
        "generated_at": _now().isoformat(timespec="seconds"),
    }
    if not build_and_publish_report(config, date, topics, stats,
                                    scrape=not args.no_images):
        return 1
    logger.info("report for %s written to %s", date,
               report_dir(config.data_dir, date))
    return 0


def command_demo(args: argparse.Namespace, config: Config) -> int:
    """ Build the bundled demo report, without network or API key. """
    try:
        sample_date, topics, collected = demo.build_topics(config.max_topics,
                                                           args.input)
    except (KeyError, OSError, ValueError) as error:
        logger.error("cannot read the demo sample: %s", error)
        return 1
    if not topics:
        logger.error("the demo sample yielded no usable topic")
        return 1

    date = args.date or sample_date
    # --date, when given, was already validated by the parser. A sample
    # date never passes through that boundary, so it is checked here,
    # before anything is generated or published.
    if not is_valid_date(date):
        logger.error("the demo sample's date '%s' is not a real "
                     "YYYY-MM-DD date", date)
        return 1
    stats = {
        "collected": collected,
        "deduplicated": collected,
        "topics": len(topics),
        "model": "demo",
        "generated_at": "{0}T00:00:00+00:00".format(date),
    }
    # Scraping stays off, so that a demo run touches nothing but disk.
    if not build_and_publish_report(config, date, topics, stats, scrape=False):
        return 1
    logger.info("demo report for %s written to %s", date,
               report_dir(config.data_dir, date))
    return 0


def command_render(args: argparse.Namespace, config: Config) -> int:
    """
    Rebuild the artifacts of a stored report.

    The summary image announces the window the run collected, which the
    statistics of the report carry. Reading it from the configuration
    instead would make a report rebuilt after LOOKBACK_HOURS changed
    describe a period it was never built from. The UTC start and end a
    run records are named too, only when they agree with the recorded
    length, and nothing is inferred for a report that lacks them.
    Reports without lookback_hours fall back on the configured length.
    A present but invalid length names an unknown period. A demo
    report is identified by its 'model' field, not by whether it
    happens to carry a numeric lookback_hours: one stored before that
    distinction existed still does, stale, and must still read as a
    sample rather than a fabricated window.

    The authoritative report.json and the topic illustrations are
    copied into a staging directory and only the derived artifacts are
    regenerated there, so a failure partway through leaves the stored
    report exactly as it was. Only a complete rebuild replaces it.
    """
    report = load_report(config.data_dir, args.date)
    if report is None:
        logger.error("no stored report for %s", args.date)
        return 1
    stats = report["stats"]
    try:
        with publication_workspace(config.data_dir, args.date) as staging_dir:
            copy_existing_report(config.data_dir, args.date, staging_dir)
            compose_image.compose(
                args.date, report["topics"], staging_dir, config.font_path,
                _summary_period(stats, config.lookback_hours),
                window=stored_collection_window(stats))
            build.write_report_html(staging_dir, args.date, report["topics"],
                                    stats)
    except ReportPublicationError as error:
        logger.error("publishing the re-rendered report for %s failed: %s",
                     args.date, error)
        return 1
    except Exception as error:  # regeneration can fail in more ways than one
        logger.error("re-rendering the report for %s failed: %s",
                     args.date, error)
        return 1
    return 0


def command_list(_args: argparse.Namespace, config: Config) -> int:
    """ Print the dates of the stored reports, newest first. """
    for date in list_dates(config.data_dir):
        print(date)
    return 0


def command_prune(args: argparse.Namespace, config: Config) -> int:
    """
    List the reports older than --keep-days, and delete them on --apply.

    The host's local date is read once, at the start, so a run that
    crosses midnight neither gains nor loses a candidate. Every
    candidate is chosen before the first deletion. Deletion stops at the
    first failure, which is reported with what was already deleted: a
    report already gone is not restored, and the one that failed may be
    partly deleted.
    """
    today = _host_date(_now())
    try:
        dates = prunable_dates(config.data_dir, today, args.keep_days)
    except OSError as error:
        logger.error("cannot read the archive %s: %s", config.data_dir,
                     error)
        return 1

    print("archive: {0}".format(os.path.realpath(config.data_dir)))
    print("keeping {0} calendar days up to {1}, today included".format(
        args.keep_days, today.isoformat()))
    print("reports older than that: {0}".format(len(dates)))
    for date in dates:
        print("  {0}".format(date))
    if not args.apply:
        print("dry run: nothing was deleted. Add --apply to delete the {0} "
              "reports listed.".format(len(dates)))
        return 0

    deleted = []
    for date in dates:
        try:
            remove_report(config.data_dir, date)
        except (OSError, RuntimeError) as error:
            logger.error(
                "deleting the report for %s failed, and its directory may be "
                "partly deleted: %s. Before the failure, %d of %d reports "
                "were deleted (%s). The remaining %d were not attempted.",
                date, error, len(deleted), len(dates),
                ", ".join(deleted) or "none",
                len(dates) - len(deleted) - 1)
            return 1
        deleted.append(date)
        print("deleted {0}".format(date))
    print("deleted {0} of {1} reports".format(len(deleted), len(dates)))
    return 0


def _display_name(name: str) -> str:
    """
    Return a name or path as it is printed, on one line.

    A printable name without a backslash is shown as it is. Any other
    is shown as ascii() spells it, so that a newline, a control
    character or a surrogate cannot forge an output line.
    """
    if name.isprintable() and "\\" not in name:
        return name
    return ascii(name)


def _display_error(error: Exception) -> str:
    """ Return an error as it is logged, escaped unless printable. """
    text = str(error)
    if text.isprintable():
        return text
    return ascii(text)


def command_clean(args: argparse.Namespace, config: Config) -> int:
    """
    List the directories with invalid date names, and delete them on
    --apply.

    Every candidate is chosen before the first deletion, and each is
    checked again just before it is deleted. Deletion stops at the
    first failure, which is reported with what was already deleted:
    nothing deleted is restored, and the one that failed may be partly
    deleted. The names deleted are the ones listed, unescaped.
    """
    try:
        names = prunable_invalid_dates(config.data_dir)
    except (OSError, RuntimeError) as error:
        logger.error("cannot read the archive %s: %s",
                     _display_name(config.data_dir), _display_error(error))
        return 1

    print("archive: {0}".format(
        _display_name(os.path.realpath(config.data_dir))))
    print("invalid date directories: {0}".format(len(names)))
    for name in names:
        print("  {0}".format(_display_name(name)))
    if not args.apply:
        print("dry run: nothing was deleted. Add --apply to delete the {0} "
              "directories listed.".format(len(names)))
        return 0

    deleted = []
    for name in names:
        try:
            remove_invalid_date_directory(config.data_dir, name)
        except (OSError, RuntimeError) as error:
            logger.error(
                "deleting the directory %s failed, and it may be partly "
                "deleted: %s. Before the failure, %d of %d directories were "
                "deleted (%s). The remaining %d were not attempted.",
                _display_name(name), _display_error(error), len(deleted),
                len(names),
                ", ".join(_display_name(item) for item in deleted) or "none",
                len(names) - len(deleted) - 1)
            return 1
        deleted.append(name)
        print("deleted {0}".format(_display_name(name)))
    print("deleted {0} of {1} directories".format(len(deleted), len(names)))
    return 0


def add_common_options(parser: argparse.ArgumentParser) -> None:
    """ Add the options every subcommand accepts. """
    parser.add_argument("--data-dir",
                        help="directory holding the reports (DATA_DIR)")
    parser.add_argument("--verbose", action="store_true",
                        help="log at debug level")


def add_topics_option(parser: argparse.ArgumentParser) -> None:
    """ Add the option capping how many topics a report holds. """
    parser.add_argument("--max-topics", type=max_topics_int,
                        help="topics rendered in one report, 1-{0} "
                             "(MAX_TOPICS)".format(MAX_REPORT_TOPICS))


def add_font_option(parser: argparse.ArgumentParser) -> None:
    """ Add the font option, for the subcommands that draw images. """
    parser.add_argument("--font-path", type=font_path_option,
                        help="CJK font used for the images "
                             "(AI_DIGEST_FONT_PATH)")


def add_collection_options(parser: argparse.ArgumentParser) -> None:
    """ Add the options shaping what 'run' collects. """
    parser.add_argument("--lookback-hours", type=lookback_hours_int,
                        help="length of the collection window in hours, "
                             "counted back from its end (LOOKBACK_HOURS), "
                             "within the representable UTC datetime range")
    parser.add_argument("--arxiv-categories", type=split_csv,
                        help="comma-separated arXiv categories "
                             "(ARXIV_CATEGORIES)")
    parser.add_argument("--arxiv-max-results", type=positive_int,
                        help="entries fetched per arXiv category "
                             "(ARXIV_MAX_RESULTS)")
    parser.add_argument("--news-feed-urls", type=news_feed_urls_option,
                        help="comma-separated HTTPS RSS or Atom feeds "
                             "(NEWS_FEED_URLS)")
    parser.add_argument("--http-timeout", type=positive_int,
                        help="timeout of every request, in seconds "
                             "(HTTP_TIMEOUT)")
    parser.add_argument("--user-agent",
                        help="User-Agent sent with every collector and "
                             "scraper request (USER_AGENT)")


def add_summarizer_options(parser: argparse.ArgumentParser) -> None:
    """ Add the options shaping how 'run' summarizes. """
    parser.add_argument("--summarizer-backend", type=token_option,
                        choices=SUMMARIZER_BACKENDS,
                        help="summarizer to use (SUMMARIZER_BACKEND)")
    parser.add_argument("--summarizer-model",
                        help="model specified in the request "
                             "(SUMMARIZER_MODEL)")
    parser.add_argument("--summarizer-base-url",
                        help="base URL of the endpoint. The openai-compatible "
                             "backend requires this URL with the version path "
                             "(SUMMARIZER_BASE_URL).")
    parser.add_argument("--summarizer-max-retries", type=non_negative_int,
                        help="maximum number of retries per request "
                             "(SUMMARIZER_MAX_RETRIES)")
    parser.add_argument("--summarizer-thinking-mode", type=token_option,
                        choices=SUMMARIZER_THINKING_MODES,
                        help="thinking parameter sent with an "
                             "anthropic-compatible request "
                             "(SUMMARIZER_THINKING_MODE)")
    parser.add_argument("--summarizer-tool-choice-mode", type=token_option,
                        choices=SUMMARIZER_TOOL_CHOICE_MODES,
                        help="how tool use is requested "
                             "(SUMMARIZER_TOOL_CHOICE_MODE)")
    parser.add_argument("--summarizer-text-json-fallback", type=token_option,
                        choices=SUMMARIZER_TEXT_JSON_FALLBACK_MODES,
                        help="accept a report written as JSON text "
                             "(SUMMARIZER_TEXT_JSON_FALLBACK)")
    parser.add_argument("--max-output-tokens", type=positive_int,
                        help="tokens the model may produce in one answer "
                             "(MAX_OUTPUT_TOKENS)")
    parser.add_argument("--summarizer-timeout", type=positive_int,
                        help="seconds allowed for one summarization "
                             "request (SUMMARIZER_TIMEOUT)")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """ Build the command line parser and parse the arguments. """
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Generate the daily AI digest report. Command options "
                    "override the environment and .env for the settings "
                    "used by each command. The endpoint credentials and "
                    "the viewer port have no command option.",
    )
    parser.add_argument("-v", "--version", action="version",
                        version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="collect, summarize and render a new report")
    run_parser.add_argument("--date", type=report_date,
                            help="report date, YYYY-MM-DD, today or earlier "
                                 "on the host's calendar. A past date "
                                 "collects the LOOKBACK_HOURS before the "
                                 "midnight after it.")
    run_parser.add_argument("--no-images", action="store_true",
                            help="generate every card without scraping")
    add_topics_option(run_parser)
    add_collection_options(run_parser)
    add_summarizer_options(run_parser)
    add_font_option(run_parser)
    add_common_options(run_parser)
    run_parser.set_defaults(handler=command_run, loader=load_run_config)

    demo_parser = subparsers.add_parser(
        "demo", help="build the bundled sample report without an API key")
    demo_parser.add_argument("--date", type=report_date,
                             help="report date, YYYY-MM-DD")
    demo_parser.add_argument("--input", help="sample JSON to use instead "
                                             "of the bundled one")
    add_topics_option(demo_parser)
    add_font_option(demo_parser)
    add_common_options(demo_parser)
    demo_parser.set_defaults(handler=command_demo, loader=load_demo_config)

    render_parser = subparsers.add_parser(
        "render", help="rebuild the artifacts of a stored report")
    render_parser.add_argument("date", type=report_date,
                               help="report date, YYYY-MM-DD")
    add_font_option(render_parser)
    add_common_options(render_parser)
    render_parser.set_defaults(handler=command_render,
                               loader=load_render_config)

    list_parser = subparsers.add_parser("list", help="list stored reports")
    add_common_options(list_parser)
    list_parser.set_defaults(handler=command_list, loader=load_list_config)

    prune_parser = subparsers.add_parser(
        "prune", help="list old reports, and delete them with --apply")
    prune_parser.add_argument("--keep-days", type=positive_int, default=90,
                              help="calendar days of reports to keep, "
                                   "today included (default: 90)")
    prune_parser.add_argument("--apply", action="store_true",
                              help="delete the listed reports. Without it, "
                                   "nothing is changed.")
    add_common_options(prune_parser)
    prune_parser.set_defaults(handler=command_prune, loader=load_list_config)

    clean_parser = subparsers.add_parser(
        "clean", help="list directories with invalid date names, and "
                      "delete them with --apply")
    clean_parser.add_argument("--apply", action="store_true",
                              help="delete the listed directories. Without "
                                   "it, nothing is changed.")
    add_common_options(clean_parser)
    clean_parser.set_defaults(handler=command_clean, loader=load_clean_config)

    args = parser.parse_args(argv)
    if args.command == "run":
        settle_run_window(run_parser, args, _now())
    return args


def main(argv: Optional[List[str]] = None) -> int:
    """ Entry point returning the process exit code. """
    args = parse_args(argv)
    configure_logging(getattr(args, "verbose", False))
    try:
        # Each subcommand resolves only the settings it actually uses,
        # so an invalid setting outside its scope - a malformed batch
        # setting for 'list', say - can never stop it.
        # A setting the command line replaces is not read from the
        # environment or .env, so an invalid lower priority value
        # cannot stop a run whose effective value is valid.
        config = args.loader(overridden_fields(args))
    except RuntimeError as error:
        # A setting the project no longer reads is a configuration
        # problem, not a crash: it deserves the same one line every
        # other refused setting gets, not a traceback the operator has
        # to read past to find the name and its replacement.
        logger.error("%s", error)
        return 1
    if args.command == "run":
        with _redact_run_logs(config.summarizer_api_key,
                              config.summarizer_auth_token):
            return args.handler(args, apply_overrides(config, args))
    return args.handler(args, apply_overrides(config, args))


if __name__ == "__main__":
    sys.exit(main())
