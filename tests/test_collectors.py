#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_collectors.py: Tests for the arXiv and news collectors
#
#  Description:
#  This test suite covers what the collectors accept and what they
#  report. The look back window is read as UTC whatever the timezone of
#  the host: read as local time, an entry 20 hours old looks 29 hours
#  old in Asia/Tokyo and falls out of a 24 hour window, so those cases
#  run with TZ set rather than trusting the host.
#
#  The link cases pin that a feed is untrusted input. An entry whose
#  link is not http or https is dropped with a warning, and only that
#  entry, so that one crafted item cannot cost a whole feed.
#
#  The remaining cases cover the outcome of a pass. An empty result has
#  to say whether the sources could be read at all, so a failed source,
#  a source read without a recent entry and the merge of two passes are
#  all counted separately, and the message built from those counts names
#  one cause rather than listing every possibility.
#
#  No request is made. requests.get and the feed parser are replaced by
#  stubs, so the suite needs no network.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Running the tests:
#  Run the whole suite from the repository root:
#      python -m unittest discover -s tests
#  Run this module alone:
#      python -m unittest tests.test_collectors
#
#  Test Cases:
#    - Read a feed timestamp as UTC in both collectors.
#    - Keep an entry inside the window under a non UTC host timezone.
#    - Keep entries at the collection time and at the lower bound, and drop
#      future-dated and older ones, in arXiv and news collection.
#    - Keep an http link offered by a news feed.
#    - Drop a script link from a news feed, with a warning.
#    - Drop only the unsafe entry of a news feed.
#    - Keep an http link offered by an arXiv category.
#    - Drop a script link from an arXiv category, with a warning.
#    - Report a feed that could not be read, naming the failure.
#    - Report a feed that was read but offered nothing recent.
#    - Report every arXiv category that failed.
#    - Merge the counts and the failures of two passes.
#    - Say that no source is configured.
#    - Say that every source failed, and name the failures.
#    - Say that the sources answered with nothing inside the window.
#    - Say that the sources answered with no item at all.
#    - Name the failed sources of a partial pass.
#    - Never request a directly configured http feed URL.
#    - Request the HTTPS arXiv endpoint.
#    - Map a transport refusal to an ordinary source failure, continuing
#      with the remaining sources.
#    - Retry an arXiv category once after a single HTTP 429 response.
#    - Retry an arXiv category twice after two HTTP 429 responses.
#    - Fail an arXiv category after a third HTTP 429 response, without
#      an extra wait.
#    - Continue with the next arXiv category after one exhausts its
#      HTTP 429 retries.
#    - Never retry an arXiv category for a non-429 HTTP error.
#    - Stream both collectors' requests, parse a body within the response
#      cap normally, and fail only the oversized source, continuing with
#      the next one, when the cap is exceeded.
#    - Skip an untitled RSS article and a credential-bearing citation
#      without logging its URL, keeping the other articles of the feed.
#    - Keep, in both collectors, the start of a window the caller fixes
#      and the instant after it, drop the instant before it, keep its end
#      for an ordinary run and drop it for a past date, whatever the
#      collector's own clock reads, at the precision extracted.
#    - Search a past date's arXiv window by submittedDate, rounded
#      outward to whole UTC minutes, keep the bare category query of an
#      ordinary run, and drop results a range was ignored for.
#    - Keep the arXiv limit, start, spacing and HTTP 429 and 403 handling
#      for a past date.
#    - Keep only valid, unique articles inside a past window of an
#      unordered feed, and read an empty feed without failing it.
#    - Name the searched window when nothing was collected.
#    - Drop an undated entry in both collectors without reading it as the
#      epoch, keep an entry dated exactly at the epoch, keep scanning an
#      arXiv category past an undated paper, and skip an untitled paper
#      while keeping a titled one without a summary.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt (the command line module imports the whole pipeline)
#
#  Version History:
#  v1.7 2026-12-13
#       Cover missing timestamps, continued collection and rejection of
#       untitled papers.
#  v1.6 2026-12-02
#       Cover the window callers fix for both collectors and the arXiv
#       submission date search of a past date.
#  v1.5 2026-11-11
#       Cover untitled RSS entries and private citation URLs without secret logs.
#  v1.4 2026-11-08
#       Cover the upper bound of the look back window at the collection
#       time, and entries whose time cannot be represented or whose feed URL
#       embeds credentials, for arXiv and for news feeds alike.
#  v1.3 2026-09-22
#       Cover the collector response body cap and that trust_env (proxy
#       use) stays the untouched default.
#  v1.2 2026-09-15
#       Cover bounded retry handling for arXiv HTTP 429 responses.
#  v1.1 2026-09-08
#       Cover HTTPS-only source collection and transport failures.
#  v1.0 2026-08-05
#       Initial release.
#
########################################################################

import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qsl

import cli
from ai_digest import CollectionResult, transport
from ai_digest.analyzer import plain
from ai_digest.collectors import arxiv, news_rss


def _recent_struct_time():
    """ Return a struct_time inside any sane look back window. """
    return datetime.now(timezone.utc).timetuple()


def _feed_entry(link):
    return SimpleNamespace(
        link=link,
        title="Title",
        summary="Summary sentence.",
        published_parsed=_recent_struct_time(),
    )


@unittest.skipUnless(hasattr(time, "tzset"), "requires time.tzset")
class LookBackWindowTest(unittest.TestCase):
    """ The age filter must not depend on the timezone of the host. """

    def setUp(self):
        self.saved_tz = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Tokyo"
        time.tzset()

    def tearDown(self):
        if self.saved_tz is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = self.saved_tz
        time.tzset()

    def entry(self, hours_ago):
        moment = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        return SimpleNamespace(
            link="https://example.test/a",
            title="Title",
            summary="Summary sentence.",
            published_parsed=moment.timetuple(),
        )

    def test_reads_the_timestamp_as_utc(self):
        moment = datetime(2026, 8, 3, 6, 0, tzinfo=timezone.utc)
        raw_entry = SimpleNamespace(published_parsed=moment.timetuple())

        for module in (arxiv, news_rss):
            self.assertEqual(moment, module._entry_datetime(raw_entry))

    def test_keeps_an_entry_inside_the_window(self):
        # Read as local time, an entry 20 hours old looks 29 hours old
        # in Asia/Tokyo and falls out of the 24 hour window.
        raw_entry = self.entry(20)

        for module in (arxiv, news_rss):
            published = module._entry_datetime(raw_entry)
            age = datetime.now(timezone.utc) - published
            self.assertLess(age, timedelta(hours=24))


class _FakeHttpsResponse:
    """ Minimal stand in for the response https_get() yields. """

    def __init__(self, content, status_code=200):
        self.content = content
        self.status_code = status_code

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise transport.requests.HTTPError(
                "{0} error".format(self.status_code), response=self)
        return None

    def iter_content(self, chunk_size=None):
        chunk_size = chunk_size or len(self.content) or 1
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start:start + chunk_size]


