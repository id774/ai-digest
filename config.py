#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# config.py: Central configuration for ai-digest
#
#  Description:
#  This module collects every runtime setting of ai-digest in a single
#  place. All settings are read from environment variables (optionally
#  loaded from a local .env file) so that the same code base can run
#  unchanged on a workstation, a VPS or a PaaS such as Heroku.
#
#  The settings that address the summarization endpoint are named after
#  the stage that uses them, SUMMARIZER_*, and not after a vendor.
#  SUMMARIZER_BACKEND names a wire protocol rather than a company,
#  because 'anthropic-compatible' is spoken by endpoints that have
#  nothing to do with Anthropic, and the same key, base URL and model
#  reach whichever of them is configured. The former ANTHROPIC_* names
#  were also the ones the Anthropic SDK and other tools read from the
#  environment on their own, so a value exported for something else
#  decided where a digest was sent. They are refused by name now.
#
#  One endpoint answers at a time, so there is one set of credentials
#  rather than one per backend. SUMMARIZER_API_KEY and
#  SUMMARIZER_AUTH_TOKEN are two ways to authenticate the same request
#  and are mutually exclusive: on the anthropic-compatible backend they
#  select the x-api-key header or the Authorization Bearer header, and
#  on the openai-compatible backend both spell the Bearer header the
#  SDK sends either way.
#
#  The module exposes a single dataclass, Config, plus a scoped loader
#  per execution path - load_viewer_config(), load_list_config(),
#  load_render_config(), load_demo_config() and load_run_config() -
#  each resolving only the settings that path actually uses.
#  load_config(), which resolves every setting, is kept for
#  compatibility and for tests exercising a setting on its own. No
#  execution path calls it. Nothing in this module performs network
#  access, but resolving AI_DIGEST_FONT_PATH does touch the file system
#  beyond reading .env: an explicit or a probed candidate is opened
#  with Pillow to check it is actually a usable font.
#
#  The clean loader preserves parent segments in DATA_DIR for filesystem
#  resolution before removal.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - python-dotenv
#  - Pillow (font path usability check only)
#
#  Environment Variables:
#  - SUMMARIZER_BACKEND
#      Wire protocol of the summarization endpoint.
#      'anthropic-compatible' (default) speaks the Anthropic Messages
#      API for clustering, translation and classification.
#      'openai-compatible' speaks the OpenAI Chat Completions API
#      instead, for a provider whose Anthropic compatible endpoint
#      returns no usable tool call. 'plain' skips the API entirely and
#      builds topics mechanically, so the batch runs without a
#      credential at the cost of translation and clustering quality.
#      Any other value stops the batch instead of selecting a backend
#      that was not asked for.
#  - SUMMARIZER_API_KEY
#      API key of the summarization endpoint. Required by both API
#      backends unless SUMMARIZER_AUTH_TOKEN is set instead, unused by
#      SUMMARIZER_BACKEND=plain and unused by the Flask viewer in every
#      case.
#  - SUMMARIZER_AUTH_TOKEN
#      Bearer token of the summarization endpoint. Mutually exclusive
#      with SUMMARIZER_API_KEY.
#  - SUMMARIZER_BASE_URL
#      Base URL of the endpoint. Optional on the anthropic-compatible
#      backend, where an empty value means Anthropic itself. Required
#      on the openai-compatible backend, which expects the version path
#      to be part of it, e.g. https://api.ai.sakura.ad.jp/v1: an empty
#      value is refused rather than left to the OpenAI SDK's own
#      default endpoint.
#  - SUMMARIZER_MODEL
#      Model specified in the request. Defaults to a Claude Sonnet
#      model on the anthropic-compatible backend. Required on the
#      openai-compatible one, whose model names are the endpoint's own.
#  - SUMMARIZER_MAX_RETRIES
#      Maximum number of retries the SDK may make per request, on either
#      API backend. Defaults to 2, the SDK default. Set 0 to allow a
#      single request attempt per run when comparing two endpoint settings.
#  - SUMMARIZER_THINKING_MODE
#      Read by the anthropic-compatible backend. 'default' (default)
#      sends no thinking parameter and leaves the provider default in
#      place. 'disabled' asks the endpoint to turn the thinking output
#      off. Anthropic-compatible endpoints differ in how much they
#      think before answering, and a model that spends the whole output
#      budget on thinking never reaches the tool call.
#  - SUMMARIZER_TOOL_CHOICE_MODE
#      Read by the anthropic-compatible backend. 'forced' (default)
#      names build_report in tool_choice. 'any' demands a tool without
#      naming one. 'auto' lets the model pick the tool and disables
#      parallel tool use, for endpoints that do not honour a named
#      tool.
#  - SUMMARIZER_TEXT_JSON_FALLBACK
#      Read by the anthropic-compatible backend. 'disabled' (default)
#      accepts only a real tool call. 'enabled' also reads a report
#      written as JSON text, for an endpoint that produces the right
#      object but never wraps it in a tool_use block. It is off by
#      default because prose is easy to mistake for a report.
#  - ARXIV_CATEGORIES
#      Comma-separated arXiv categories to collect. Defaults to
#      cs.AI,cs.LG,cs.CL,cs.CV,cs.CR.
#  - ARXIV_MAX_RESULTS
#      Upper bound of arXiv entries fetched per category.
#  - NEWS_FEED_URLS
#      Comma-separated RSS/Atom feed URLs to collect. Every non-empty
#      item must be an absolute HTTPS URL. Blank disables news-feed
#      collection.
#  - LOOKBACK_HOURS
#      Length, in hours, of the collection window, counted back from
#      the end of the window: the start of the run, or midnight after
#      a past --date. For run, the window must not extend before the
#      earliest representable UTC datetime.
#  - MAX_TOPICS
#      Maximum number of topics rendered in one daily report. Limited to
#      1 through MAX_REPORT_TOPICS (6), the number of cards the fixed
#      3x2 summary image grid can draw. report.json, the HTML and
#      summary.png must all describe the same topic set.
#  - MAX_OUTPUT_TOKENS
#      Tokens the model may produce in one answer, on either API
#      backend. Defaults to 8000, which fits the report with room to
#      spare. A model that thinks before answering draws on this same
#      budget, so an endpoint whose thinking cannot be turned off may
#      need more. Raising it buys no tool call on its own.
#  - SUMMARIZER_TIMEOUT
#      SDK HTTP timeout setting in seconds for each summarization
#      attempt, not a whole-attempt wall-clock deadline. Defaults to
#      180. HTTP_TIMEOUT separately bounds an entire collection fetch.
#  - AI_DIGEST_FONT_PATH
#      Path of a CJK capable TrueType font used for image generation.
#      Unset or blank probes the usual CJK locations. A nonblank value
#      is an explicit request and must be a font Pillow can load.
#  - DATA_DIR
#      Directory where generated reports are stored.
#  - HTTP_TIMEOUT
#      Timeout, in seconds, applied to every collector and scraper
#      request. The summarization request uses SUMMARIZER_TIMEOUT.
#  - USER_AGENT
#      User-Agent header sent with every collector and scraper request.
#  - PORT
#      TCP port used by the development server and by gunicorn. Valid
#      values are 1 through 65535. The default is 3000.
#
#  Version History:
#  v2.8 2026-12-13
#       Reject viewer ports above 65535, an incompatible change to accepted
#       PORT values.
#  v2.7 2026-12-04
#       Preserve archive path components for the clean command.
#  v2.6 2026-12-02
#       Bound LOOKBACK_HOURS by the end of the selected collection window,
#       which for a past report date is midnight after that date.
#  v2.5 2026-11-15
#       Reject LOOKBACK_HOURS outside the UTC datetime range, an incompatible
#       change to accepted collection windows.
#  v2.4 2026-11-11
#       Incompatible: reject userinfo in feed and summarizer endpoint URLs,
#       keeping credentials out of requests, logs and reports.
#  v2.3 2026-11-07
#       Skip settings the command line replaces, an incompatible change to how
#       a setting is resolved: a malformed lower value is no longer refused.
#  v2.2 2026-11-01
#       Default to five arXiv categories and seven news feeds, an
#       incompatible change to the sources a run reads without any setting.
#  v2.1 2026-09-23
#       Incompatible: trim SUMMARIZER_BASE_URL before use and stop resolving
#       LOOKBACK_HOURS for demo.
#  v2.0 2026-09-22
#       Incompatible: treat blank summarizer credentials and base URLs as
#       unset, and require explicit SUMMARIZER_BASE_URL to use HTTPS.
#  v1.9 2026-09-12
#       Incompatible: reject MAX_TOPICS values above the six-topic limit.
#  v1.8 2026-09-08
#       Incompatible: reject configured news feeds that are not HTTPS.
#  v1.7 2026-09-06
#       Incompatible: scope settings by execution path and reject unusable
#       explicit font paths instead of selecting another font.
#  v1.6 2026-09-06
#       Incompatible: reject invalid numeric settings instead of using defaults.
#  v1.5 2026-09-05
#       Incompatible: require SUMMARIZER_BASE_URL for openai-compatible
#       instead of falling back to the SDK default endpoint.
#  v1.4 2026-08-05
#       Rename ANTHROPIC_*/OPENAI_* to a single SUMMARIZER_* set naming the wire
#       protocol. Refuse the old variable names at startup.
#  v1.3 2026-08-05
#       Give the summarization request a timeout of its own, SUMMARIZER_TIMEOUT, so that no outgoing request is left without
#       one. Raise the defaults of MAX_OUTPUT_TOKENS to 8000 and HTTP_TIMEOUT to 60, and move the viewer to port 3000.
#  v1.2 2026-08-04
#       Expose the comma separated list parser as split_csv(), so that the command line reads a list exactly as the environment
#       does. Fall back on the default User-Agent when USER_AGENT is set but empty, as every other string setting already does.
#  v1.1 2026-08-02
#       Reject an unknown SUMMARIZER_BACKEND, add ANTHROPIC_THINKING_MODE and
#       related settings, and add the OpenAI-compatible backend.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Collection, Dict, List, Optional
from urllib.parse import urlparse

