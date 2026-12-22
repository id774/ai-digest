#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_cli_run.py: Tests for the preflight of cli.py's 'run' command
#
#  Description:
#  This test suite covers the semantic configuration checks command_run()
#  runs before collect_entries() is ever called. The case that matters is
#  the openai-compatible backend with no explicit SUMMARIZER_BASE_URL: it
#  used to reach the OpenAI SDK unset, letting the SDK's own default
#  endpoint decide where the request went, and now it must fail with exit
#  status 1 before a single source is read.
#
#  Each case proves both halves of the contract: the exit status the
#  failing configuration returns, and that collect_entries() was not
#  called for it. A configuration carrying an explicit base URL, set
#  either directly on the Config or through --summarizer-base-url, is
#  checked the other way, proving that preflight lets it reach
#  collect_entries() rather than failing on the same check.
#
#  The NEWS_FEED_URLS cases cover the same shape of check for the
#  effective, post-override feed list: an invalid one fails before
#  collecting regardless of backend, and a valid --news-feed-urls
#  override still reaches collect_entries() despite an invalid
#  lower-priority raw value underneath it.
#
#  No network is used and no source is read: collect_entries(), or for
#  the window cases both collectors, is replaced by a stub for every
#  case.
#
#  The window cases cover the date and the window 'run --date' selects.
#  They fix the clock and set TZ, so they need time.tzset(), and run
#  cli.main() with the plain backend writing into a temporary archive.
#
#  The openai package cases cover the same shape of check for the
#  optional openai-compatible dependency: missing before collecting
#  fails the run immediately, and the check itself never runs for the
#  anthropic-compatible or plain backends, which do not need it.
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
#      python -m unittest tests.test_cli_run
#
#  Test Cases:
#    - Fail with exit status 1 on a missing base URL, before collecting.
#    - Fail with exit status 1 on an empty base URL, before collecting.
#    - Fail with exit status 1 on a whitespace-only base URL, before
#      collecting.
#    - Reach collect_entries() when the Config already carries an
#      explicit base URL.
#    - Reach collect_entries() when --summarizer-base-url supplies the
#      explicit base URL that the Config lacks.
#    - Leave the anthropic-compatible and plain backends unaffected by
#      the same preflight check.
#    - Never reach collect_entries() for an impossible --date, rejected
#      by main() before command_run() runs.
#    - Fail with exit status 1 on an invalid effective NEWS_FEED_URLS,
#      before collecting.
#    - Reach collect_entries() when a valid --news-feed-urls override
#      replaces an invalid lower-priority raw value.
#    - Fail with exit status 1 when the optional openai package is
#      unavailable for the openai-compatible backend, before collecting,
#      proven against both a mocked and the real, genuinely absent
#      package. Leave the other backends unaffected by the check.
#    - Select the report date and the UTC window of 'run' from one fixed
#      clock: no date and today end at that moment inclusive, a past date
#      at the midnight after it in the host's time zone exclusive, and
#      both collectors receive the same end and inclusion.
#    - Refuse a future, impossible, non-ASCII or non-canonical date with
#      usage and exit status 2, reading no setting and no source and
#      leaving the archive unchanged.
#    - Decide past and today on the host's calendar across UTC midnight,
#      and keep the date and window when the clock moves on mid-run.
#    - Use the offset of a past date with daylight saving, the earlier of
#      a repeated midnight and the first instant after a skipped one, and
#      refuse a date the host's calendar skipped.
#    - Refuse a window that cannot be subtracted from its end with exit
#      status 2 for --lookback-hours and 1 for LOOKBACK_HOURS, without a
#      traceback, and leave a setting a valid option replaces unread.
#    - Redact endpoint credentials in normal and verbose run logs, including
#      API responses, exceptions and SDK logs, without changing the request.
#    - Refuse to publish a report whose topic carries the configured
#      credential, before drawing images, leaving the existing report of
#      that date unchanged and no staging directory behind.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt (the window cases run cli.main() and publish)
#
#  Version History:
#  v1.4 2026-12-13
#       Cover credential redaction in run logs and API responses, and refusal
#       to publish reports containing credentials.
#  v1.3 2026-12-02
#       Cover the report date and collection window run --date selects.
#  v1.2 2026-09-23
#       Cover the openai package preflight check before collection.
#  v1.1 2026-09-08
#       Cover HTTPS feed preflight and effective CLI override validation.
#  v1.0 2026-09-05
#       Initial release.
#
########################################################################

import contextlib
import io
import json
import logging
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import cli
import config as config_module
from ai_digest import CollectionResult, Entry
from config import Config


class OpenAiCompatibleBaseUrlPreflightTest(unittest.TestCase):

    def run_with(self, base_url):
        config = Config(summarizer_backend="openai-compatible",
                        summarizer_api_key="key", summarizer_model="m",
                        summarizer_base_url=base_url)
        args = cli.parse_args(["run"])
        # This class is about the base URL check specifically, so the
        # openai package preflight is held fixed here regardless of
        # whether the package happens to be installed in this
        # environment. OpenAiPackagePreflightTest covers that check.
        with mock.patch.object(cli.openai_compat, "package_available",
                              return_value=True):
            with mock.patch.object(
                    cli, "collect_entries",
                    return_value=CollectionResult()) as collect:
                status = cli.command_run(args, config)
        return status, collect

    def test_missing_base_url_fails_before_collecting(self):
        status, collect = self.run_with(None)

        self.assertEqual(1, status)
        collect.assert_not_called()

    def test_empty_base_url_fails_before_collecting(self):
        status, collect = self.run_with("")

        self.assertEqual(1, status)
        collect.assert_not_called()

    def test_whitespace_only_base_url_fails_before_collecting(self):
        status, collect = self.run_with("   ")

        self.assertEqual(1, status)
        collect.assert_not_called()

    def test_configured_base_url_reaches_collection(self):
        _status, collect = self.run_with("https://api.example.test/v1")

        collect.assert_called_once()

    def test_command_line_override_reaches_collection(self):
        config = Config(summarizer_backend="openai-compatible",
                        summarizer_api_key="key", summarizer_model="m",
                        summarizer_base_url=None)
        args = cli.parse_args(["run", "--summarizer-base-url",
                              "https://api.example.test/v1"])
        applied = cli.apply_overrides(config, args)
        with mock.patch.object(cli.openai_compat, "package_available",
                              return_value=True):
            with mock.patch.object(
                    cli, "collect_entries",
                    return_value=CollectionResult()) as collect:
                cli.command_run(args, applied)

        collect.assert_called_once()