def _collect_news(links, lookback_hours=24):
    """ Run the news collector over stubbed feed entries. """
    parsed = SimpleNamespace(
        feed=SimpleNamespace(title="Feed"),
        entries=[_feed_entry(link) for link in links],
    )
    response = _FakeHttpsResponse(b"<rss/>")
    with mock.patch.object(news_rss, "https_get", return_value=response):
        with mock.patch.object(news_rss.feedparser, "parse",
                               return_value=parsed):
            return news_rss.collect(["https://feed.test/rss"], lookback_hours)


class NewsLinkFilterTest(unittest.TestCase):

    def collect(self, links):
        return _collect_news(links).entries

    def test_keeps_http_links(self):
        entries = self.collect(["http://example.test/a"])

        self.assertEqual(1, len(entries))
        self.assertEqual("http://example.test/a", entries[0].url)

    def test_drops_a_script_link(self):
        with self.assertLogs(news_rss.logger, "WARNING") as logged:
            entries = self.collect(["javascript:alert(1)"])

        self.assertEqual([], entries)
        self.assertIn("unusable link", logged.output[0])

    def test_drops_only_the_unsafe_entry(self):
        with self.assertLogs(news_rss.logger, "WARNING"):
            entries = self.collect([
                "javascript:alert(1)",
                "https://example.test/good",
            ])

        self.assertEqual(["https://example.test/good"],
                         [entry.url for entry in entries])

    def test_drops_a_credential_link_without_logging_it(self):
        with self.assertLogs(news_rss.logger, "WARNING") as logged:
            entries = self.collect([
                "https://user:secret@example.test/a",
                "https://example.test/good",
            ])

        self.assertEqual(["https://example.test/good"],
                         [entry.url for entry in entries])
        text = " ".join(logged.output)
        self.assertIn("unusable link", text)
        self.assertNotIn("secret", text)
        self.assertNotIn("user", text)
        self.assertNotIn("example.test/a", text)


class UntitledNewsEntryTest(unittest.TestCase):
    """ An article with no title is skipped and the feed goes on. """

    def collect(self, entries):
        parsed = SimpleNamespace(feed=SimpleNamespace(title="Feed"),
                                 entries=entries)
        with mock.patch.object(news_rss, "https_get",
                               return_value=_FakeHttpsResponse(b"<rss/>")):
            with mock.patch.object(news_rss.feedparser, "parse",
                                   return_value=parsed):
                return news_rss.collect(["https://feed.test/rss"], 24)

    def test_skips_only_the_untitled_article(self):
        untitled = SimpleNamespace(
            link="https://example.test/untitled", title="",
            summary="A valid description",
            published_parsed=_recent_struct_time())
        blank = SimpleNamespace(
            link="https://example.test/blank", title="  \t ",
            summary="A valid description",
            published_parsed=_recent_struct_time())

        with self.assertLogs(news_rss.logger, "WARNING") as logged:
            result = self.collect([
                untitled, blank, _feed_entry("https://example.test/good")])

        self.assertEqual(["https://example.test/good"],
                         [entry.url for entry in result.entries])
        self.assertEqual(["Title"], [entry.title for entry in result.entries])
        self.assertEqual(3, result.items_seen)
        self.assertEqual(0, result.items_outside_window)
        self.assertEqual(0, result.sources_failed)
        text = " ".join(logged.output)
        self.assertIn("without a title", text)
        self.assertNotIn("example.test", text)

    def test_an_untitled_article_does_not_use_up_its_url(self):
        untitled = SimpleNamespace(
            link="https://example.test/a", title="",
            summary="A valid description",
            published_parsed=_recent_struct_time())

        with self.assertLogs(news_rss.logger, "WARNING"):
            result = self.collect([untitled, _feed_entry(
                "https://example.test/a")])

        self.assertEqual(["https://example.test/a"],
                         [entry.url for entry in result.entries])


class ArxivLinkFilterTest(unittest.TestCase):

    def collect(self, links):
        raw_entries = [_feed_entry(link) for link in links]
        with mock.patch.object(arxiv, "_fetch_category",
                               return_value=(raw_entries, "")):
            with mock.patch.object(time, "sleep"):
                return arxiv.collect(["cs.AI"], 10, 24).entries

    def test_keeps_http_links(self):
        entries = self.collect(["http://arxiv.org/abs/2601.00001"])

        self.assertEqual(1, len(entries))
        self.assertEqual("http://arxiv.org/abs/2601.00001", entries[0].url)

    def test_drops_a_script_link(self):
        with self.assertLogs(arxiv.logger, "WARNING") as logged:
            entries = self.collect(["javascript:alert(1)"])

        self.assertEqual([], entries)
        self.assertIn("unusable link", logged.output[0])

    def test_drops_a_credential_link_without_logging_it(self):
        with self.assertLogs(arxiv.logger, "WARNING") as logged:
            entries = self.collect([
                "https://user:secret@arxiv.org/abs/2601.00001",
                "https://arxiv.org/abs/2601.00002",
            ])

        self.assertEqual(["https://arxiv.org/abs/2601.00002"],
                         [entry.url for entry in entries])
        text = " ".join(logged.output)
        self.assertNotIn("secret", text)
        self.assertNotIn("user", text)
        self.assertNotIn("2601.00001", text)


class NewsDirectHttpTargetTest(unittest.TestCase):
    """ A configured feed URL that is not HTTPS must never be requested. """

    def test_a_direct_http_feed_url_is_never_requested(self):
        with mock.patch.object(transport.requests, "Session") as session_cls:
            result = news_rss.collect(["http://feed.test/rss"], 24)

        session_cls.assert_not_called()
        self.assertEqual([], result.entries)
        self.assertEqual(1, result.sources_total)
        self.assertEqual(1, result.sources_failed)
        self.assertTrue(result.failures)


class ArxivEndpointTest(unittest.TestCase):
    """ The arXiv collector must request the HTTPS endpoint. """

    def test_fetch_category_requests_the_https_endpoint(self):
        response = _FakeHttpsResponse(b"<feed></feed>")
        parsed = SimpleNamespace(entries=[], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               return_value=response) as getter:
            with mock.patch.object(arxiv.feedparser, "parse",
                                   return_value=parsed):
                arxiv._fetch_category("cs.AI", 10, 15, "ai-digest")

        url = getter.call_args.args[0]
        self.assertTrue(url.startswith(
            "https://export.arxiv.org/api/query?"))