from PIL import ImageFont

from ai_digest.transport import is_https_url

try:
    from dotenv import dotenv_values, load_dotenv
except ImportError:  # python-dotenv is optional at import time
    dotenv_values = None
    load_dotenv = None

# Directory holding this file, used to resolve default relative paths.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Valid values of SUMMARIZER_BACKEND. The two API backends name a wire
# protocol rather than the company that first published it, because
# either one is spoken by endpoints belonging to neither. 'plain'
# builds topics mechanically and needs no credential.
SUMMARIZER_BACKENDS = ("anthropic-compatible", "openai-compatible", "plain")

# Valid values of SUMMARIZER_THINKING_MODE. 'default' keeps the provider
# default. 'disabled' asks the endpoint to answer without thinking.
SUMMARIZER_THINKING_MODES = ("default", "disabled")

# Valid values of SUMMARIZER_TOOL_CHOICE_MODE. 'forced' names the tool
# to call. 'any' demands some tool without naming it, which is
# unambiguous here because build_report is the only one offered. 'auto'
# leaves the choice to the model.
SUMMARIZER_TOOL_CHOICE_MODES = ("forced", "any", "auto")

# Valid values of SUMMARIZER_TEXT_JSON_FALLBACK. 'disabled' accepts only
# a real tool call. 'enabled' also reads a JSON report written as text.
SUMMARIZER_TEXT_JSON_FALLBACK_MODES = ("disabled", "enabled")

