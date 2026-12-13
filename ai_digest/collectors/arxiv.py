#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# ai_digest/collectors/arxiv.py: arXiv paper collector
#
#  Description:
#  This module queries the public arXiv Atom API and returns the papers
#  announced during the collection window for the configured categories.
#
#  The API is documented at https://info.arxiv.org/help/api/index.html.
#  Results are requested sorted by submission date in descending order,
#  so the age filter can stop as soon as older entries appear. A window
#  that closed at the midnight after a past report date is also searched
#  by its submittedDate range, widened to whole UTC minutes, and the
#  exact window is applied to what comes back. arXiv
#  asks clients to stay well below one request every three seconds. The
#  collector issues a single request per category and sleeps in between.
#
#  Network and parsing failures are logged and swallowed: a failing
#  category yields no entries instead of aborting the daily batch. The
#  returned CollectionResult records how many categories failed and how
#  many papers the readable ones offered, so that the caller can tell an
#  unreachable API from a window that simply holds nothing.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - feedparser, requests
#
#  Version History:
#  v1.9 2026-12-13
#       Skip papers without usable timestamps or nonblank titles.
#  v1.8 2026-12-02
#       Collect within the window the caller sets and search a past date's
#       window by submittedDate, an incompatible change to run --date.
#  v1.7 2026-11-11
#       Avoid quoting rejected citation URLs in logs, including URL credentials.
#  v1.6 2026-11-08
#       Keep only entries published within the look back window up to the
#       collection time, and drop one whose time cannot be represented.
#  v1.5 2026-09-22
#       Cap the read body at MAX_COLLECTOR_RESPONSE_BYTES, failing an
#       oversized category the same way an unreachable one fails.
#  v1.4 2026-09-15
#       Retry HTTP 429 responses twice before failing an arXiv category.
#  v1.3 2026-09-08
#       Fetch arXiv only over HTTPS, including redirects.
#  v1.2 2026-08-03
#       Read the parsed timestamps as UTC, which is what feedparser returns, instead of as local time.
#       Return a CollectionResult describing the outcome of every category instead of a bare entry list.
#  v1.1 2026-08-02
#       Drop entries whose link is not an http or https URL.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import calendar
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple
from urllib.parse import urlencode

import feedparser
import requests

from ai_digest import CollectionResult, Entry, is_safe_url
from ai_digest.transport import https_get, read_capped_content

API_ENDPOINT = "https://export.arxiv.org/api/query"

# Delay between two consecutive API requests, in seconds, to respect the
# rate limit recommended by arXiv.
REQUEST_INTERVAL = 3.0

# Delays, in seconds, before the two retries of a single category request
# that arXiv answered with HTTP 429. Not a configuration setting.
RATE_LIMIT_RETRY_DELAYS = (30.0, 60.0)

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """ Return the collection reference time as an aware UTC datetime. """
    return datetime.now(timezone.utc)


def _normalize_text(text: str) -> str:
    """ Collapse the whitespace of an abstract into a single line. """
    return " ".join(text.split())


def _entry_datetime(raw_entry) -> datetime:
    """
    Return the publication time of a feed entry as an aware datetime.

    feedparser exposes the parsed struct_time in UTC, so it is turned
    into an epoch with calendar.timegm(). time.mktime() would read it as
    local time and shift every entry by the offset of the host, which
    narrows or widens the look back window. An entry without either
    timestamp is rejected rather than assigned a publication time.

    Raises:
        ValueError: Both timestamps are missing, or the parsed time is
            outside the range a datetime can represent, such as year 0
            or year 10000.
    """
    parsed = getattr(raw_entry, "published_parsed", None)
    if parsed is None:
        parsed = getattr(raw_entry, "updated_parsed", None)
    if parsed is None:
        raise ValueError("missing publication time")
    try:
        return datetime.fromtimestamp(calendar.timegm(parsed),
                                      tz=timezone.utc)
    except (ValueError, OverflowError, OSError) as error:
        raise ValueError("unrepresentable publication time: {0}".format(error))


def _count_dated(raw_entries) -> int:
    """ Count entries whose publication time can be represented. """
    count = 0
    for raw_entry in raw_entries:
        try:
            _entry_datetime(raw_entry)
        except ValueError:
            continue
        count += 1
    return count


def _minute_stamp(moment: datetime) -> str:
    """ Return a UTC datetime in the YYYYMMDDHHMM form submittedDate takes. """
    return "{0:04d}{1:02d}{2:02d}{3:02d}{4:02d}".format(
        moment.year, moment.month, moment.day, moment.hour, moment.minute)


def _search_query(category: str, start: Optional[datetime],
                  end: Optional[datetime]) -> str:
    """
    Return the search_query of one category request.

    Without a range it is the bare category, as it always was. With one,
    the category is combined with a submittedDate range, which the API
    reads in whole UTC minutes: the start is rounded down and the end up,
    so the rounding can only widen the search and never lose an instant
    of the window. What lies outside the exact window is dropped later.
    """
    search = "cat:{0}".format(category)
    if start is None or end is None:
        return search
    first = start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    end = end.astimezone(timezone.utc)
    last = end.replace(second=0, microsecond=0)
    if last < end:
        last += timedelta(minutes=1)
    return "{0} AND submittedDate:[{1} TO {2}]".format(
        search, _minute_stamp(first), _minute_stamp(last))