class ResponseBodyCapTest(unittest.TestCase):
    """
    Both collectors read their body through
    transport.read_capped_content(), which refuses to buffer past
    MAX_COLLECTOR_RESPONSE_BYTES: an oversized source becomes an
    ordinary source failure and the run continues with the rest,
    exactly like any other unreachable source. Streaming is what makes
    the cap actually bound memory, so each collector's request is
    checked too.
    """

    def test_arxiv_streams_the_request(self):
        response = _FakeHttpsResponse(b"<feed></feed>")
        parsed = SimpleNamespace(entries=[], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               return_value=response) as getter:
            with mock.patch.object(arxiv.feedparser, "parse",
                                   return_value=parsed):
                arxiv._fetch_category("cs.AI", 10, 15, "ai-digest")

        self.assertTrue(getter.call_args.kwargs.get("stream"))

    def test_news_streams_the_request(self):
        parsed = SimpleNamespace(feed=SimpleNamespace(title="Feed"),
                                 entries=[])
        response = _FakeHttpsResponse(b"<rss/>")
        with mock.patch.object(news_rss, "https_get",
                               return_value=response) as getter:
            with mock.patch.object(news_rss.feedparser, "parse",
                                   return_value=parsed):
                news_rss.collect(["https://feed.test/rss"], 24)

        self.assertTrue(getter.call_args.kwargs.get("stream"))

    def test_a_body_within_the_cap_still_parses(self):
        body = b"<feed></feed>"
        response = _FakeHttpsResponse(body)
        parsed = SimpleNamespace(
            entries=[_feed_entry("https://arxiv.org/abs/1")], bozo=0)
        with mock.patch.object(arxiv, "https_get", return_value=response):
            with mock.patch.object(arxiv.feedparser, "parse",
                                   return_value=parsed) as parser:
                entries, failure = arxiv._fetch_category(
                    "cs.AI", 10, 15, "ai-digest")

        self.assertEqual("", failure)
        self.assertEqual(1, len(entries))
        parser.assert_called_once_with(body)

    def test_an_oversized_arxiv_category_becomes_an_ordinary_source_failure(
            self):
        oversized = b"x" * (transport.MAX_COLLECTOR_RESPONSE_BYTES + 1)
        response = _FakeHttpsResponse(oversized)
        with mock.patch.object(arxiv, "https_get", return_value=response):
            with self.assertLogs(arxiv.logger, "WARNING"):
                entries, failure = arxiv._fetch_category(
                    "cs.AI", 10, 15, "ai-digest")

        self.assertEqual([], entries)
        self.assertTrue(failure)

    def test_an_oversized_feed_becomes_an_ordinary_source_failure(self):
        oversized = b"x" * (transport.MAX_COLLECTOR_RESPONSE_BYTES + 1)
        response = _FakeHttpsResponse(oversized)
        with mock.patch.object(news_rss, "https_get", return_value=response):
            with self.assertLogs(news_rss.logger, "WARNING"):
                result = news_rss.collect(["https://feed.test/rss"], 24)

        self.assertEqual([], result.entries)
        self.assertEqual(1, result.sources_failed)
        self.assertTrue(result.failures)

    def test_arxiv_does_not_override_trust_env(self):
        # Unlike the image resolver, collectors keep using whatever
        # proxy the environment configures.
        response = _FakeHttpsResponse(b"<feed></feed>")
        parsed = SimpleNamespace(entries=[], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               return_value=response) as getter:
            with mock.patch.object(arxiv.feedparser, "parse",
                                   return_value=parsed):
                arxiv._fetch_category("cs.AI", 10, 15, "ai-digest")

        self.assertNotIn("trust_env", getter.call_args.kwargs)

    def test_news_does_not_override_trust_env(self):
        parsed = SimpleNamespace(feed=SimpleNamespace(title="Feed"),
                                 entries=[])
        response = _FakeHttpsResponse(b"<rss/>")
        with mock.patch.object(news_rss, "https_get",
                               return_value=response) as getter:
            with mock.patch.object(news_rss.feedparser, "parse",
                                   return_value=parsed):
                news_rss.collect(["https://feed.test/rss"], 24)

        self.assertNotIn("trust_env", getter.call_args.kwargs)

    def test_continues_with_the_next_feed_after_an_oversized_one(self):
        oversized = b"x" * (transport.MAX_COLLECTOR_RESPONSE_BYTES + 1)
        parsed = SimpleNamespace(
            feed=SimpleNamespace(title="Feed"),
            entries=[_feed_entry("https://example.test/ok")])
        with mock.patch.object(news_rss, "https_get", side_effect=[
                _FakeHttpsResponse(oversized), _FakeHttpsResponse(b"<rss/>")]):
            with mock.patch.object(news_rss.feedparser, "parse",
                                   return_value=parsed):
                with self.assertLogs(news_rss.logger, "WARNING"):
                    result = news_rss.collect(
                        ["https://feed.test/big", "https://feed.test/ok"],
                        24)

        self.assertEqual(2, result.sources_total)
        self.assertEqual(1, result.sources_failed)
        self.assertEqual(1, result.sources_read)
        self.assertEqual(1, len(result.entries))