# Model used when SUMMARIZER_MODEL is unset and the backend speaks the
# Anthropic protocol. The openai-compatible backend ships no default,
# because the models an endpoint offers are its own.
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-5"

# The settings these replaced, and the name that replaced each. They are
# refused rather than read, because ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL
# and ANTHROPIC_AUTH_TOKEN are also what the Anthropic SDK and other
# tools take from the environment on their own: a value exported for one
# of those would otherwise send a nightly digest to an endpoint nobody
# chose here, and a stale OPENAI_MODEL would name a model on an endpoint
# that never heard of it.
LEGACY_VARIABLES = {
    "ANTHROPIC_API_KEY": "SUMMARIZER_API_KEY",
    "ANTHROPIC_AUTH_TOKEN": "SUMMARIZER_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL": "SUMMARIZER_BASE_URL",
    "ANTHROPIC_MODEL": "SUMMARIZER_MODEL",
    "ANTHROPIC_THINKING_MODE": "SUMMARIZER_THINKING_MODE",
    "ANTHROPIC_TOOL_CHOICE_MODE": "SUMMARIZER_TOOL_CHOICE_MODE",
    "ANTHROPIC_TEXT_JSON_FALLBACK": "SUMMARIZER_TEXT_JSON_FALLBACK",
    "ANTHROPIC_MAX_RETRIES": "SUMMARIZER_MAX_RETRIES",
    "OPENAI_API_KEY": "SUMMARIZER_API_KEY",
    "OPENAI_BASE_URL": "SUMMARIZER_BASE_URL",
    "OPENAI_MODEL": "SUMMARIZER_MODEL",
}

# The SUMMARIZER_BACKEND values these replaced. A run that still asks
# for one is stopped by name rather than by the generic message, so
# that an upgrade reads its own answer instead of guessing which of the
# three new values the old one became.
LEGACY_BACKENDS = {
    "claude": "anthropic-compatible",
    "openai": "openai-compatible",
}

# Upper bound of MAX_TOPICS. The summary image draws a fixed 3x2 grid of
# topic cards, so a topic count above this could never be rendered into
# it. report.json, the HTML and summary.png must all describe the same
# topic set, which is only possible up to the six the grid holds.
MAX_REPORT_TOPICS = 6

# Earliest instant a timezone-aware UTC datetime can represent. The
# collection window subtracts LOOKBACK_HOURS from its end, and a result
# before this instant raises OverflowError instead of a window.
EARLIEST_UTC_DATETIME = datetime.min.replace(tzinfo=timezone.utc)

# Why the maximum of a collection window is what it is, quoted by the
# loader and by the --lookback-hours option when a value exceeds it.
LOOKBACK_HOURS_RANGE = (
    "the window must not extend before the earliest representable UTC "
    "datetime")

# Default arXiv categories: artificial intelligence, machine learning,
# computation and language, computer vision, and cryptography and security.
DEFAULT_ARXIV_CATEGORIES = "cs.AI,cs.LG,cs.CL,cs.CV,cs.CR"

# Identity sent to arXiv and to the feed and publisher hosts. It names
# the project so that an operator reading their logs can tell who is
# calling and where to complain.
DEFAULT_USER_AGENT = "ai-digest/1.0 (+https://github.com/id774/ai-digest)"

# Default news feeds. They are official, stable feeds. Extend the list
# through NEWS_FEED_URLS instead of editing this constant.
DEFAULT_NEWS_FEED_URLS = ",".join([
    "https://openai.com/news/rss.xml",
    "https://blog.google/technology/ai/rss/",
    "https://huggingface.co/blog/feed.xml",
    "https://research.google/blog/rss/",
    "https://machinelearning.apple.com/rss.xml",
    "https://www.microsoft.com/en-us/research/blog/feed/",
    "https://developer.nvidia.com/blog/feed",
])

# Font paths probed when AI_DIGEST_FONT_PATH is not set. CJK glyphs are
# required for the fixed Japanese labels, including in plain mode.
CJK_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/usr/share/fonts/truetype/vlgothic/VL-Gothic-Regular.ttf",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "C:\\Windows\\Fonts\\meiryo.ttc",
    "C:\\Windows\\Fonts\\msgothic.ttc",
)