class OpenAiPackagePreflightTest(unittest.TestCase):
    """
    The optional openai package must be checked before collecting
    anything, not only when summarize() is finally reached: a run that
    cannot build the client was always going to fail, and collecting
    first only collects entries for a report that will never be produced.
    """

    def run_with(self, package_available):
        config = Config(summarizer_backend="openai-compatible",
                        summarizer_api_key="key", summarizer_model="m",
                        summarizer_base_url="https://api.example.test/v1")
        args = cli.parse_args(["run"])
        with mock.patch.object(cli.openai_compat, "package_available",
                              return_value=package_available):
            with mock.patch.object(
                    cli, "collect_entries",
                    return_value=CollectionResult()) as collect:
                status = cli.command_run(args, config)
        return status, collect

    def test_missing_package_fails_before_collecting(self):
        status, collect = self.run_with(False)

        self.assertEqual(1, status)
        collect.assert_not_called()

    def test_available_package_reaches_collection(self):
        _status, collect = self.run_with(True)

        collect.assert_called_once()

    def test_the_package_is_genuinely_absent_in_this_environment(self):
        # Proves the check against the real package_available(), not
        # just the mocked cases above: this test environment never
        # installs the optional openai package.
        config = Config(summarizer_backend="openai-compatible",
                        summarizer_api_key="key", summarizer_model="m",
                        summarizer_base_url="https://api.example.test/v1")
        args = cli.parse_args(["run"])
        with mock.patch.object(cli, "collect_entries",
                              return_value=CollectionResult()) as collect:
            status = cli.command_run(args, config)

        self.assertEqual(1, status)
        collect.assert_not_called()

    def test_other_backends_never_reach_this_check(self):
        for backend in ("anthropic-compatible", "plain"):
            with self.subTest(backend=backend):
                config = Config(summarizer_backend=backend,
                                summarizer_api_key="key")
                args = cli.parse_args(["run"])
                with mock.patch.object(cli.openai_compat,
                                      "package_available",
                                      return_value=False) as check:
                    with mock.patch.object(
                            cli, "collect_entries",
                            return_value=CollectionResult()) as collect:
                        cli.command_run(args, config)

                check.assert_not_called()
                collect.assert_called_once()


class ExplicitDateEarlyRejectionTest(unittest.TestCase):
    """ An impossible --date must never reach collect_entries(). """

    def test_impossible_date_never_reaches_collection(self):
        # The rejection happens inside parse_args(), called by main()
        # before configuration is loaded or command_run() runs, so this
        # goes through main() rather than command_run() directly.
        with mock.patch.object(cli, "collect_entries",
                              return_value=CollectionResult()) as collect:
            with self.assertRaises(SystemExit) as raised:
                cli.main(["run", "--date", "2026-02-31"])

        self.assertEqual(2, raised.exception.code)
        collect.assert_not_called()


class OtherBackendPreflightTest(unittest.TestCase):
    """ The base URL check must not reach past the openai-compatible backend. """

    def test_anthropic_compatible_with_no_base_url_reaches_collection(self):
        config = Config(summarizer_backend="anthropic-compatible",
                        summarizer_api_key="key", summarizer_base_url=None)
        args = cli.parse_args(["run"])
        with mock.patch.object(cli, "collect_entries",
                              return_value=CollectionResult()) as collect:
            cli.command_run(args, config)

        collect.assert_called_once()

    def test_plain_with_no_base_url_reaches_collection(self):
        config = Config(summarizer_backend="plain", summarizer_base_url=None)
        args = cli.parse_args(["run"])
        with mock.patch.object(cli, "collect_entries",
                              return_value=CollectionResult()) as collect:
            cli.command_run(args, config)

        collect.assert_called_once()


class NewsFeedUrlsPreflightTest(unittest.TestCase):
    """
    An invalid effective NEWS_FEED_URLS must fail command_run() before
    collect_entries() is ever called, and a valid --news-feed-urls
    override must let a lower-priority invalid raw value through to
    collection for that one invocation.
    """

    def test_an_invalid_effective_value_fails_before_collecting(self):
        config = Config(summarizer_backend="plain",
                        news_feed_urls=["http://example.test/feed"])
        args = cli.parse_args(["run"])

        with mock.patch.object(cli, "collect_entries",
                              return_value=CollectionResult()) as collect:
            status = cli.command_run(args, config)

        self.assertEqual(1, status)
        collect.assert_not_called()

    def test_a_valid_override_reaches_collection_despite_the_invalid_base(self):
        config = Config(summarizer_backend="plain",
                        news_feed_urls=["http://old.example/feed"])
        args = cli.parse_args(
            ["run", "--news-feed-urls", "https://new.example/feed"])
        applied = cli.apply_overrides(config, args)

        self.assertEqual(["https://new.example/feed"],
                         applied.news_feed_urls)
        with mock.patch.object(cli, "collect_entries",
                              return_value=CollectionResult()) as collect:
            cli.command_run(args, applied)

        collect.assert_called_once()


# The moment every case below runs at unless it says otherwise:
# 2026-12-03 10:47 on a host in Japan, which is still 2026-12-03 in UTC.
NOW = datetime(2026, 12, 3, 1, 47, 0, tzinfo=timezone.utc)
JAPAN = "JST-9"
# The United States Eastern rules as a POSIX string, which needs no
# zoneinfo file: daylight time from the second Sunday of March to the
# first Sunday of November, at 02:00 local time.
EASTERN = "EST5EDT,M3.2.0,M11.1.0"
# A zone whose changes fall on midnight itself: 2026-03-08 00:00 is
# skipped, and 2026-11-01 00:00 occurs twice.
MIDNIGHT_SHIFTS = "XST3XDT,M3.2.0/0,M11.1.0/1"


def utc(*fields):
    """ Return an aware UTC datetime. """
    return datetime(*fields, tzinfo=timezone.utc)


@contextlib.contextmanager
def host_zone(zone, environment=None):
    """ Run a block with TZ, and only the given variables, in effect. """
    variables = dict(environment or {}, TZ=zone)
    try:
        with mock.patch.dict(os.environ, variables, clear=True):
            time.tzset()
            yield
    finally:
        time.tzset()