class ArxivRateLimitRetryTest(unittest.TestCase):
    """
    HTTP 429 pauses and retries a single arXiv category up to twice
    before it becomes an ordinary category failure. Any other failure,
    including a 429 on the third attempt, is not retried.
    """

    def test_retries_once_after_a_single_429(self):
        responses = [_FakeHttpsResponse(b"", status_code=429),
                     _FakeHttpsResponse(b"<feed></feed>")]
        parsed = SimpleNamespace(
            entries=[_feed_entry("https://arxiv.org/abs/1")], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               side_effect=responses) as getter:
            with mock.patch.object(arxiv.feedparser, "parse",
                                   return_value=parsed):
                with mock.patch.object(time, "sleep") as sleeper:
                    with self.assertLogs(arxiv.logger, "WARNING") as logged:
                        entries, failure = arxiv._fetch_category(
                            "cs.AI", 10, 15, "ai-digest")

        self.assertEqual(2, getter.call_count)
        sleeper.assert_called_once_with(30.0)
        self.assertEqual("", failure)
        self.assertEqual(1, len(entries))
        self.assertIn("30 seconds (1/2)", logged.output[0])

    def test_retries_twice_after_two_429s(self):
        responses = [_FakeHttpsResponse(b"", status_code=429),
                     _FakeHttpsResponse(b"", status_code=429),
                     _FakeHttpsResponse(b"<feed></feed>")]
        parsed = SimpleNamespace(
            entries=[_feed_entry("https://arxiv.org/abs/1")], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               side_effect=responses) as getter:
            with mock.patch.object(arxiv.feedparser, "parse",
                                   return_value=parsed):
                with mock.patch.object(time, "sleep") as sleeper:
                    with self.assertLogs(arxiv.logger, "WARNING") as logged:
                        entries, failure = arxiv._fetch_category(
                            "cs.AI", 10, 15, "ai-digest")

        self.assertEqual(3, getter.call_count)
        self.assertEqual([mock.call(30.0), mock.call(60.0)],
                         sleeper.call_args_list)
        self.assertEqual("", failure)
        self.assertEqual(1, len(entries))
        self.assertIn("30 seconds (1/2)", logged.output[0])
        self.assertIn("60 seconds (2/2)", logged.output[1])

    def test_fails_the_category_after_three_429s(self):
        responses = [_FakeHttpsResponse(b"", status_code=429),
                     _FakeHttpsResponse(b"", status_code=429),
                     _FakeHttpsResponse(b"", status_code=429)]
        with mock.patch.object(arxiv, "https_get",
                               side_effect=responses) as getter:
            with mock.patch.object(time, "sleep") as sleeper:
                with self.assertLogs(arxiv.logger, "WARNING"):
                    entries, failure = arxiv._fetch_category(
                        "cs.AI", 10, 15, "ai-digest")

        self.assertEqual(3, getter.call_count)
        self.assertEqual([mock.call(30.0), mock.call(60.0)],
                         sleeper.call_args_list)
        self.assertEqual([], entries)
        self.assertTrue(failure)

    def test_continues_with_the_next_category_after_exhausted_429s(self):
        with mock.patch.object(arxiv, "_fetch_category", side_effect=[
            ([], "429 error"),
            ([_feed_entry("https://arxiv.org/abs/2")], ""),
        ]):
            with mock.patch.object(time, "sleep"):
                result = arxiv.collect(["cs.AI", "cs.LG"], 10, 24)

        self.assertEqual(2, result.sources_total)
        self.assertEqual(1, result.sources_failed)
        self.assertEqual(1, result.sources_read)
        self.assertTrue(any("cs.AI" in failure
                            for failure in result.failures))
        self.assertEqual(1, len(result.entries))

    def test_does_not_retry_a_non_429_error(self):
        responses = [_FakeHttpsResponse(b"", status_code=500)]
        with mock.patch.object(arxiv, "https_get",
                               side_effect=responses) as getter:
            with mock.patch.object(time, "sleep") as sleeper:
                with self.assertLogs(arxiv.logger, "WARNING"):
                    entries, failure = arxiv._fetch_category(
                        "cs.AI", 10, 15, "ai-digest")

        self.assertEqual(1, getter.call_count)
        sleeper.assert_not_called()
        self.assertEqual([], entries)
        self.assertTrue(failure)


class TransportFailureMappingTest(unittest.TestCase):
    """
    A transport refusal (HTTPSOnlyError, TooManyRedirects) must be
    counted as an ordinary source failure, and the remaining sources
    must still be attempted.
    """

    def test_https_only_error_fails_an_arxiv_category(self):
        with mock.patch.object(arxiv, "https_get",
                               side_effect=transport.HTTPSOnlyError(
                                   "refusing downgrade")):
            with mock.patch.object(time, "sleep"):
                result = arxiv.collect(["cs.AI", "cs.LG"], 10, 24)

        self.assertEqual(2, result.sources_failed)
        self.assertEqual(0, result.sources_read)

    def test_too_many_redirects_fails_one_feed_and_the_rest_continue(self):
        good_response = _FakeHttpsResponse(b"<rss/>")
        parsed = SimpleNamespace(
            feed=SimpleNamespace(title="Feed"),
            entries=[_feed_entry("https://example.test/a")],
        )
        with mock.patch.object(news_rss, "https_get", side_effect=[
            transport.requests.TooManyRedirects("redirect loop"),
            good_response,
        ]):
            with mock.patch.object(news_rss.feedparser, "parse",
                                   return_value=parsed):
                result = news_rss.collect(
                    ["https://feed.test/a", "https://feed.test/b"], 24)

        self.assertEqual(2, result.sources_total)
        self.assertEqual(1, result.sources_failed)
        self.assertEqual(1, len(result.entries))


REFERENCE_TIME = datetime(2026, 11, 7, 12, 0, 0, tzinfo=timezone.utc)


def _entry_at(link, moment):
    return SimpleNamespace(link=link, title="Title", summary="Summary.",
                           published_parsed=moment.timetuple())