def split_csv(value: str) -> List[str]:
    """
    Split a comma-separated setting into a clean list.

    Shared with the command line parser, so that a list given as an
    option is read exactly like the same list given in the environment.
    """
    return [item.strip() for item in value.split(",") if item.strip()]


def _utc_now() -> datetime:
    """ Return the current time in UTC, read at the moment of the check. """
    return datetime.now(timezone.utc)


def max_lookback_hours(end: Optional[datetime] = None) -> int:
    """
    Return the largest collection window, in whole hours, ending at end.

    It is the number of whole hours between end, the current UTC time
    when end is None, and EARLIEST_UTC_DATETIME, computed by integer
    division of timedeltas, so no float is rounded and no timedelta is
    built from the value being checked. The current time is read on
    every call rather than at import, and shared by the 'run' loader
    and the --lookback-hours option, so both refuse the same values.

    Args:
        end: Aware end of the collection window. A past report date
            ends its window before the current time, which lowers the
            bound accordingly.
    """
    if end is None:
        end = _utc_now()
    return (end - EARLIEST_UTC_DATETIME) // timedelta(hours=1)


def validated_news_feed_urls(urls: List[str]) -> List[str]:
    """
    Return urls unchanged, raising when one is not an absolute HTTPS URL.

    NEWS_FEED_URLS is a retrieval target, not a citation, so every item
    must be requestable over HTTPS. A non-HTTPS item is a configuration
    error rather than a URL silently repaired or skipped. An item that
    embeds userinfo (user:password@host, even an empty one) is refused as
    well, and a message never quotes an item that contains an '@', so a
    credential cannot reach an error, a log or a report.
    """
    for position, url in enumerate(urls, 1):
        shown = "item {0}".format(position)
        if "@" not in url:
            shown = "{0} '{1}'".format(shown, url)
        if not is_https_url(url):
            raise RuntimeError(
                "NEWS_FEED_URLS {0} is not an absolute HTTPS URL.".format(
                    shown)
            )
        if "@" in urlparse(url).netloc:
            raise RuntimeError(
                "NEWS_FEED_URLS {0} must not embed credentials (userinfo) "
                "in the URL.".format(shown)
            )
    return urls


def _dotenv_values() -> Dict[str, str]:
    """
    Return the repository's .env file, parsed but not exported.

    dotenv_values() reads the file into a plain dict instead of writing
    every line into os.environ the way load_dotenv() does, which is
    what lets a scoped loader honour a setting from .env without also
    handing every other line of the file - a summarizer credential
    included - to a caller whose scope never asked for it.
    """
    if load_dotenv is None:  # python-dotenv is not installed
        return {}
    return dict(dotenv_values(os.path.join(BASE_DIR, ".env")) or {})


def _setting(env: Dict[str, str], name: str,
            default: Optional[str] = None) -> Optional[str]:
    """
    Read one setting: the exported environment, then .env, then default.

    Mirrors os.environ.get(name, default), merged over the two sources
    a scoped loader is given, so a setting present but empty is still
    distinguished from one that is absent from both.
    """
    if name in os.environ:
        return os.environ[name]
    if name in env:
        return env[name]
    return default


def _blank_to_none(value: Optional[str]) -> Optional[str]:
    """
    Treat a value that is None, empty or whitespace-only as unset.

    A credential or base URL made of only whitespace passes Python's
    own truthiness check, which is how a stray space in .env used to
    read as configured. This is not a general trim: a nonblank value is
    returned exactly as given, surrounding space included.
    """
    if value is None:
        return None
    return value if value.strip() else None


def _env_int(env: Dict[str, str], name: str, default: int,
            minimum: int, maximum: Optional[int] = None,
            maximum_reason: Optional[str] = None) -> int:
    """
    Read an integer setting, strictly.

    An unset setting, or one that is empty or blank, yields default.
    Every other value must parse as a whole number no smaller than
    minimum. A value that does not is a configuration error rather than
    a silent fallback, so a typo is caught here instead of acted on.
    When maximum is given, a value above it is refused the same way.
    The caller supplies the upper bound appropriate to the setting.

    maximum_reason, when given, explains the maximum in the error, which
    then names the maximum without quoting the value, however long.
    """
    raw = _setting(env, name)
    if raw is None or not raw.strip():
        return default
    stripped = raw.strip()
    try:
        value = int(stripped)
    except ValueError:
        raise RuntimeError(
            "{0} is '{1}'. It must be a whole number.".format(name, stripped))
    if value < minimum:
        raise RuntimeError(
            "{0} is {1}. It must be {2} or more.".format(name, value, minimum))
    if maximum is not None and value > maximum:
        if maximum_reason is not None:
            raise RuntimeError(
                "{0} is above {1}. It must be {1} or less, because "
                "{2}.".format(
                    name, maximum, maximum_reason))
        raise RuntimeError(
            "{0} is {1}. It must be {2} or less.".format(name, value, maximum))
    return value