def entry(url, published):
    """ Return one collected entry, as a collector would. """
    return Entry(source_type="news", title="Title of {0}".format(url),
                 url=url, summary="One sentence.", published=published,
                 origin="Feed")


@unittest.skipUnless(hasattr(time, "tzset"), "requires time.tzset")
class RunCollectionWindowTest(unittest.TestCase):
    """
    run --date selects the report date and the collection window from
    one reading of the host's clock: today or no date ends the window at
    that reading, inclusive, a past date at the midnight after it in the
    host's time zone, exclusive, and a future date is refused.
    """

    def run_main(self, argv, now=NOW, zone=JAPAN, environment=None):
        """
        Run cli.main() with stub collectors and the plain backend.

        Returns:
            The exit code, the two collector mocks, the stored reports
            by date, the log lines and what argparse wrote to stderr.
        """
        clock = (mock.patch.object(cli, "_now", side_effect=now)
                 if isinstance(now, list)
                 else mock.patch.object(cli, "_now", return_value=now))
        errors = io.StringIO()
        with tempfile.TemporaryDirectory() as data_dir, \
                host_zone(zone, environment), clock, \
                mock.patch.object(config_module, "_dotenv_values",
                                  return_value={}), \
                mock.patch.object(config_module, "detect_font_path",
                                  return_value=None), \
                mock.patch.object(cli.arxiv, "collect", return_value=(
                    CollectionResult(sources_total=1, entries=[entry(
                        "https://example.test/paper",
                        "2026-12-01T16:00:00+00:00")]))) as papers, \
                mock.patch.object(cli.news_rss, "collect", return_value=(
                    CollectionResult(sources_total=1, entries=[entry(
                        "https://example.test/news",
                        "2026-12-01T17:00:00+00:00")]))) as news, \
                contextlib.redirect_stderr(errors), \
                self.assertLogs("ai_digest", "INFO") as logs:
            logging.getLogger("ai_digest").info("start")
            try:
                code = cli.main(argv + ["--summarizer-backend", "plain",
                                        "--no-images", "--data-dir",
                                        data_dir])
            except SystemExit as stop:
                code = stop.code
            reports = {}
            for name in sorted(os.listdir(data_dir)):
                path = os.path.join(data_dir, name, "report.json")
                with open(path, encoding="utf-8") as handle:
                    reports[name] = json.load(handle)
        return code, papers, news, reports, logs.output, errors.getvalue()

    def assert_window(self, argv, date, start, end, inclusive, now=NOW,
                      zone=JAPAN):
        """ Check one run's date, window and what each part was given. """
        code, papers, news, reports, logs, _ = self.run_main(
            argv, now, zone)

        self.assertEqual(0, code)
        self.assertEqual([date], list(reports))
        stats = reports[date]["stats"]
        self.assertEqual(date, reports[date]["date"])
        self.assertEqual(start.isoformat(), stats["collection_start"])
        self.assertEqual(end.isoformat(), stats["collection_end"])
        self.assertEqual(end - start,
                         timedelta(hours=stats["lookback_hours"]))
        for collect in (papers, news):
            collect.assert_called_once()
            self.assertEqual((end, inclusive), collect.call_args.args[-2:])
            # arxiv.collect() takes the hours third, news_rss.collect()
            # second.
            self.assertEqual(stats["lookback_hours"],
                             collect.call_args.args[2 if collect is papers
                                                    else 1])
        announced = [line for line in logs if "collecting for" in line]
        self.assertEqual(1, len(announced))
        self.assertIn("collecting for {0}: published between {1} and {2}, "
                      "{3}, {4} hours".format(
                          date, start.isoformat(), end.isoformat(),
                          "inclusive" if inclusive else "end excluded",
                          stats["lookback_hours"]), announced[0])
        return reports[date]

    def test_the_table_of_dates_and_windows(self):
        cases = (
            (["run", "--lookback-hours", "24"], "2026-12-03",
             utc(2026, 12, 2, 1, 47), utc(2026, 12, 3, 1, 47), True),
            (["run", "--date", "2026-12-03", "--lookback-hours", "24"],
             "2026-12-03", utc(2026, 12, 2, 1, 47), utc(2026, 12, 3, 1, 47),
             True),
            (["run", "--date", "2026-12-02", "--lookback-hours", "24"],
             "2026-12-02", utc(2026, 12, 1, 15), utc(2026, 12, 2, 15), False),
            (["run", "--date", "2026-12-02", "--lookback-hours", "48"],
             "2026-12-02", utc(2026, 11, 30, 15), utc(2026, 12, 2, 15), False),
            (["run", "--date", "2026-12-01", "--lookback-hours", "24"],
             "2026-12-01", utc(2026, 11, 30, 15), utc(2026, 12, 1, 15), False),
            (["run", "--date", "2026-12-01", "--lookback-hours", "48"],
             "2026-12-01", utc(2026, 11, 29, 15), utc(2026, 12, 1, 15), False),
        )
        for argv, date, start, end, inclusive in cases:
            with self.subTest(argv=argv):
                self.assert_window(argv, date, start, end, inclusive)

    def test_no_date_keeps_the_ordinary_24_hour_default(self):
        self.assert_window(["run"], "2026-12-03", utc(2026, 12, 2, 1, 47),
                           utc(2026, 12, 3, 1, 47), True)

    def test_today_given_explicitly_is_the_same_run_as_no_date(self):
        implicit = self.run_main(["run"])
        explicit = self.run_main(["run", "--date", "2026-12-03"])

        self.assertEqual(implicit[3]["2026-12-03"]["stats"],
                         explicit[3]["2026-12-03"]["stats"])
        self.assertEqual(implicit[1].call_args, explicit[1].call_args)
        self.assertEqual(implicit[2].call_args, explicit[2].call_args)

    def test_a_future_date_is_refused_as_a_command_line_error(self):
        with tempfile.TemporaryDirectory() as data_dir:
            stored = os.path.join(data_dir, "2026-12-03")
            os.makedirs(stored)
            with open(os.path.join(stored, "report.json"), "w",
                      encoding="utf-8") as handle:
                handle.write("{}")
            before = snapshot(data_dir)
            errors = io.StringIO()
            with host_zone(JAPAN), \
                    mock.patch.object(cli, "_now", return_value=NOW), \
                    mock.patch.object(config_module, "_dotenv_values",
                                      return_value={}) as dotenv, \
                    mock.patch.object(cli.arxiv, "collect") as papers, \
                    mock.patch.object(cli.news_rss, "collect") as news, \
                    mock.patch.object(cli.plain, "summarize") as edit, \
                    mock.patch.object(cli,
                                      "publication_workspace") as staging, \
                    contextlib.redirect_stderr(errors), \
                    self.assertRaises(SystemExit) as stop:
                cli.main(["run", "--date", "2026-12-04", "--data-dir",
                          data_dir, "--summarizer-backend", "plain"])

            self.assertEqual(2, stop.exception.code)
            self.assertIn("usage:", errors.getvalue())
            self.assertIn("2026-12-04 has not begun", errors.getvalue())
            self.assertNotIn("Traceback", errors.getvalue())
            for stub in (dotenv, papers, news, edit, staging):
                stub.assert_not_called()
            self.assertEqual(before, snapshot(data_dir))

    def test_malformed_dates_are_still_refused_before_anything_runs(self):
        for raw in ("2026-02-31", "２０２６-12-01", "2026-12-1", "20261201",
                    "2026-12-01 ", "2026/12/01"):
            with self.subTest(raw=raw):
                code, papers, news, reports, _, errors = self.run_main(
                    ["run", "--date", raw])
                self.assertEqual(2, code)
                self.assertIn("usage:", errors)
                papers.assert_not_called()
                news.assert_not_called()
                self.assertEqual({}, reports)

    def test_the_host_date_decides_past_and_today_across_utc_midnight(self):
        # 00:30 in Japan on 2026-12-03 is still 2026-12-02 in UTC.
        now = utc(2026, 12, 2, 15, 30)
        for argv in (["run"], ["run", "--date", "2026-12-03"]):
            with self.subTest(argv=argv):
                self.assert_window(argv, "2026-12-03",
                                   utc(2026, 12, 1, 15, 30), now, True,
                                   now=now)
        self.assert_window(["run", "--date", "2026-12-02"], "2026-12-02",
                           utc(2026, 12, 1, 15), utc(2026, 12, 2, 15), False,
                           now=now)

    def test_a_clock_that_moves_on_does_not_move_the_window(self):
        # The clock is read once for the date and the window. A later
        # reading, a day on, is what generated_at records.
        first = utc(2026, 12, 2, 15, 30)
        later = utc(2026, 12, 3, 16, 0)
        for argv, date, start in (
                (["run"], "2026-12-03", utc(2026, 12, 1, 15, 30)),
                (["run", "--date", "2026-12-02"], "2026-12-02",
                 utc(2026, 12, 1, 15))):
            with self.subTest(argv=argv):
                _, _, _, reports, _, _ = self.run_main(
                    argv, now=[first, later, later])
                stats = reports[date]["stats"]
                self.assertEqual(start.isoformat(), stats["collection_start"])
                self.assertEqual(later.isoformat(), stats["generated_at"])

    def test_generated_at_is_when_the_report_was_built(self):
        report = self.assert_window(
            ["run", "--date", "2026-12-01"], "2026-12-01",
            utc(2026, 11, 30, 15), utc(2026, 12, 1, 15), False)

        self.assertEqual(NOW.isoformat(), report["stats"]["generated_at"])

    def test_daylight_saving_dates_use_their_own_offset_and_real_hours(self):
        now = utc(2026, 12, 3, 15, 47)
        zones = [EASTERN]
        if os.path.exists("/usr/share/zoneinfo/America/New_York"):
            zones.append("America/New_York")
        for zone in zones:
            for date, start, end in (
                    ("2026-03-08", utc(2026, 3, 8, 4), utc(2026, 3, 9, 4)),
                    ("2026-11-01", utc(2026, 11, 1, 5), utc(2026, 11, 2, 5))):
                with self.subTest(zone=zone, date=date):
                    self.assert_window(
                        ["run", "--date", date, "--lookback-hours", "24"],
                        date, start, end, False, now=now, zone=zone)

    def test_a_skipped_or_repeated_midnight_is_settled_one_way(self):
        now = utc(2026, 12, 3, 15, 47)
        # 2026-03-08 00:00 does not exist: the end is the first instant
        # after the skip, 01:00 daylight time. 2026-11-01 00:00 occurs
        # twice: the end is the earlier of the two.
        for date, end in (("2026-03-07", utc(2026, 3, 8, 3)),
                          ("2026-10-31", utc(2026, 11, 1, 2))):
            with self.subTest(date=date):
                self.assert_window(
                    ["run", "--date", date, "--lookback-hours", "24"],
                    date, end - timedelta(hours=24), end, False, now=now,
                    zone=MIDNIGHT_SHIFTS)

    def test_a_date_the_host_calendar_skipped_is_refused(self):
        if not os.path.exists("/usr/share/zoneinfo/Pacific/Apia"):
            self.skipTest("the Pacific/Apia zoneinfo file is not installed")
        # Samoa went from 2011-12-29 straight to 2011-12-31.
        code, papers, _, reports, _, errors = self.run_main(
            ["run", "--date", "2011-12-30"], zone="Pacific/Apia")

        self.assertEqual(2, code)
        self.assertIn("does not exist", errors)
        papers.assert_not_called()
        self.assertEqual({}, reports)

    def test_an_option_window_beyond_the_datetime_range_is_a_usage_error(
            self):
        # The window of 0001-01-03 in Japan ends at 0001-01-03 15:00 UTC,
        # 63 whole hours after the earliest representable datetime.
        accepted = self.assert_window(
            ["run", "--date", "0001-01-03", "--lookback-hours", "63"],
            "0001-01-03", utc(1, 1, 1), utc(1, 1, 3, 15), False)
        self.assertEqual(63, accepted["stats"]["lookback_hours"])
        for raw in ("64", "0", "-1", "soon", str(10 ** 100)):
            with self.subTest(raw=raw):
                code, papers, _, reports, _, errors = self.run_main(
                    ["run", "--date", "0001-01-03", "--lookback-hours", raw])
                self.assertEqual(2, code)
                self.assertIn("--lookback-hours", errors)
                self.assertNotIn("Traceback", errors)
                papers.assert_not_called()
                self.assertEqual({}, reports)

    def test_a_setting_window_beyond_the_datetime_range_fails_the_run(self):
        code, papers, news, reports, logs, errors = self.run_main(
            ["run", "--date", "0001-01-03"],
            environment={"LOOKBACK_HOURS": "64"})

        self.assertEqual(1, code)
        log = "\n".join(logs)
        self.assertIn("LOOKBACK_HOURS is above 63", log)
        self.assertIn("representable UTC datetime", log)
        self.assertNotIn("Traceback", log + errors)
        papers.assert_not_called()
        news.assert_not_called()
        self.assertEqual({}, reports)

    def test_a_valid_option_does_not_read_the_setting_it_replaces(self):
        for raw in ("64", "soon"):
            with self.subTest(raw=raw):
                code, papers, _, reports, _, _ = self.run_main(
                    ["run", "--date", "0001-01-03", "--lookback-hours", "24"],
                    environment={"LOOKBACK_HOURS": raw})
                self.assertEqual(0, code)
                papers.assert_called_once()
                self.assertEqual(
                    24, reports["0001-01-03"]["stats"]["lookback_hours"])

    def test_the_first_representable_day_bounds_the_window_by_its_end(self):
        # The window of 0001-01-01 in Japan ends at 0001-01-01 15:00 UTC,
        # so no more than 15 hours fit before it, whichever source the
        # length comes from, and the default of 24 does not.
        self.assert_window(
            ["run", "--date", "0001-01-01", "--lookback-hours", "15"],
            "0001-01-01", utc(1, 1, 1), utc(1, 1, 1, 15), False)
        code, papers, _, reports, _, errors = self.run_main(
            ["run", "--date", "0001-01-01", "--lookback-hours", "16"])
        self.assertEqual(2, code)
        self.assertIn("maximum of 15", errors)
        papers.assert_not_called()
        self.assertEqual({}, reports)

        code, papers, _, reports, logs, errors = self.run_main(
            ["run", "--date", "0001-01-01"])
        self.assertEqual(1, code)
        self.assertIn("LOOKBACK_HOURS is above 15", "\n".join(logs))
        self.assertNotIn("Traceback", "\n".join(logs) + errors)
        papers.assert_not_called()
        self.assertEqual({}, reports)