def _fetch_category(category: str, max_results: int, timeout: int,
                    user_agent: str, start: Optional[datetime] = None,
                    end: Optional[datetime] = None) -> Tuple[List, str]:
    """
    Fetch the newest entries of a single arXiv category.

    When start and end are given, the request is narrowed to papers
    submitted in that range, rounded outward to whole minutes. The
    order, the first position and the number of results stay the same.

    A response of HTTP 429 is treated as a temporary rate limit rather
    than an immediate category failure: the same category is retried
    after the delays in RATE_LIMIT_RETRY_DELAYS, for up to three
    requests in total. Any other failure, including a 429 on the last
    attempt, ends the category the same way it always has.

    Returns:
        The raw feed entries and an empty string, or an empty list and
        the reason the category could not be read, so that the caller
        can continue with the remaining categories and still report why
        this one contributed nothing.
    """
    query = urlencode({
        "search_query": _search_query(category, start, end),
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    url = "{0}?{1}".format(API_ENDPOINT, query)
    max_attempts = len(RATE_LIMIT_RETRY_DELAYS) + 1

    for attempt in range(1, max_attempts + 1):
        is_last_attempt = attempt == max_attempts
        retry = False
        try:
            with https_get(url, timeout, user_agent,
                           stream=True) as response:
                if response.status_code == 429 and not is_last_attempt:
                    delay = RATE_LIMIT_RETRY_DELAYS[attempt - 1]
                    logger.warning(
                        "arXiv request returned 429 for %s. Retrying in %d "
                        "seconds (%d/%d).", category, int(delay), attempt,
                        len(RATE_LIMIT_RETRY_DELAYS))
                    retry = True
                else:
                    response.raise_for_status()
                    content = read_capped_content(response)
        except requests.RequestException as error:
            logger.warning("arXiv request failed for %s: %s", category, error)
            return [], "{0}".format(error)
        if retry:
            time.sleep(delay)
            continue
        break
    parsed = feedparser.parse(content)
    if not parsed.entries and getattr(parsed, "bozo", 0):
        error = getattr(parsed, "bozo_exception", "unknown parse error")
        logger.warning("The arXiv response for %s could not be used: %s", category, error)
        return [], "unparsable response: {0}".format(error)
    return parsed.entries, ""


def collect(categories: List[str], max_results: int, lookback_hours: int,
            timeout: int = 15,
            user_agent: str = "ai-digest",
            window_end: Optional[datetime] = None,
            end_inclusive: bool = True) -> CollectionResult:
    """
    Collect recent arXiv papers.

    Args:
        categories: arXiv category identifiers such as 'cs.AI'.
        max_results: Maximum entries requested per category.
        lookback_hours: Only papers published within this many hours up
            to window_end are kept. A paper dated after it is dropped.
        timeout: HTTP timeout in seconds.
        user_agent: User-Agent header sent to arXiv.
        window_end: Aware end of the window, fixed once by the caller
            for every collector. None takes the current UTC time.
        end_inclusive: True keeps a paper dated exactly at window_end,
            the end of an ordinary run. False marks the window of a past
            report date, closed at the midnight after it: a paper dated
            at window_end is dropped, and each category is searched by
            the submittedDate range of the window rather than for only
            the newest papers.

    Returns:
        A CollectionResult whose entries have source_type 'paper' and
        are ordered newest first. Papers cross listed in several
        requested categories appear once. The counters tell how many
        categories failed and how many papers the readable ones offered.
    """
    end = window_end if window_end is not None else _utc_now()
    threshold = end - timedelta(hours=lookback_hours)
    search_start = None if end_inclusive else threshold
    search_end = None if end_inclusive else end
    result = CollectionResult(sources_total=len(categories))
    entries: List[Entry] = []
    seen_urls = set()

    for index, category in enumerate(categories):
        if index > 0:
            time.sleep(REQUEST_INTERVAL)
        raw_entries, failure = _fetch_category(category, max_results, timeout,
                                               user_agent, search_start,
                                               search_end)
        if failure:
            result.sources_failed += 1
            result.failures.append("arXiv {0}: {1}".format(category, failure))
            continue
        result.items_seen += len(raw_entries)
        for position, raw_entry in enumerate(raw_entries):
            try:
                published = _entry_datetime(raw_entry)
            except ValueError:
                logger.warning("dropping paper with missing or "
                               "unrepresentable publication time from "
                               "arXiv %s", category)
                continue
            if published > end or (published == end and not end_inclusive):
                # A date after the window is outside it as well. Later
                # entries may still be in it, so keep scanning.
                result.items_outside_window += 1
                continue
            if published < threshold:
                # Entries are sorted newest first, so everything that
                # follows in this category is older as well.
                result.items_outside_window += _count_dated(
                    raw_entries[position:])
                break
            url = getattr(raw_entry, "link", "")
            if not url or url in seen_urls:
                continue
            if not is_safe_url(url):
                logger.warning("dropping paper with unusable link")
                continue
            title = _normalize_text(getattr(raw_entry, "title", ""))
            if not title:
                logger.warning("dropping paper without a title")
                continue
            seen_urls.add(url)
            entries.append(Entry(
                source_type="paper",
                title=title,
                url=url,
                summary=_normalize_text(getattr(raw_entry, "summary", "")),
                published=published.isoformat(),
                origin="arXiv {0}".format(category),
            ))

    entries.sort(key=lambda item: item.published, reverse=True)
    result.entries = entries
    logger.info("collected %d arXiv papers from %d of %d categories "
                "(%d papers offered, look back %d hours)", len(entries),
                result.sources_read, result.sources_total, result.items_seen,
                lookback_hours)
    return result