def _env_token(env: Dict[str, str], name: str, default: str) -> str:
    """
    Read a lower case token setting.

    An unset or empty setting yields the default. Any other value is
    returned as it was configured, even when it is not a value the
    application knows: silently replacing it with the default is how a
    typo turns into a run that behaves nothing like the one intended.
    Validation belongs to the caller, which can report the bad value.
    """
    raw = (_setting(env, name) or "").strip().lower()
    return raw or default


# Size the usability probe loads a candidate at. The value drawn at
# render time does not matter here. Only whether Pillow can open the
# file as a scalable font at all.
_FONT_PROBE_SIZE = 10


def is_usable_font_path(path: str) -> bool:
    """
    Return True when Pillow can load path as a scalable font.

    A missing file, a directory, and a file Pillow cannot read as a
    TrueType or OpenType font are all unusable. The extension is never
    trusted on its own. This is the one place that decides usability,
    for an automatic candidate, an explicit environment setting and the
    --font-path option alike.
    """
    if not os.path.isfile(path):
        return False
    try:
        ImageFont.truetype(path, _FONT_PROBE_SIZE)
    except OSError:
        return False
    return True


def detect_font_path() -> Optional[str]:
    """
    Return the first automatic CJK font Pillow can actually load.

    Only used in automatic mode, when AI_DIGEST_FONT_PATH is unset or
    blank: CJK_FONT_CANDIDATES is probed in its existing order, and a
    candidate that is missing or unusable is skipped rather than
    failing the load. None means nothing usable was found, which the
    image generators already treat as no CJK font installed, falling
    back to Pillow's bitmap font.
    """
    for candidate in CJK_FONT_CANDIDATES:
        if is_usable_font_path(candidate):
            return candidate
    return None


def resolve_font_path(explicit: Optional[str]) -> Optional[str]:
    """
    Resolve AI_DIGEST_FONT_PATH from an environment or .env value.

    A value that is unset or blank (whitespace only counts as blank)
    asks for automatic detection. A nonblank value is an explicit
    request for exactly that path: it is returned unchanged when usable,
    and refused otherwise rather than silently replaced by a probed
    candidate or repaired by trimming its content.

    Raises:
        RuntimeError: explicit names a path that is not a font Pillow
            can load.
    """
    if explicit is None or not explicit.strip():
        return detect_font_path()
    if not is_usable_font_path(explicit):
        raise RuntimeError(
            "AI_DIGEST_FONT_PATH is '{0}'. It must name a font file Pillow "
            "can load.".format(explicit))
    return explicit