class CredentialLogRedactionTest(unittest.TestCase):
    SECRET = "fixture-secret-ABC123"
    PUBLIC = "fixture-public-marker"

    @contextlib.contextmanager
    def capture_logs(self):
        root = logging.getLogger()
        urllib3 = logging.getLogger("urllib3")
        handlers, level = root.handlers[:], root.level
        urllib3_level = urllib3.level
        stderr, stdout = io.StringIO(), io.StringIO()
        root.handlers.clear()
        try:
            with contextlib.redirect_stderr(stderr), \
                    contextlib.redirect_stdout(stdout):
                yield root, stderr, stdout
        finally:
            for handler in root.handlers:
                if handler not in handlers:
                    handler.close()
            root.handlers[:] = handlers
            root.setLevel(level)
            urllib3.setLevel(urllib3_level)

    @contextlib.contextmanager
    def sdk_logger(self, name):
        logger = logging.getLogger(name + "._base_client")
        handlers, level = logger.handlers[:], logger.level
        propagate, disabled = logger.propagate, logger.disabled
        try:
            logger.handlers.clear()
            logger.setLevel(logging.NOTSET)
            logger.propagate = True
            logger.disabled = False
            yield logger
        finally:
            logger.handlers[:] = handlers
            logger.setLevel(level)
            logger.propagate = propagate
            logger.disabled = disabled

    def run_endpoint(self, backend, token, verbose, fail=False, *,
                     publish_secret=False):
        secret = self.SECRET
        auth = {"summarizer_auth_token" if token else
                "summarizer_api_key": secret}
        article = entry("https://example.test/news",
                        "2026-12-02T20:00:00+00:00")
        collection = CollectionResult(sources_total=1, entries=[article])
        payload = {"topics": [
            {"title": secret, "category": "news" if publish_secret else 5,
             "bullets": ["x", "y"], "source_indexes": [0]},
            {"title": "public topic", "category": "news",
             "bullets": ["public bullet one", "public bullet two"],
             "source_indexes": [0]},
        ]}
        payload_before = json.dumps(payload)
        request_at_create = []
        anthropic = backend == "anthropic"
        if anthropic:
            module = cli.summarizer
            response = SimpleNamespace(
                content=[SimpleNamespace(type="tool_use", name="build_report",
                                         input=payload)],
                stop_reason="tool_use",
                usage=SimpleNamespace(input_tokens=10, output_tokens=20),
            )
        else:
            module = cli.openai_compat
            function = SimpleNamespace(name="build_report",
                                       arguments=json.dumps(payload))
            message = SimpleNamespace(
                tool_calls=[SimpleNamespace(function=function)])
            response = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="tool_calls",
                                         message=message)],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20),
            )
        response.id = "fixture-response-" + secret
        response.model = "fixture-model"
        response.diagnostic = "fixture-public-diagnostic"
        response.credential = secret
        response.Authorization = "Bearer " + secret

        def dump_response(indent):
            fields = {key: value for key, value in vars(response).items()
                      if key != "model_dump_json"}
            return json.dumps(fields, default=vars, indent=indent)

        response.model_dump_json = dump_response
        response_before = dump_response(indent=2)

        with self.sdk_logger(backend) as sdk, \
                tempfile.TemporaryDirectory() as data_dir:
            def create_response(**request):
                request_at_create.append(json.dumps(request, sort_keys=True))
                if fail:
                    try:
                        raise RuntimeError(
                            "endpoint refused Authorization: Bearer " + secret
                            + ". fixture-error-401")
                    except RuntimeError:
                        sdk.exception("SDK failure: %s", secret)
                        raise
                sdk.info("SDK diagnostic: Authorization: Bearer %s", secret)
                sdk.debug("SDK debug: %r", secret)
                return response

            create = mock.Mock(side_effect=create_response)
            client = (SimpleNamespace(messages=SimpleNamespace(create=create))
                      if anthropic else SimpleNamespace(chat=SimpleNamespace(
                          completions=SimpleNamespace(create=create))))
            config = Config(summarizer_backend=backend + "-compatible",
                            summarizer_base_url="https://example.test/v1",
                            summarizer_model="fixture-model",
                            data_dir=data_dir, **auth)
            if publish_secret:
                existing = os.path.join(data_dir, "2026-12-03")
                os.makedirs(existing)
                with open(os.path.join(existing, "sentinel.txt"),
                          "wb") as handle:
                    handle.write(b"previous report")
                publication = mock.patch.object(
                    cli, "build_and_publish_report",
                    wraps=cli.build_and_publish_report)
                image_stub = mock.patch.object(cli, "attach_images")
            else:
                publication = mock.patch.object(
                    cli, "build_and_publish_report", return_value=True)
                image_stub = contextlib.nullcontext()
            with mock.patch.object(cli, "load_run_config",
                                   return_value=config), \
                    mock.patch.object(cli, "_now",
                                      return_value=utc(2026, 12, 3, 3)), \
                    mock.patch.object(cli, "collect_entries",
                                      return_value=collection), \
                    mock.patch.object(cli.openai_compat, "package_available",
                                      return_value=True), \
                    mock.patch.object(module, "_build_client",
                                      return_value=client) as build, \
                    image_stub as images, \
                    publication as publish:
                result = cli.main(["run", "--verbose"] if verbose else ["run"])
            if publish_secret:
                images.assert_not_called()
                self.assertEqual(["2026-12-03"], os.listdir(data_dir))
                self.assertEqual(["sentinel.txt"], os.listdir(existing))
                with open(os.path.join(existing, "sentinel.txt"),
                          "rb") as handle:
                    self.assertEqual(b"previous report", handle.read())

        create.assert_called_once()
        build.assert_called_once()
        if anthropic:
            self.assertTrue(
                build.call_args.args[:2] ==
                (config.summarizer_api_key, config.summarizer_auth_token),
                "Anthropic did not receive the original credential settings")
        else:
            self.assertTrue(build.call_args.args[0] == secret,
                            "OpenAI did not receive the original credential")
        self.assertTrue(request_at_create == [
            json.dumps(create.call_args.kwargs, sort_keys=True)],
            "the request changed after entering the SDK")
        self.assertTrue(payload_before == json.dumps(payload),
                        "the tool payload changed during logging")
        self.assertTrue(response_before == dump_response(indent=2),
                        "the response changed during logging")
        if fail:
            publish.assert_not_called()
        elif publish_secret:
            publish.assert_called_once()
            self.assertTrue(
                any(secret in topic.title
                    for topic in publish.call_args.args[2]),
                "no published topic title carried the fixture credential")
        else:
            publish.assert_called_once()
            topics = publish.call_args.args[2]
            self.assertEqual(1, len(topics))
            topic = topics[0]
            self.assertEqual("public topic", topic.title)
            self.assertEqual(["public bullet one", "public bullet two"],
                             topic.bullets)
            self.assertEqual([{"title": article.title, "url": article.url}],
                             topic.sources)
        return result

    def assert_secret_absent(self, text):
        self.assertTrue(self.SECRET not in text,
                        "the configured credential appears on stderr")
        self.assertTrue("Bearer " + self.SECRET not in text,
                        "the Bearer credential appears on stderr")

    def test_run_redacts_echoed_responses(self):
        for backend in ("anthropic", "openai"):
            for token in (False, True):
                for verbose in (False, True):
                    with self.subTest(backend=backend, token=token,
                                      verbose=verbose), \
                            self.capture_logs() as (_, stderr, stdout):
                        self.assertEqual(0, self.run_endpoint(
                            backend, token, verbose))
                        self.assertEqual("", stdout.getvalue())
                        text = stderr.getvalue()
                        self.assert_secret_absent(text)
                        for marker in ("api response:", "dropping malformed topic",
                                       "SDK diagnostic:", "summarized", "<redacted>"):
                            self.assertIn(marker, text)
                        for marker in ("raw API response:",
                                       "fixture-public-diagnostic", "SDK debug:"):
                            self.assertEqual(verbose, marker in text, marker)
                        self.assertRegex(
                            text, r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} "
                            r"\[INFO\] " + backend
                            + r"\._base_client: SDK diagnostic:")
                        self.assertRegex(text, r" \[WARN\] [\w.]+: dropping "
                                         r"malformed topic.*non-string category")

    def test_run_redacts_sdk_exceptions(self):
        for backend in ("anthropic", "openai"):
            for token in (False, True):
                for verbose in (False, True):
                    with self.subTest(backend=backend, token=token,
                                      verbose=verbose), \
                            self.capture_logs() as (_, stderr, stdout):
                        self.assertEqual(1, self.run_endpoint(
                            backend, token, verbose, fail=True))
                        self.assertEqual("", stdout.getvalue())
                        text = stderr.getvalue()
                        self.assert_secret_absent(text)
                        self.assertIn("[ERROR] ai_digest.cli: summarization failed:",
                                      text)
                        self.assertIn("SDK failure:", text)
                        self.assertIn("Traceback (most recent call last):", text)
                        self.assertIn("RuntimeError: endpoint refused", text)
                        self.assertIn("fixture-error-401", text)
                        self.assertIn("<redacted>", text)

    def test_run_refuses_to_publish_a_report_with_a_credential(self):
        for backend, token in (("anthropic", False), ("openai", True)):
            with self.subTest(backend=backend, token=token), \
                    self.capture_logs() as (_, stderr, stdout):
                self.assertEqual(1, self.run_endpoint(
                    backend, token, False, publish_secret=True))
                self.assertEqual("", stdout.getvalue())
                text = stderr.getvalue()
                self.assert_secret_absent(text)
                self.assertIn(
                    "refusing to publish a report containing a credential",
                    text)

    def test_log_filter_redacts_serialized_credentials(self):
        for credential in ('fixture-"quote\\slash.+[x]', "fixture-雪-ABC",
                           "  fixture-trim-ABC  "):
            with self.subTest(padded=credential != credential.strip(),
                              ascii_only=credential.isascii()), \
                    self.capture_logs() as (root, stderr, _):
                cli.configure_logging(False)
                root.handlers[0].addFilter(cli._CredentialLogFilter(credential))
                for value in dict.fromkeys((credential, credential.strip())):
                    for original in (value, "Bearer " + value):
                        forms = [original, repr(original), repr(original.encode())]
                        for ascii_only in (True, False):
                            encoded = json.dumps(original, ensure_ascii=ascii_only)
                            forms.extend((encoded[1:-1], json.dumps(
                                encoded[1:-1], ensure_ascii=ascii_only)[1:-1]))
                        for index, form in enumerate(forms):
                            before = repr(form)
                            for spec in ("%s", "%r"):
                                with self.subTest(form=index, interpolation=spec):
                                    stderr.seek(0)
                                    stderr.truncate()
                                    root.info("%s " + spec + " %s", self.PUBLIC,
                                              form, self.PUBLIC)
                                    text = stderr.getvalue()
                                    self.assertTrue(
                                        original not in text and form not in text
                                        and repr(form) not in text,
                                        "a credential representation was logged")
                                    self.assertEqual(2, text.count(self.PUBLIC))
                                    self.assertIn("<redacted>", text)
                                    self.assertEqual(before, repr(form))

    def test_log_filter_preserves_nonsecret_messages_and_fails_closed(self):
        def message_text(stream):
            return [line.split("root: ", 1)[1] for line in
                    stream.getvalue().splitlines() if "root: " in line]

        with self.capture_logs() as (root, stderr, _):
            cli.configure_logging(False)
            handler = root.handlers[0]
            root.info("public  %s", "message")
            without_filter = message_text(stderr)
            empty = cli._CredentialLogFilter(None, "", "  ")
            handler.addFilter(empty)
            root.info("public  %s", "message")
            self.assertEqual(without_filter * 2, message_text(stderr))
            self.assertEqual(logging.INFO, root.level)
            handler.removeFilter(empty)
            handler.addFilter(cli._CredentialLogFilter(self.SECRET))
            root.info("public  %s", "message")
            self.assertEqual(without_filter * 3, message_text(stderr))
            try:
                raise RuntimeError("public error " + self.SECRET)
            except RuntimeError:
                root.exception("caught endpoint error")
            root.handle(root.makeRecord(
                root.name, logging.INFO, __file__, 0, "public stack record",
                (), None, sinfo="Stack (most recent call last):\n"
                "public stack " + self.SECRET))
            root.info("broken %d", self.SECRET)
            text = stderr.getvalue()
            self.assert_secret_absent(text)
            self.assertIn("RuntimeError: public error <redacted>", text)
            self.assertIn("public stack <redacted>", text)
            self.assertEqual("log record could not be formatted",
                             message_text(stderr)[-1])
            for marker in ("Logging error", "Arguments:", "broken %d"):
                self.assertNotIn(marker, text)

    def test_run_log_filter_is_removed_on_exit(self):
        with self.capture_logs() as (root, stderr, _):
            cli.configure_logging(False)
            handler = root.handlers[0]
            prior = logging.Filter()
            handler.addFilter(prior)
            formatter, level, handler_level = (handler.formatter, root.level,
                                                handler.level)

            def assert_unchanged():
                self.assertEqual([handler], root.handlers)
                self.assertEqual([prior], handler.filters)
                self.assertIs(formatter, handler.formatter)
                self.assertEqual(level, root.level)
                self.assertEqual(handler_level, handler.level)

            first = "fixture-first-marker"
            with cli._redact_run_logs(first):
                self.assertEqual(2, len(handler.filters))
                root.info("first call: %s", first)
            assert_unchanged()
            with self.assertRaisesRegex(RuntimeError, "fixture raised"), \
                    cli._redact_run_logs("fixture-second-marker"):
                root.info("second call: %s %s", first, "fixture-second-marker")
                raise RuntimeError("fixture raised")
            assert_unchanged()
            text = stderr.getvalue()
            self.assertIn("first call: <redacted>", text)
            self.assertIn("second call: fixture-first-marker <redacted>", text)
            for fail in (False, True):
                self.assertEqual(int(fail), self.run_endpoint(
                    "anthropic", token=False, verbose=False, fail=fail))
                assert_unchanged()
            self.assert_secret_absent(stderr.getvalue())
            for command in ("list", "prune"):
                with mock.patch.object(cli, "load_list_config",
                                       return_value=Config()) as loader, \
                        mock.patch.object(cli, "load_run_config") as run_loader, \
                        mock.patch.object(cli, "command_" + command,
                                          return_value=0) as handler_mock, \
                        mock.patch.object(cli, "_redact_run_logs",
                                          wraps=cli._redact_run_logs) as redact:
                    self.assertEqual(0, cli.main([command]))
                loader.assert_called_once()
                handler_mock.assert_called_once()
                run_loader.assert_not_called()
                redact.assert_not_called()
                assert_unchanged()


    def test_run_log_filter_protects_nonroot_handlers(self):
        @contextlib.contextmanager
        def isolated_logger(name, propagate):
            logger = logging.getLogger(name)
            handlers, filters = logger.handlers[:], logger.filters[:]
            level, disabled = logger.level, logger.disabled
            previous_propagate = logger.propagate
            try:
                logger.handlers.clear()
                logger.filters.clear()
                logger.setLevel(logging.DEBUG)
                logger.propagate = propagate
                logger.disabled = False
                yield logger
            finally:
                logger.handlers[:] = handlers
                logger.filters[:] = filters
                logger.setLevel(level)
                logger.propagate = previous_propagate
                logger.disabled = disabled

        def stream_handler(scope):
            stream = io.StringIO()
            handler = logging.StreamHandler(stream)
            scope.callback(handler.close)
            handler.setLevel(logging.DEBUG)
            handler.setFormatter(logging.Formatter(
                "[%(levelname)s] %(name)s: %(message)s"))
            handler.addFilter(logging.Filter())
            return handler, stream

        def assert_redacted(stream):
            text = stream.getvalue()
            self.assertTrue(self.SECRET not in text,
                            "the configured credential reached a log handler")
            self.assertIn(self.PUBLIC, text)
            self.assertIn("<redacted>", text)
            return text

        for on_parent in (False, True):
            for late in (False, True):
                for propagate in (False, True):
                    with self.subTest(on_parent=on_parent, late=late,
                                      propagate=propagate), \
                            self.capture_logs() as (root, stderr, _), \
                            contextlib.ExitStack() as scope:
                        cli.configure_logging(True)
                        parent = scope.enter_context(isolated_logger(
                            "fixture_sdk", propagate if on_parent else True))
                        sdk = scope.enter_context(isolated_logger(
                            "fixture_sdk.client", True if on_parent else propagate))
                        owner = parent if on_parent else sdk
                        handler, stream = stream_handler(scope)
                        if not late:
                            owner.addHandler(handler)
                        with cli._redact_run_logs(self.SECRET):
                            root.info("%s root path %s", self.PUBLIC, self.SECRET)
                            if late:
                                owner.addHandler(handler)
                            sdk.info("%s endpoint response %s",
                                     self.PUBLIC, self.SECRET)
                            sdk.debug("%s response body %s",
                                      self.PUBLIC, self.SECRET)
                            try:
                                raise RuntimeError("endpoint refused " + self.SECRET)
                            except RuntimeError:
                                sdk.exception("%s request failed %s",
                                              self.PUBLIC, self.SECRET)
                        root_text = assert_redacted(stderr)
                        self.assertIn("root path <redacted>", root_text)
                        if not propagate:
                            self.assertNotIn("fixture_sdk.client:", root_text)
                        reached = [assert_redacted(stream)]
                        if propagate:
                            reached.append(root_text)
                        for text in reached:
                            self.assertIn("[INFO] fixture_sdk.client: " + self.PUBLIC
                                          + " endpoint response <redacted>", text)
                            self.assertIn("[DEBUG] fixture_sdk.client: " + self.PUBLIC
                                          + " response body <redacted>", text)
                            self.assertIn("[ERROR] fixture_sdk.client: " + self.PUBLIC
                                          + " request failed <redacted>", text)
                            self.assertIn("Traceback (most recent call last):", text)
                            self.assertIn("RuntimeError: endpoint refused <redacted>",
                                          text)

        with self.subTest(path="lastResort"), \
                self.capture_logs() as (_, stderr, _), \
                isolated_logger("fixture_sdk.client", False) as sdk, \
                contextlib.ExitStack() as scope:
            cli.configure_logging(True)
            handler, stream = stream_handler(scope)
            scope.enter_context(mock.patch.object(logging, "lastResort", handler))
            with cli._redact_run_logs(self.SECRET):
                sdk.warning("%s fallback warning %s", self.PUBLIC, self.SECRET)
            self.assertEqual("", stderr.getvalue())
            self.assertIn("[WARN] fixture_sdk.client: " + self.PUBLIC
                          + " fallback warning <redacted>", assert_redacted(stream))

        with self.subTest(path="sdk filter"), \
                self.capture_logs(), \
                isolated_logger("fixture_sdk.client", False) as sdk, \
                contextlib.ExitStack() as scope:
            cli.configure_logging(True)
            handler, stream = stream_handler(scope)
            sdk.addHandler(handler)
            seen = []
            original_args = {"headers": {"Authorization": "fixture-other-header",
                                         "echo": self.SECRET}}

            def mask_sdk_header(record):
                if not isinstance(record.args, dict):
                    return True
                seen.append(record.args is original_args)
                record.args = dict(record.args)
                headers = dict(record.args["headers"])
                headers["Authorization"] = "fixture-sdk-mask"
                record.args["headers"] = headers
                return True

            sdk.addFilter(mask_sdk_header)
            with cli._redact_run_logs(self.SECRET):
                sdk.debug(self.PUBLIC + " headers=%(headers)s", original_args)
            text = assert_redacted(stream)
            self.assertEqual([True], seen)
            self.assertIn("fixture-sdk-mask", text)
            self.assertNotIn("fixture-other-header", text)
            self.assertEqual("fixture-other-header",
                             original_args["headers"]["Authorization"])

        for raises in (False, True):
            with self.subTest(raises=raises), \
                    self.capture_logs() as (root, _, _), \
                    isolated_logger("fixture_sdk.client", True) as sdk, \
                    contextlib.ExitStack() as scope:
                cli.configure_logging(True)
                handler, stream = stream_handler(scope)
                fallback, _ = stream_handler(scope)
                scope.enter_context(mock.patch.object(logging, "lastResort",
                                                       fallback))
                original_factory = logging.getLogRecordFactory()
                scope.callback(logging.setLogRecordFactory, original_factory)
                previous = mock.Mock(wraps=original_factory)
                logging.setLogRecordFactory(previous)
                handlers = (root.handlers[0], handler, fallback)
                settings = [(h.filters[:], h.formatter, h.level, h.stream)
                            for h in handlers]
                outcome = (self.assertRaisesRegex(RuntimeError, "fixture stopped")
                           if raises else contextlib.nullcontext())
                with outcome, cli._redact_run_logs(self.SECRET):
                    self.assertIsNot(previous, logging.getLogRecordFactory())
                    sdk.addHandler(handler)
                    for number in (1, 2):
                        sdk.info("%s record %d %s", self.PUBLIC, number, self.SECRET)
                    self.assertEqual(2, previous.call_count)
                    for protected, (filters, _, _, _) in zip(handlers, settings):
                        self.assertEqual(filters, protected.filters[:-1])
                        self.assertEqual(1, len(protected.filters) - len(filters))
                        self.assertIs(protected.filters[-1], handler.filters[-1])
                    assert_redacted(stream)
                    sdk.removeHandler(handler)
                    if raises:
                        raise RuntimeError("fixture stopped")
                self.assertIs(previous, logging.getLogRecordFactory())
                for restored, (filters, formatter, level, output) in zip(
                        handlers, settings):
                    self.assertEqual(filters, restored.filters)
                    self.assertIs(formatter, restored.formatter)
                    self.assertEqual(level, restored.level)
                    self.assertIs(output, restored.stream)
                self.assertEqual([], sdk.handlers)
                sdk.addHandler(handler)
                sdk.info("after scope: %s", self.SECRET)
                self.assertTrue("after scope: " + self.SECRET in stream.getvalue())


def snapshot(directory):
    """ Return every file under directory with its bytes. """
    files = {}
    for root, _dirs, names in os.walk(directory):
        for name in names:
            path = os.path.join(root, name)
            with open(path, "rb") as handle:
                files[os.path.relpath(path, directory)] = handle.read()
    return files


if __name__ == "__main__":
    unittest.main()