class WindowUpperBoundTest(unittest.TestCase):
    """ An entry is kept only within T - LOOKBACK_HOURS and T inclusive. """

    HOURS = 24

    def entries(self):
        lower = REFERENCE_TIME - timedelta(hours=self.HOURS)
        return [
            _entry_at("https://example.test/future",
                      REFERENCE_TIME + timedelta(seconds=1)),
            _entry_at("https://example.test/now", REFERENCE_TIME),
            _entry_at("https://example.test/inside",
                      REFERENCE_TIME - timedelta(hours=1)),
            _entry_at("https://example.test/lower", lower),
            _entry_at("https://example.test/past",
                      lower - timedelta(seconds=1)),
        ]

    def collect_news(self):
        parsed = SimpleNamespace(entries=self.entries(),
                                 feed=SimpleNamespace(title="Feed"))
        with mock.patch.object(news_rss, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(news_rss, "https_get"), \
                mock.patch.object(news_rss, "read_capped_content",
                                  return_value=b""), \
                mock.patch.object(news_rss.feedparser, "parse",
                                  return_value=parsed):
            return news_rss.collect(["https://feed.test/rss"], self.HOURS)

    def collect_arxiv(self):
        with mock.patch.object(arxiv, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(arxiv, "_fetch_category",
                                  return_value=(self.entries(), "")):
            return arxiv.collect(["cs.AI"], 10, self.HOURS)

    def check(self, result):
        self.assertEqual(
            ["https://example.test/now", "https://example.test/inside",
             "https://example.test/lower"],
            [entry.url for entry in result.entries])
        self.assertEqual(5, result.items_seen)
        self.assertEqual(2, result.items_outside_window)
        self.assertEqual(0, result.sources_failed)

    def test_news_keeps_the_window_bounds_and_drops_the_future(self):
        self.check(self.collect_news())

    def test_arxiv_keeps_the_window_bounds_and_drops_the_future(self):
        self.check(self.collect_arxiv())

    @unittest.skipUnless(hasattr(time, "tzset"), "requires time.tzset")
    def test_the_bounds_do_not_depend_on_the_host_timezone(self):
        saved = os.environ.get("TZ")
        os.environ["TZ"] = "Pacific/Auckland"
        time.tzset()
        try:
            self.check(self.collect_news())
            self.check(self.collect_arxiv())
        finally:
            if saved is None:
                del os.environ["TZ"]
            else:
                os.environ["TZ"] = saved
            time.tzset()

    def test_a_failed_source_does_not_stop_the_other_one_from_filtering(self):
        error = news_rss.requests.ConnectionError("unreachable")
        parsed = SimpleNamespace(entries=self.entries(),
                                 feed=SimpleNamespace(title="Feed"))
        with mock.patch.object(news_rss, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(news_rss, "https_get",
                                  side_effect=[error, mock.MagicMock()]), \
                mock.patch.object(news_rss, "read_capped_content",
                                  return_value=b""), \
                mock.patch.object(news_rss.feedparser, "parse",
                                  return_value=parsed):
            with self.assertLogs(news_rss.logger, "WARNING"):
                result = news_rss.collect(
                    ["https://down.test/rss", "https://feed.test/rss"],
                    self.HOURS)

        self.assertEqual(1, result.sources_failed)
        self.assertEqual(3, len(result.entries))

    def test_everything_in_the_future_is_an_empty_window(self):
        future = [_entry_at("https://example.test/f",
                            REFERENCE_TIME + timedelta(hours=2))]
        with mock.patch.object(arxiv, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(arxiv, "_fetch_category",
                                  return_value=(future, "")):
            result = arxiv.collect(["cs.AI"], 10, self.HOURS)

        self.assertEqual([], result.entries)
        self.assertEqual(1, result.items_outside_window)


class _Tuple:
    """ A struct_time stand in whose year can be forced out of range. """

    @staticmethod
    def with_year(year):
        moment = (REFERENCE_TIME - timedelta(hours=1)).timetuple()
        return (year,) + tuple(moment)[1:]


class UnrepresentableTimeTest(unittest.TestCase):
    """ One entry with an impossible time must not affect the others. """

    def entries(self, years):
        entries = [SimpleNamespace(
            link="https://example.test/bad{0}".format(year), title="T",
            summary="S", published_parsed=_Tuple.with_year(year))
            for year in years]
        entries.append(_entry_at("https://example.test/good",
                                 REFERENCE_TIME - timedelta(hours=1)))
        return entries

    def collect_news(self, entries):
        parsed = SimpleNamespace(entries=entries,
                                 feed=SimpleNamespace(title="Feed"))
        with mock.patch.object(news_rss, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(news_rss, "https_get"), \
                mock.patch.object(news_rss, "read_capped_content",
                                  return_value=b""), \
                mock.patch.object(news_rss.feedparser, "parse",
                                  return_value=parsed):
            with self.assertLogs(news_rss.logger, "WARNING") as logs:
                result = news_rss.collect(["https://feed.test/rss"], 24)
        return result, logs.output

    def collect_arxiv(self, entries):
        with mock.patch.object(arxiv, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(arxiv, "_fetch_category",
                                  return_value=(entries, "")):
            with self.assertLogs(arxiv.logger, "WARNING") as logs:
                # Guarantees at least one record, so the block never fails
                # on a pass that, correctly, has nothing to warn about.
                arxiv.logger.warning("collection started")
                result = arxiv.collect(["cs.AI"], 10, 24)
        return result, [line for line in logs.output
                        if "collection started" not in line]

    def test_year_zero_and_year_10000_are_dropped_alone(self):
        for name, collect in (("news", self.collect_news),
                              ("arxiv", self.collect_arxiv)):
            with self.subTest(source=name):
                result, output = collect(self.entries([0, 10000]))

                self.assertEqual(["https://example.test/good"],
                                 [entry.url for entry in result.entries])
                self.assertEqual(0, result.sources_failed)
                self.assertEqual(3, result.items_seen)
                self.assertEqual(0, result.items_outside_window)
                self.assertEqual(2, len(output))
                self.assertFalse(any("example.test" in line
                                     for line in output))

    def test_an_unrepresentable_entry_after_an_old_one_is_not_counted(self):
        old = _entry_at("https://example.test/old",
                        REFERENCE_TIME - timedelta(hours=48))
        bad = SimpleNamespace(link="https://example.test/bad", title="T",
                              summary="S",
                              published_parsed=_Tuple.with_year(0))
        result, _ = self.collect_arxiv([old, bad])

        self.assertEqual([], result.entries)
        self.assertEqual(1, result.items_outside_window)

    def test_a_valid_time_is_read_unchanged(self):
        moment = datetime(2026, 11, 7, 11, 0, tzinfo=timezone.utc)
        raw_entry = SimpleNamespace(published_parsed=moment.timetuple())
        for module in (arxiv, news_rss):
            self.assertEqual(moment, module._entry_datetime(raw_entry))

    def test_the_helper_raises_value_error_for_the_two_years(self):
        for module in (arxiv, news_rss):
            for year in (0, 10000):
                raw_entry = SimpleNamespace(
                    published_parsed=_Tuple.with_year(year))
                with self.assertRaises(ValueError):
                    module._entry_datetime(raw_entry)


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class MissingTimeAndTitleTest(unittest.TestCase):
    """
    An entry without a usable timestamp is dropped on its own, without
    being read as the epoch, and an untitled paper is skipped while the
    other papers of its category are kept.
    """

    def test_an_undated_entry_is_not_read_as_the_epoch(self):
        end = EPOCH + timedelta(hours=24)
        entries = [
            _entry_at("https://example.test/epoch", EPOCH),
            SimpleNamespace(link="https://example.test/undated", title="T",
                            summary="S"),
            _entry_at("https://example.test/later",
                      EPOCH + timedelta(hours=1)),
        ]
        parsed = SimpleNamespace(entries=entries,
                                 feed=SimpleNamespace(title="Feed"))
        for name in ("news", "arxiv"):
            with self.subTest(source=name):
                if name == "news":
                    with mock.patch.object(news_rss, "https_get"), \
                            mock.patch.object(news_rss, "read_capped_content",
                                              return_value=b""), \
                            mock.patch.object(news_rss.feedparser, "parse",
                                              return_value=parsed):
                        with self.assertLogs(news_rss.logger,
                                             "WARNING") as logs:
                            result = news_rss.collect(
                                ["https://feed.test/rss"], 48, 15, "ua",
                                end, True)
                else:
                    with mock.patch.object(arxiv, "_fetch_category",
                                           return_value=(entries, "")):
                        with self.assertLogs(arxiv.logger, "WARNING") as logs:
                            result = arxiv.collect(["cs.AI"], 10, 48, 15,
                                                   "ua", end, True)

                self.assertEqual(
                    ["https://example.test/later",
                     "https://example.test/epoch"],
                    [entry.url for entry in result.entries])
                self.assertEqual(3, result.items_seen)
                self.assertEqual(0, result.items_outside_window)
                self.assertEqual(0, result.sources_failed)
                self.assertEqual(1, len(logs.output))
                self.assertIn("missing or unrepresentable", logs.output[0])
                self.assertNotIn("example.test", logs.output[0])

    def test_an_undated_paper_does_not_end_the_category(self):
        entries = [
            _entry_at("https://example.test/first",
                      REFERENCE_TIME - timedelta(hours=1)),
            SimpleNamespace(link="https://example.test/undated", title="T",
                            summary="S"),
            _entry_at("https://example.test/second",
                      REFERENCE_TIME - timedelta(hours=2)),
        ]
        with mock.patch.object(arxiv, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(arxiv, "_fetch_category",
                                  return_value=(entries, "")):
            with self.assertLogs(arxiv.logger, "WARNING"):
                result = arxiv.collect(["cs.AI"], 10, 24)

        self.assertEqual(
            ["https://example.test/first", "https://example.test/second"],
            [entry.url for entry in result.entries])
        self.assertEqual(3, result.items_seen)
        self.assertEqual(0, result.items_outside_window)
        self.assertEqual(0, result.sources_failed)

    def test_an_untitled_paper_is_skipped_and_the_others_are_kept(self):
        inside = REFERENCE_TIME - timedelta(hours=1)
        entries = [
            SimpleNamespace(link="https://example.test/paper", title=" \n ",
                            summary="Summary.",
                            published_parsed=inside.timetuple()),
            SimpleNamespace(link="https://example.test/paper",
                            title="Valid title", summary="",
                            published_parsed=inside.timetuple()),
        ]
        with mock.patch.object(arxiv, "_utc_now",
                               return_value=REFERENCE_TIME), \
                mock.patch.object(arxiv, "_fetch_category",
                                  return_value=(entries, "")):
            with self.assertLogs(arxiv.logger, "WARNING") as logs:
                result = arxiv.collect(["cs.AI"], 10, 24)

        self.assertEqual(["Valid title"],
                         [entry.title for entry in result.entries])
        self.assertEqual(["https://example.test/paper"],
                         [entry.url for entry in result.entries])
        self.assertEqual(1, len(logs.output))
        self.assertIn("without a title", logs.output[0])
        topics = plain.summarize(result.entries, 6)
        self.assertEqual(1, len(topics))
        self.assertEqual("Valid title", topics[0].title)
        self.assertEqual(["Valid title"], topics[0].bullets)


class FeedCredentialTest(unittest.TestCase):
    """ A credential-bearing feed URL is never requested or reported. """

    SECRET = "hunter2-not-real"

    def collect(self, url, parsed=None):
        with mock.patch.object(news_rss, "https_get") as getter:
            if parsed is not None:
                getter.return_value = _FakeHttpsResponse(b"<rss/>")
            with mock.patch.object(news_rss.feedparser, "parse",
                                   return_value=parsed), \
                    self.assertLogs(news_rss.logger, "WARNING") as logs:
                result = news_rss.collect([url], 24)
        return result, getter, logs.output

    def test_a_credential_url_is_refused_without_a_request(self):
        for url in ("https://reader:{0}@feeds.example.org/rss".format(
                        self.SECRET),
                    "https://{0}@feeds.example.org/rss".format(self.SECRET),
                    "https://@feeds.example.org/rss",
                    "http://reader:{0}@feeds.example.org/rss".format(
                        self.SECRET),
                    "https://reader:{0}@[broken/rss".format(self.SECRET)):
            with self.subTest(url=url):
                result, getter, output = self.collect(url)

                getter.assert_not_called()
                self.assertEqual(1, result.sources_failed)
                text = " ".join(result.failures + output)
                self.assertNotIn(self.SECRET, text)
                self.assertNotIn("reader", text)
                if "[broken" not in url:
                    self.assertIn("feeds.example.org", text)

    def test_the_origin_of_an_untitled_feed_has_no_userinfo(self):
        self.assertEqual("feeds.example.org", news_rss._feed_origin(
            SimpleNamespace(feed=SimpleNamespace()),
            "https://reader:{0}@feeds.example.org/rss".format(self.SECRET)))

    def test_a_plain_https_feed_is_still_collected(self):
        parsed = SimpleNamespace(
            feed=SimpleNamespace(),
            entries=[_feed_entry("https://example.test/a")])
        with mock.patch.object(news_rss, "https_get",
                               return_value=_FakeHttpsResponse(b"<rss/>")), \
                mock.patch.object(news_rss.feedparser, "parse",
                                  return_value=parsed):
            result = news_rss.collect(["https://feeds.example.org/rss"], 24)

        self.assertEqual(0, result.sources_failed)
        self.assertEqual("feeds.example.org", result.entries[0].origin)


class CollectionOutcomeTest(unittest.TestCase):
    """ An empty pass must say whether the sources could be read. """

    def test_reports_a_failed_feed(self):
        error = news_rss.requests.ConnectionError("name resolution failed")
        with mock.patch.object(news_rss, "https_get", side_effect=error):
            with self.assertLogs(news_rss.logger, "WARNING"):
                result = news_rss.collect(["https://feed.test/rss"], 24)

        self.assertEqual([], result.entries)
        self.assertEqual(1, result.sources_total)
        self.assertEqual(1, result.sources_failed)
        self.assertEqual(0, result.items_seen)
        self.assertIn("name resolution failed", result.failures[0])

    def test_reports_a_read_feed_without_recent_entry(self):
        with mock.patch.object(news_rss, "_entry_datetime",
                               return_value=datetime(2020, 1, 1,
                                                     tzinfo=timezone.utc)):
            result = _collect_news(["https://example.test/a"])

        self.assertEqual([], result.entries)
        self.assertEqual(0, result.sources_failed)
        self.assertEqual(1, result.items_seen)
        self.assertEqual(1, result.items_outside_window)

    def test_reports_a_failed_arxiv_category(self):
        with mock.patch.object(arxiv, "_fetch_category",
                               return_value=([], "timed out")):
            with mock.patch.object(time, "sleep"):
                result = arxiv.collect(["cs.AI", "cs.LG"], 10, 24)

        self.assertEqual(2, result.sources_failed)
        self.assertEqual(0, result.sources_read)
        self.assertEqual(["arXiv cs.AI: timed out", "arXiv cs.LG: timed out"],
                         result.failures)

    def test_merges_two_passes(self):
        papers = CollectionResult(sources_total=2, sources_failed=1,
                                  items_seen=5, items_outside_window=5,
                                  failures=["arXiv cs.AI: timed out"])
        news = CollectionResult(sources_total=3, items_seen=7,
                                items_outside_window=7)

        merged = papers.merge(news)

        self.assertEqual(5, merged.sources_total)
        self.assertEqual(1, merged.sources_failed)
        self.assertEqual(4, merged.sources_read)
        self.assertEqual(12, merged.items_seen)
        self.assertEqual(["arXiv cs.AI: timed out"], merged.failures)


class EmptyCollectionMessageTest(unittest.TestCase):
    """ The message must name the cause instead of listing them all. """

    def describe(self, **kwargs):
        return cli.describe_empty_collection(CollectionResult(**kwargs), 48)

    def test_no_source_configured(self):
        message = self.describe(sources_total=0)

        self.assertIn("no source configured", message)

    def test_every_source_failed(self):
        message = self.describe(sources_total=2, sources_failed=2,
                                failures=["a: timed out", "b: timed out"])

        self.assertIn("all 2 sources failed", message)
        self.assertIn("network connection", message)
        self.assertIn("a: timed out", message)

    def test_sources_answered_with_nothing_recent(self):
        message = self.describe(sources_total=4, items_seen=120,
                                items_outside_window=120)

        self.assertIn("4 of 4 sources responded and returned 120 items", message)
        self.assertIn("last 48 hours", message)
        self.assertNotIn("network connection", message)

    def test_sources_answered_empty(self):
        message = self.describe(sources_total=4)

        self.assertIn("returned no items", message)
        self.assertIn("ARXIV_CATEGORIES", message)

    def test_mentions_the_failed_sources_of_a_partial_pass(self):
        message = self.describe(sources_total=4, sources_failed=1,
                                items_seen=30, items_outside_window=30,
                                failures=["b: timed out"])

        self.assertIn("3 of 4 sources responded", message)
        self.assertIn("The remaining 1 could not be read", message)
        self.assertIn("b: timed out", message)

    def test_names_the_searched_window_instead_of_the_last_hours(self):
        message = cli.describe_empty_collection(
            CollectionResult(sources_total=2, items_seen=9,
                             items_outside_window=9), 24,
            "between 2026-12-01T15:00:00+00:00 and "
            "2026-12-02T15:00:00+00:00")

        self.assertIn("none of them published between "
                      "2026-12-01T15:00:00+00:00 and "
                      "2026-12-02T15:00:00+00:00", message)
        self.assertNotIn("last 24 hours", message)


# The window of 2026-12-02 on a host in Japan: 24 hours that end at the
# midnight after that date, 2026-12-03 00:00 JST, written out in UTC.
PAST_START = datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone.utc)
PAST_END = datetime(2026, 12, 2, 15, 0, 0, tzinfo=timezone.utc)
# The moment the collectors are made to believe it is: later than the
# window, and on another day, so that a collector reading its own clock
# instead of the end it is given would keep a different set.
COLLECTOR_CLOCK = datetime(2026, 12, 3, 1, 47, 0, tzinfo=timezone.utc)
ONE_SECOND = timedelta(seconds=1)


def _boundary_entries(start, end):
    """ Return entries just around both edges of a window, unordered. """
    return [
        _entry_at("https://example.test/after-end", end + ONE_SECOND),
        _entry_at("https://example.test/before-start", start - ONE_SECOND),
        _entry_at("https://example.test/at-start", start),
        _entry_at("https://example.test/at-end", end),
        _entry_at("https://example.test/after-start", start + ONE_SECOND),
        _entry_at("https://example.test/before-end", end - ONE_SECOND),
    ]


def _collect_news_in(entries, end, inclusive, clock=COLLECTOR_CLOCK):
    """ Run the news collector over entries with a given window end. """
    parsed = SimpleNamespace(entries=entries,
                             feed=SimpleNamespace(title="Feed"))
    with mock.patch.object(news_rss, "_utc_now", return_value=clock), \
            mock.patch.object(news_rss, "https_get"), \
            mock.patch.object(news_rss, "read_capped_content",
                              return_value=b""), \
            mock.patch.object(news_rss.feedparser, "parse",
                              return_value=parsed):
        return news_rss.collect(["https://feed.test/rss"], 24, 15, "ua",
                                end, inclusive)


def _collect_arxiv_in(entries, end, inclusive, clock=COLLECTOR_CLOCK):
    """ Run the arXiv collector over entries with a given window end. """
    with mock.patch.object(arxiv, "_utc_now", return_value=clock), \
            mock.patch.object(arxiv, "_fetch_category",
                              return_value=(entries, "")) as fetch:
        result = arxiv.collect(["cs.AI"], 10, 24, 15, "ua", end, inclusive)
    return result, fetch


class CallerWindowTest(unittest.TestCase):
    """
    Both collectors keep exactly the window the caller fixes: from
    window_end less lookback_hours, inclusive, up to window_end, which
    is inclusive for an ordinary run and exclusive for a past date.
    """

    def kept(self, result):
        return sorted(entry.url for entry in result.entries)

    def test_the_start_is_inclusive_in_both_collectors(self):
        for inclusive in (True, False):
            entries = _boundary_entries(PAST_START, PAST_END)
            news = _collect_news_in(entries, PAST_END, inclusive)
            papers, _ = _collect_arxiv_in(
                sorted(entries, key=lambda item: item.published_parsed,
                       reverse=True), PAST_END, inclusive)
            for name, result in (("news", news), ("arxiv", papers)):
                with self.subTest(source=name, inclusive=inclusive):
                    urls = self.kept(result)
                    self.assertIn("https://example.test/at-start", urls)
                    self.assertIn("https://example.test/after-start", urls)
                    self.assertNotIn("https://example.test/before-start",
                                     urls)

    def test_a_past_date_drops_the_end_and_an_ordinary_run_keeps_it(self):
        expected = {
            True: ["https://example.test/after-start",
                   "https://example.test/at-end",
                   "https://example.test/at-start",
                   "https://example.test/before-end"],
            False: ["https://example.test/after-start",
                    "https://example.test/at-start",
                    "https://example.test/before-end"],
        }
        for inclusive, urls in expected.items():
            entries = _boundary_entries(PAST_START, PAST_END)
            news = _collect_news_in(entries, PAST_END, inclusive)
            papers, _ = _collect_arxiv_in(
                sorted(entries, key=lambda item: item.published_parsed,
                       reverse=True), PAST_END, inclusive)
            for name, result in (("news", news), ("arxiv", papers)):
                with self.subTest(source=name, inclusive=inclusive):
                    self.assertEqual(urls, self.kept(result))
                    # Everything else was seen and counted, not lost.
                    self.assertEqual(6, result.items_seen)
                    self.assertEqual(6 - len(urls),
                                     result.items_outside_window)

    def test_the_window_does_not_follow_the_collector_clock(self):
        entries = _boundary_entries(PAST_START, PAST_END)
        ordered = sorted(entries, key=lambda item: item.published_parsed,
                         reverse=True)
        clocks = (COLLECTOR_CLOCK, COLLECTOR_CLOCK + timedelta(hours=9),
                  PAST_START - timedelta(days=3))
        news = [self.kept(_collect_news_in(entries, PAST_END, False, clock))
                for clock in clocks]
        papers = [self.kept(_collect_arxiv_in(ordered, PAST_END, False,
                                              clock)[0])
                  for clock in clocks]

        self.assertEqual(1, len({tuple(urls) for urls in news + papers}))

    def test_the_timestamp_precision_is_kept(self):
        moment = PAST_START + timedelta(hours=3, seconds=7)
        result = _collect_news_in(
            [_entry_at("https://example.test/a", moment)], PAST_END, False)

        self.assertEqual(moment.isoformat(), result.entries[0].published)

    def test_without_an_end_the_collector_clock_is_used_as_before(self):
        entries = [_entry_at("https://example.test/now", COLLECTOR_CLOCK),
                   _entry_at("https://example.test/later",
                             COLLECTOR_CLOCK + ONE_SECOND)]
        result = _collect_news_in(entries, None, True)

        self.assertEqual(["https://example.test/now"], self.kept(result))


class PastDateArxivQueryTest(unittest.TestCase):
    """
    A past date searches each arXiv category by the submittedDate range
    of its window, rounded outward to whole UTC minutes, while an
    ordinary run keeps the query it always sent.
    """

    def requested(self, start, end, category="cs.AI", max_results=60):
        """ Return the decoded query string of one category request. """
        parsed = SimpleNamespace(entries=[], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               return_value=_FakeHttpsResponse(b"<feed/>")
                               ) as getter, \
                mock.patch.object(arxiv.feedparser, "parse",
                                  return_value=parsed):
            arxiv._fetch_category(category, max_results, 15, "ua", start, end)
        url = getter.call_args.args[0]
        endpoint, _, query = url.partition("?")
        return endpoint, dict(parse_qsl(query))

    def test_a_past_date_adds_the_range_to_the_category(self):
        endpoint, query = self.requested(PAST_START, PAST_END)

        self.assertEqual("https://export.arxiv.org/api/query", endpoint)
        self.assertEqual("cat:cs.AI AND submittedDate:"
                         "[202612011500 TO 202612021500]",
                         query["search_query"])
        self.assertEqual({"start": "0", "max_results": "60",
                          "sortBy": "submittedDate",
                          "sortOrder": "descending"},
                         {key: value for key, value in query.items()
                          if key != "search_query"})

    def test_rounding_widens_the_range_and_never_narrows_it(self):
        start = datetime(2026, 12, 1, 15, 0, 59, 500000, tzinfo=timezone.utc)
        end = datetime(2026, 12, 2, 15, 0, 0, 1, tzinfo=timezone.utc)
        _, query = self.requested(start, end)

        self.assertEqual("cat:cs.AI AND submittedDate:"
                         "[202612011500 TO 202612021501]",
                         query["search_query"])

    def test_an_aware_local_end_is_searched_in_utc(self):
        tokyo = timezone(timedelta(hours=9))
        _, query = self.requested(PAST_START.astimezone(tokyo),
                                  PAST_END.astimezone(tokyo))

        self.assertIn("[202612011500 TO 202612021500]",
                      query["search_query"])

    def test_an_ordinary_run_keeps_the_bare_category_query(self):
        _, query = self.requested(None, None)

        self.assertEqual("cat:cs.AI", query["search_query"])

    def test_collect_searches_by_range_only_for_a_past_date(self):
        for inclusive, expected in (
                (False, (PAST_START, PAST_END)), (True, (None, None))):
            with self.subTest(inclusive=inclusive):
                _, fetch = _collect_arxiv_in([], PAST_END, inclusive)
                self.assertEqual(expected, fetch.call_args.args[4:6])

    def test_results_outside_a_range_the_api_ignored_are_dropped(self):
        # The newest papers, as if the range had not been applied: the
        # exact window still decides what is kept.
        newest = [
            _entry_at("https://arxiv.org/abs/new", COLLECTOR_CLOCK),
            _entry_at("https://arxiv.org/abs/end", PAST_END),
            _entry_at("https://arxiv.org/abs/in", PAST_END - ONE_SECOND),
            _entry_at("https://arxiv.org/abs/old", PAST_START - ONE_SECOND),
        ]
        result, _ = _collect_arxiv_in(newest, PAST_END, False)

        self.assertEqual(["https://arxiv.org/abs/in"],
                         [entry.url for entry in result.entries])
        self.assertEqual(3, result.items_outside_window)

    def test_limits_retries_and_pacing_stay_as_they_were(self):
        categories = ["cs.AI", "cs.LG", "cs.CL"]
        rate_limited = [_FakeHttpsResponse(b"", status_code=429)] * 3
        responses = (rate_limited
                     + [_FakeHttpsResponse(b"", status_code=403)]
                     + [_FakeHttpsResponse(b"<feed/>")])
        parsed = SimpleNamespace(
            entries=[_entry_at("https://arxiv.org/abs/1",
                               PAST_END - timedelta(hours=1))], bozo=0)
        with mock.patch.object(arxiv, "https_get",
                               side_effect=responses) as getter, \
                mock.patch.object(arxiv.feedparser, "parse",
                                  return_value=parsed), \
                mock.patch.object(time, "sleep") as sleeper, \
                self.assertLogs(arxiv.logger, "WARNING"):
            result = arxiv.collect(categories, 25, 24, 15, "ua", PAST_END,
                                   False)

        self.assertEqual(5, getter.call_count)
        self.assertEqual([mock.call(30.0), mock.call(60.0), mock.call(3.0),
                          mock.call(3.0)], sleeper.call_args_list)
        for call in getter.call_args_list:
            query = dict(parse_qsl(call.args[0].partition("?")[2]))
            self.assertEqual("25", query["max_results"])
            self.assertEqual("0", query["start"])
        self.assertEqual(2, result.sources_failed)
        self.assertEqual(1, result.sources_read)
        self.assertEqual(["https://arxiv.org/abs/1"],
                         [entry.url for entry in result.entries])


class PastDateFeedTest(unittest.TestCase):
    """
    A past date reads a feed in whatever order it lists its articles,
    keeps the ones inside the window, and still validates and
    deduplicates them as before.
    """

    def test_keeps_valid_articles_inside_the_window_of_an_unordered_feed(
            self):
        inside = PAST_START + timedelta(hours=6)
        entries = [
            _entry_at("https://example.test/newer", COLLECTOR_CLOCK),
            _entry_at("https://example.test/a", inside),
            _entry_at("https://example.test/older",
                      PAST_START - timedelta(days=2)),
            _entry_at("https://example.test/a", inside + ONE_SECOND),
            SimpleNamespace(link="https://example.test/untitled", title=" ",
                            summary="S", published_parsed=inside.timetuple()),
            SimpleNamespace(link="javascript:alert(1)", title="T",
                            summary="S", published_parsed=inside.timetuple()),
            SimpleNamespace(link="https://example.test/undated", title="T",
                            summary="S"),
            SimpleNamespace(link="https://example.test/bad-year", title="T",
                            summary="S",
                            published_parsed=_Tuple.with_year(10000)),
            _entry_at("https://example.test/b", PAST_END - ONE_SECOND),
        ]
        with self.assertLogs(news_rss.logger, "WARNING"):
            result = _collect_news_in(entries, PAST_END, False)

        self.assertEqual(["https://example.test/b", "https://example.test/a"],
                         [entry.url for entry in result.entries])
        self.assertEqual(9, result.items_seen)
        # The newer and the older entries. The undated entry is invalid.
        self.assertEqual(2, result.items_outside_window)
        self.assertEqual(0, result.sources_failed)

    def test_an_empty_feed_is_read_not_failed(self):
        result = _collect_news_in([], PAST_END, False)

        self.assertEqual(1, result.sources_read)
        self.assertEqual(0, result.sources_failed)
        self.assertEqual([], result.entries)


if __name__ == "__main__":
    unittest.main()