@dataclass
class Config:
    """ Immutable snapshot of every runtime setting. """

    summarizer_api_key: Optional[str] = None
    summarizer_auth_token: Optional[str] = None
    summarizer_base_url: Optional[str] = None
    summarizer_model: str = ""
    summarizer_thinking_mode: str = "default"
    summarizer_tool_choice_mode: str = "forced"
    summarizer_text_json_fallback: str = "disabled"
    summarizer_max_retries: int = 2
    max_output_tokens: int = 8000
    summarizer_timeout: int = 180
    summarizer_backend: str = "anthropic-compatible"
    arxiv_categories: List[str] = field(default_factory=list)
    arxiv_max_results: int = 60
    news_feed_urls: List[str] = field(default_factory=list)
    lookback_hours: int = 24
    max_topics: int = 6
    font_path: Optional[str] = None
    data_dir: str = os.path.join(BASE_DIR, "data", "reports")
    http_timeout: int = 60
    user_agent: str = DEFAULT_USER_AGENT
    port: int = 3000

    @property
    def resolved_model(self) -> str:
        """
        Return the model to ask for, or an empty string when none is set.

        The anthropic-compatible backend falls back on a known Claude
        model, which is what an unconfigured SUMMARIZER_MODEL means when
        the endpoint is Anthropic itself. The openai-compatible backend
        has nothing to fall back on, so the empty string travels to
        validate_summarizer_model(), which refuses the run by name.
        """
        if self.summarizer_model:
            return self.summarizer_model
        if self.summarizer_backend == "anthropic-compatible":
            return DEFAULT_ANTHROPIC_MODEL
        return ""

    def validate_summarizer_backend(self) -> None:
        """
        Raise when SUMMARIZER_BACKEND names an unknown backend.

        The batch calls this before anything else. Falling back on the
        default instead would send a run meant to stay offline through
        an API, making requests because of a typo, so an unrecognized value
        stops the run and is identified in the error message. For a
        previously accepted value, the error message names its replacement
        because the generic list does not identify which of the three
        replaced it.
        """
        if self.summarizer_backend in LEGACY_BACKENDS:
            raise RuntimeError(
                "SUMMARIZER_BACKEND is '{0}', which named a vendor rather "
                "than a wire protocol. Use '{1}'.".format(
                    self.summarizer_backend,
                    LEGACY_BACKENDS[self.summarizer_backend],
                )
            )
        if self.summarizer_backend not in SUMMARIZER_BACKENDS:
            raise RuntimeError(
                "SUMMARIZER_BACKEND is '{0}'. It must be one of {1}.".format(
                    self.summarizer_backend, ", ".join(SUMMARIZER_BACKENDS)
                )
            )

    def validate_summarizer_auth(self) -> None:
        """
        Validate the credential of the summarization endpoint.

        The two variables are two ways to authenticate one request, so
        setting both states two intentions and neither wins on merit.
        Which header each becomes is the backend's business: the
        anthropic-compatible one sends x-api-key or Authorization,
        while the openai-compatible one sends Authorization either way.
        """
        if self.summarizer_api_key and self.summarizer_auth_token:
            raise RuntimeError(
                "Set only one of SUMMARIZER_API_KEY and SUMMARIZER_AUTH_TOKEN."
            )
        if not self.summarizer_api_key and not self.summarizer_auth_token:
            raise RuntimeError(
                "SUMMARIZER_API_KEY or SUMMARIZER_AUTH_TOKEN is required. "
                "Export one or place it in .env."
            )

    def validate_summarizer_model(self) -> None:
        """
        Raise when no model can be named for the selected backend.

        Only the openai-compatible backend can reach this, because the
        anthropic-compatible one resolves to DEFAULT_ANTHROPIC_MODEL.
        """
        if not self.resolved_model:
            raise RuntimeError(
                "SUMMARIZER_MODEL is required by "
                "SUMMARIZER_BACKEND={0}.".format(self.summarizer_backend)
            )

    def validate_summarizer_base_url(self) -> None:
        """
        Raise when SUMMARIZER_BASE_URL is missing where required, or set
        to something that is not a requestable absolute HTTPS URL.

        An empty SUMMARIZER_BASE_URL used to be passed on to the OpenAI
        SDK unset, which let the SDK's own default endpoint decide where
        the request went. Ai-digest must choose that destination itself.
        The anthropic-compatible backend is not required to set one: an
        empty value there means Anthropic itself, by design. Either
        backend refuses an explicit value that is not HTTPS, since it
        names an outbound network destination the same as any other
        retrieval target, and one that embeds credentials (userinfo),
        which belong in SUMMARIZER_API_KEY or SUMMARIZER_AUTH_TOKEN. The
        errors never quote the configured URL.

        summarizer_base_url is already the trimmed value by the time it
        reaches here - _resolve_batch_settings() and apply_overrides()
        both trim it the same way they trim summarizer_model - so the
        value checked here and the value _build_client() later hands
        the SDK are the same one. A value that is only whitespace was
        already unset before this method ever saw it.
        """
        base_url = (self.summarizer_base_url or "").strip()
        if self.summarizer_backend == "openai-compatible" and not base_url:
            raise RuntimeError(
                "SUMMARIZER_BASE_URL is required by "
                "SUMMARIZER_BACKEND=openai-compatible. The OpenAI SDK's own "
                "default endpoint is not used in its place."
            )
        if base_url and not is_https_url(base_url):
            raise RuntimeError(
                "SUMMARIZER_BASE_URL must be an absolute HTTPS URL."
            )
        if base_url and "@" in urlparse(base_url).netloc:
            raise RuntimeError(
                "SUMMARIZER_BASE_URL must not contain credentials "
                "(userinfo)."
            )

    def validate_retry_budget(self) -> None:
        """
        Raise when SUMMARIZER_MAX_RETRIES is negative.

        Both API backends hand this to their SDK, and a negative value
        is rejected there after everything is collected.
        """
        if self.summarizer_max_retries < 0:
            raise RuntimeError(
                "SUMMARIZER_MAX_RETRIES is {0}. It must be zero or "
                "more.".format(self.summarizer_max_retries)
            )

    def validate_protocol_options(self) -> None:
        """
        Raise when a thinking or tool choice value is unknown.

        These settings decide what the anthropic-compatible request
        looks like, so a typo would silently send the default request to
        an endpoint that needs the other one, and the run would fail
        much later with a message about a missing tool call.
        """
        if self.summarizer_thinking_mode not in SUMMARIZER_THINKING_MODES:
            raise RuntimeError(
                "SUMMARIZER_THINKING_MODE is '{0}'. It must be one of "
                "{1}.".format(
                    self.summarizer_thinking_mode,
                    ", ".join(SUMMARIZER_THINKING_MODES),
                )
            )
        if (self.summarizer_tool_choice_mode
                not in SUMMARIZER_TOOL_CHOICE_MODES):
            raise RuntimeError(
                "SUMMARIZER_TOOL_CHOICE_MODE is '{0}'. It must be one "
                "of {1}.".format(
                    self.summarizer_tool_choice_mode,
                    ", ".join(SUMMARIZER_TOOL_CHOICE_MODES),
                )
            )
        if (self.summarizer_text_json_fallback
                not in SUMMARIZER_TEXT_JSON_FALLBACK_MODES):
            raise RuntimeError(
                "SUMMARIZER_TEXT_JSON_FALLBACK is '{0}'. It must be one of "
                "{1}.".format(
                    self.summarizer_text_json_fallback,
                    ", ".join(SUMMARIZER_TEXT_JSON_FALLBACK_MODES),
                )
            )

    def validate_output_budget(self) -> None:
        """
        Raise when MAX_OUTPUT_TOKENS cannot shape a request.

        Both API backends spend this budget, and the message a
        truncated report prints tells the reader to raise it, so the
        value has to be usable before a run starts rather than be
        rejected by the endpoint after everything is collected.
        """
        if self.max_output_tokens < 1:
            raise RuntimeError(
                "MAX_OUTPUT_TOKENS is {0}. It must be a positive "
                "number.".format(
                    self.max_output_tokens
                )
            )

    def validate_summarizer_timeout(self) -> None:
        """
        Refuse a nonpositive SDK summarization timeout setting.

        The value is validated before collection, not delegated to the
        SDK after source retrieval. It is an HTTP timeout setting per
        attempt, not a hard wall-clock deadline for an entire run.
        """
        if self.summarizer_timeout < 1:
            raise RuntimeError(
                "SUMMARIZER_TIMEOUT is {0}. It must be a positive number of "
                "seconds.".format(self.summarizer_timeout)
            )

    def validate_news_feed_urls(self) -> None:
        """ Raise when a configured news feed is not an HTTPS target. """
        validated_news_feed_urls(self.news_feed_urls)

    def validate_lookback_window(self, end: datetime) -> None:
        """
        Refuse a LOOKBACK_HOURS that cannot be subtracted from end.

        The loader bounds the setting by the current time, which is the
        end of an ordinary run. A past report date ends its window at
        the midnight after that date instead, so the effective value is
        checked again against that end before anything is collected,
        with the message the loader gives for the same fault.
        """
        maximum = max_lookback_hours(end)
        if self.lookback_hours > maximum:
            raise RuntimeError(
                "LOOKBACK_HOURS is above {0}. It must be {0} or less, because "
                "{1}.".format(maximum, LOOKBACK_HOURS_RANGE))


def _refuse_legacy_variables(env: Dict[str, str]) -> None:
    """
    Refuse a superseded setting instead of reading it as its successor.

    Presence is what is refused, not the value: an exported but empty
    ANTHROPIC_BASE_URL still says the host was configured for the old
    names, and reading the new ones alongside it would leave the
    operator with a run that ignores half of what they wrote. These are
    endpoint settings, so only the scope that resolves the endpoint
    checks for them. A legacy name left over from before the rename
    must not stop the viewer or an offline subcommand that never reads
    the setting it replaced.
    """
    for name in sorted(LEGACY_VARIABLES):
        if name in os.environ or name in env:
            raise RuntimeError(
                "{0} is no longer read by ai-digest. Use {1}.".format(
                    name, LEGACY_VARIABLES[name]
                )
            )


def _resolve_data_dir(env: Dict[str, str],
                      preserve_components: bool = False) -> str:
    """ Resolve DATA_DIR, the one setting every execution path shares. """
    data_dir = (_setting(env, "DATA_DIR") or "").strip()
    if not data_dir:
        data_dir = os.path.join(BASE_DIR, "data", "reports")
    if preserve_components:
        return (data_dir if os.path.isabs(data_dir)
                else os.path.join(os.getcwd(), data_dir))
    return os.path.abspath(data_dir)


def _resolve_fields(builders: Dict[str, Callable[[], Any]],
                    overridden: Collection[str]) -> Dict[str, Any]:
    """
    Resolve each field except those a higher priority source replaced.

    A field the command line replaces is never read from the
    environment or .env, so a malformed lower value cannot stop a run
    whose effective value is valid. A field that is not replaced is
    resolved, and refused when malformed, exactly as before.
    """
    return {name: build() for name, build in builders.items()
            if name not in overridden}


def _resolve_batch_settings(env: Dict[str, str],
                            overridden: Collection[str] = ()
                            ) -> Dict[str, Any]:
    """
    Resolve every setting 'run' depends on, other than PORT.

    Shared by load_run_config() and the compatibility load_config():
    both build the same batch configuration, and the caller decides
    whether PORT, which only the viewer reads, is part of the result.
    Fields named in overridden are left out, as _resolve_fields() says.
    """
    return _resolve_fields({
        "summarizer_api_key": lambda: _blank_to_none(
            _setting(env, "SUMMARIZER_API_KEY")),
        "summarizer_auth_token": lambda: _blank_to_none(
            _setting(env, "SUMMARIZER_AUTH_TOKEN")),
        "summarizer_base_url": lambda: _blank_to_none(
            (_setting(env, "SUMMARIZER_BASE_URL") or "").strip()),
        "summarizer_model": lambda: (
            _setting(env, "SUMMARIZER_MODEL") or "").strip(),
        "summarizer_thinking_mode": lambda: _env_token(
            env, "SUMMARIZER_THINKING_MODE", "default"),
        "summarizer_tool_choice_mode": lambda: _env_token(
            env, "SUMMARIZER_TOOL_CHOICE_MODE", "forced"),
        "summarizer_text_json_fallback": lambda: _env_token(
            env, "SUMMARIZER_TEXT_JSON_FALLBACK", "disabled"),
        "summarizer_max_retries": lambda: _env_int(
            env, "SUMMARIZER_MAX_RETRIES", 2, 0),
        "max_output_tokens": lambda: _env_int(
            env, "MAX_OUTPUT_TOKENS", 8000, 1),
        "summarizer_timeout": lambda: _env_int(
            env, "SUMMARIZER_TIMEOUT", 180, 1),
        "summarizer_backend": lambda: _env_token(
            env, "SUMMARIZER_BACKEND", "anthropic-compatible"),
        "arxiv_categories": lambda: split_csv(
            _setting(env, "ARXIV_CATEGORIES", DEFAULT_ARXIV_CATEGORIES)),
        "arxiv_max_results": lambda: _env_int(
            env, "ARXIV_MAX_RESULTS", 60, 1),
        "news_feed_urls": lambda: split_csv(
            _setting(env, "NEWS_FEED_URLS", DEFAULT_NEWS_FEED_URLS)),
        "lookback_hours": lambda: _env_int(
            env, "LOOKBACK_HOURS", 24, 1, max_lookback_hours(),
            LOOKBACK_HOURS_RANGE),
        "max_topics": lambda: _env_int(
            env, "MAX_TOPICS", 6, 1, MAX_REPORT_TOPICS),
        "font_path": lambda: resolve_font_path(
            _setting(env, "AI_DIGEST_FONT_PATH")),
        "data_dir": lambda: _resolve_data_dir(env),
        "http_timeout": lambda: _env_int(env, "HTTP_TIMEOUT", 60, 1),
        "user_agent": lambda: (_setting(env, "USER_AGENT") or "").strip()
                              or DEFAULT_USER_AGENT,
    }, overridden)


def load_run_config(overridden: Collection[str] = ()) -> Config:
    """
    Build the configuration 'run' needs: every batch and endpoint
    setting, other than PORT.

    PORT is what only the viewer reads, so a run never resolves it: an
    invalid PORT must not be able to stop a batch run. A superseded
    endpoint setting stops the load here, because 'run' is the one
    execution path that would otherwise read the setting it replaced.

    overridden names the fields the command line replaces. They are
    not read from the environment or .env, because a higher priority
    value makes a malformed lower one irrelevant. The refusal of a
    superseded setting name is independent of them and still applies.
    """
    env = _dotenv_values()
    _refuse_legacy_variables(env)
    return Config(**_resolve_batch_settings(env, overridden))


def load_viewer_config() -> Config:
    """
    Build the configuration the Flask viewer needs: DATA_DIR and PORT.

    Nothing else is resolved: a malformed or missing batch-only
    setting, a legacy ANTHROPIC_*/OPENAI_* name, or a missing endpoint
    credential can never stop the viewer from starting or from serving
    an already stored report. .env is read through _dotenv_values(),
    which parses it into a plain dict instead of exporting it, so a
    summarizer credential sitting in .env is never written into the
    viewer's process environment on the viewer's account.
    """
    env = _dotenv_values()
    return Config(data_dir=_resolve_data_dir(env),
                 port=_env_int(env, "PORT", 3000, 1, 65535))


def load_list_config(overridden: Collection[str] = ()) -> Config:
    """ Build the configuration 'list' needs: DATA_DIR alone. """
    env = _dotenv_values()
    return Config(**_resolve_fields(
        {"data_dir": lambda: _resolve_data_dir(env)}, overridden))


def load_clean_config(overridden: Collection[str] = ()) -> Config:
    """ Build clean's DATA_DIR, preserving components for the filesystem. """
    env = _dotenv_values()
    return Config(**_resolve_fields(
        {"data_dir": lambda: _resolve_data_dir(
            env, preserve_components=True)}, overridden))


def load_render_config(overridden: Collection[str] = ()) -> Config:
    """
    Build the configuration 'render' needs: DATA_DIR,
    AI_DIGEST_FONT_PATH, and LOOKBACK_HOURS, the last only as the
    fallback for a stored report predating that statistic.

    Fields named in overridden are not read, as load_run_config() says.
    """
    env = _dotenv_values()
    return Config(**_resolve_fields({
        "data_dir": lambda: _resolve_data_dir(env),
        "font_path": lambda: resolve_font_path(
            _setting(env, "AI_DIGEST_FONT_PATH")),
        "lookback_hours": lambda: _env_int(env, "LOOKBACK_HOURS", 24, 1),
    }, overridden))


def load_demo_config(overridden: Collection[str] = ()) -> Config:
    """
    Build the configuration 'demo' needs: DATA_DIR,
    AI_DIGEST_FONT_PATH and MAX_TOPICS.

    LOOKBACK_HOURS is not among them: demo collects nothing and records
    no window (command_demo()'s stats carry no lookback_hours, and the
    summary image shows a fixed sample label instead), so a malformed
    LOOKBACK_HOURS must not be able to stop a demo run that never reads
    it either way. Fields named in overridden are not read, as
    load_run_config() says.
    """
    env = _dotenv_values()
    return Config(**_resolve_fields({
        "data_dir": lambda: _resolve_data_dir(env),
        "font_path": lambda: resolve_font_path(
            _setting(env, "AI_DIGEST_FONT_PATH")),
        "max_topics": lambda: _env_int(
            env, "MAX_TOPICS", 6, 1, MAX_REPORT_TOPICS),
    }, overridden))


def load_config() -> Config:
    """
    Build a Config resolving every setting, PORT included.

    Kept for compatibility and for tests that exercise a setting
    independently of which execution path uses it. The application
    itself never calls this: 'run' calls load_run_config(), the viewer
    calls load_viewer_config(), and 'list', 'demo' and 'render' call
    the loader of their own scope, each resolving only the settings
    that execution path actually uses.
    """
    env = _dotenv_values()
    _refuse_legacy_variables(env)
    return Config(port=_env_int(env, "PORT", 3000, 1, 65535),
                 **_resolve_batch_settings(env))
