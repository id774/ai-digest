#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_cli_options.py: Tests for the option handling of cli.py
#
#  Description:
#  This test suite covers what a command line option is allowed to do to
#  the configuration: replace exactly one setting and leave the rest
#  alone, split a list the way the environment variable of the same name
#  is split, and make a data directory absolute. It also checks that
#  every name in OVERRIDABLE_FIELDS is a real field of Config, so that a
#  renamed setting cannot leave a silently dead option behind.
#
#  A rule of its own is that no credential gets an option, because a
#  command line is readable by every user of the host. The remaining
#  cases pin the values the parser refuses outright, since a number the
#  pipeline cannot use should cost a command line rather than a run.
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
#      python -m unittest tests.test_cli_options
#
#  Test Cases:
#    - Return the configuration unchanged when no option is given.
#    - Replace the window with --lookback-hours and leave the rest alone.
#    - Split a list option the way the environment ones are split.
#    - Make the data directory absolute.
#    - Keep every overridable field a real field of the configuration.
#    - Give no option to a credential.
#    - Reject a window that is not a number, and one of zero.
#    - Accept zero retries, and reject a negative retry budget.
#    - Accept zero on --summarizer-max-retries only, rejecting it on every
#      other numeric option.
#    - Reject a non-integer or a negative value on every numeric option.
#    - Accept --max-topics at its lower and upper bound, 1 and 6, on run and
#      demo, and reject 7 on both with exit code 2.
#    - Accept --lookback-hours up to the whole hours between the current
#      UTC time and the earliest representable UTC datetime, and reject one
#      above it, or a huge value, with usage and exit code 2 before any
#      setting is loaded.
#    - End a run whose LOOKBACK_HOURS from the environment or .env is beyond
#      that range with exit code 1 and an error, before anything is
#      collected, and let a valid --lookback-hours win over it.
#    - Keep render accepting a large stored-report window, and demo and list
#      ignoring LOOKBACK_HOURS.
#    - Accept a known summarizer backend, and reject an unknown one.
#    - Accept a real calendar date on 'run', 'demo' and 'render', and
#      reject an impossible or a non-canonical one on all three.
#    - Accept a usable --font-path, and reject one that is blank, missing,
#      a directory, or a file Pillow cannot load, on all three subcommands.
#    - Accept --news-feed-urls made only of absolute HTTPS URLs, or blank,
#      and reject an http, a relative, a hostless or a mixed list.
#    - Clear --data-dir, --summarizer-base-url, --summarizer-model and
#      --user-agent to their unset/default state when given blank, and
#      keep a nonblank override winning as before.
#    - Trim --data-dir, --summarizer-base-url, --summarizer-model and
#      --user-agent like their environment equivalents.
#    - Accept a token option normalized the same way _env_token() would
#      normalize it, whatever whitespace or case it arrives with.
#    - Print only the package version number for -v and --version.
#    - Log a --summarizer-base-url override by name with a redacted value,
#      keeping the real value in the returned configuration.
#    - Refuse a date after today for 'run' only, accepting it for 'demo'
#      and 'render', and give no window to 'demo' and 'list'.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt (the command line module imports the whole pipeline)
#
#  Version History:
#  v1.8 2026-12-02
#       Cover the future run --date refusal staying out of demo and render.
#  v1.7 2026-11-15
#       Cover look back window bounds, error status and override precedence.
#  v1.6 2026-11-11
#       Cover endpoint URL redaction in command line override logs.
#  v1.5 2026-11-07
#       Cover overrides winning over invalid lower priority settings, and
#       the rejection of non-ASCII digits in an explicit date.
#  v1.4 2026-09-23
#       Cover scalar normalization and require version options to print only
#       the package release version.
#  v1.3 2026-09-12
#       Cover the six-topic upper bound of --max-topics.
#  v1.2 2026-09-08
#       Reject non-HTTPS news-feed overrides at the parser boundary.
#  v1.1 2026-09-06
#       Reject impossible report dates and unusable font paths early.
#  v1.0 2026-08-05
#       Initial release.
#
########################################################################

import contextlib
import io
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from unittest import mock

import cli
import config as config_module
from config import DEFAULT_USER_AGENT, Config


def refused(argv):
    """ Return the exit code argparse used to reject a command line. """
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            cli.parse_args(argv)
        except SystemExit as exit_request:
            return exit_request.code
    raise AssertionError("{0} was accepted".format(argv))


class VersionOptionTest(unittest.TestCase):
    """ Version options must print only the package release version. """

    def test_version_options_print_only_the_version_number(self):
        for option in ("-v", "--version"):
            with self.subTest(option=option):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    with self.assertRaises(SystemExit) as exit_request:
                        cli.parse_args([option])

                self.assertEqual(0, exit_request.exception.code)
                self.assertEqual(
                    "{0}\n".format(cli.__version__),
                    output.getvalue(),
                )


class OverrideTest(unittest.TestCase):
    """ An option must replace one setting and leave the rest alone. """

    def override(self, argv):
        args = cli.parse_args(argv)
        return cli.apply_overrides(Config(), args)

    def test_nothing_given_returns_the_configuration_unchanged(self):
        configured = replace(Config(), lookback_hours=48, max_topics=3)

        applied = cli.apply_overrides(configured, cli.parse_args(["run"]))

        self.assertIs(configured, applied)

    def test_lookback_hours_replaces_the_window(self):
        applied = self.override(["run", "--lookback-hours", "72"])

        self.assertEqual(72, applied.lookback_hours)
        self.assertEqual(Config().max_topics, applied.max_topics)

    def test_lists_are_split_like_the_environment_ones(self):
        applied = self.override(["run", "--arxiv-categories",
                                 "cs.AI, cs.CV ,"])

        self.assertEqual(["cs.AI", "cs.CV"], applied.arxiv_categories)

    def test_data_dir_is_made_absolute(self):
        applied = self.override(["list", "--data-dir", "reports"])

        self.assertEqual(os.path.abspath("reports"), applied.data_dir)

    def test_every_overridable_field_exists_on_the_configuration(self):
        fields = set(vars(Config()))

        self.assertEqual(set(), set(cli.OVERRIDABLE_FIELDS) - fields)

    def test_summarizer_base_url_override_value_is_redacted_from_log(self):
        for url in ("https://user:secret@example.test/v1",
                    "https://example.test/v1"):
            with self.subTest(url=url):
                with self.assertLogs("ai_digest.cli", level="INFO") as logs:
                    applied = self.override(
                        ["run", "--summarizer-base-url", url])

                text = "\n".join(logs.output)
                self.assertIn("summarizer_base_url=<redacted>", text)
                self.assertNotIn("secret", text)
                self.assertNotIn("user", text)
                self.assertNotIn(url, text)
                self.assertEqual(url, applied.summarizer_base_url)
        with self.assertLogs("ai_digest.cli", level="INFO") as logs:
            self.override(["run", "--lookback-hours", "72",
                           "--summarizer-base-url",
                           "https://example.test/v1"])
        self.assertIn(
            "lookback_hours=72, summarizer_base_url=<redacted>",
            "\n".join(logs.output))

    def test_credentials_have_no_option(self):
        for option in ("--summarizer-api-key", "--summarizer-auth-token"):
            self.assertEqual(2, refused(["run", option, "secret"]))

    def test_blank_data_dir_clears_to_the_default_directory(self):
        configured = replace(Config(), data_dir="/configured/reports")

        applied = cli.apply_overrides(
            configured, cli.parse_args(["list", "--data-dir", "   "]))

        self.assertEqual(
            os.path.abspath(os.path.join(cli.BASE_DIR, "data", "reports")),
            applied.data_dir)

    def test_blank_summarizer_base_url_clears_to_unset(self):
        configured = replace(Config(),
                             summarizer_base_url="https://old.example")

        applied = cli.apply_overrides(
            configured,
            cli.parse_args(["run", "--summarizer-base-url", ""]))

        self.assertIsNone(applied.summarizer_base_url)

    def test_blank_summarizer_model_clears_to_unset(self):
        configured = replace(Config(), summarizer_model="old-model")

        applied = cli.apply_overrides(
            configured, cli.parse_args(["run", "--summarizer-model", "  "]))

        self.assertEqual("", applied.summarizer_model)

    def test_blank_user_agent_clears_to_the_built_in_default(self):
        configured = replace(Config(), user_agent="custom-ua")

        applied = cli.apply_overrides(
            configured, cli.parse_args(["run", "--user-agent", ""]))

        self.assertEqual(DEFAULT_USER_AGENT, applied.user_agent)

    def test_a_nonblank_override_still_wins_over_a_configured_value(self):
        configured = replace(Config(), user_agent="custom-ua")

        applied = cli.apply_overrides(
            configured, cli.parse_args(["run", "--user-agent", "cli-ua"]))

        self.assertEqual("cli-ua", applied.user_agent)

    def test_data_dir_is_trimmed_like_the_environment_value(self):
        applied = self.override(["list", "--data-dir", "  reports  "])

        self.assertEqual(os.path.abspath("reports"), applied.data_dir)

    def test_summarizer_model_is_trimmed_like_the_environment_value(self):
        applied = self.override(
            ["run", "--summarizer-model", "  claude-x  "])

        self.assertEqual("claude-x", applied.summarizer_model)

    def test_user_agent_is_trimmed_like_the_environment_value(self):
        applied = self.override(["run", "--user-agent", "  my-agent  "])

        self.assertEqual("my-agent", applied.user_agent)

    def test_summarizer_base_url_is_trimmed_like_the_environment_value(self):
        applied = self.override(
            ["run", "--summarizer-base-url", "  https://api.example/v1  "])

        self.assertEqual("https://api.example/v1", applied.summarizer_base_url)


class NumericOptionTest(unittest.TestCase):
    """ A number the pipeline cannot use must be refused by the parser. """

    def assertRejected(self, argv):
        self.assertEqual(2, refused(argv))

    def test_rejects_a_non_numeric_window(self):
        self.assertRejected(["run", "--lookback-hours", "soon"])

    def test_rejects_a_window_of_zero(self):
        self.assertRejected(["run", "--lookback-hours", "0"])

    def test_accepts_zero_retries(self):
        args = cli.parse_args(["run", "--summarizer-max-retries", "0"])

        self.assertEqual(0, args.summarizer_max_retries)

    def test_rejects_a_negative_retry_budget(self):
        self.assertRejected(["run", "--summarizer-max-retries", "-1"])


# (option, minimum, maximum) for every numeric option 'run' accepts.
# Retries alone allows zero. --Max-topics alone has a fixed upper bound,
# the six topics the summary image grid can draw. The bound of
# --lookback-hours depends on the current time, so it is not listed here:
# LookbackWindowOptionTest covers it at fixed times. The environment variable
# of the same name shares each bound, which is what NumericSettingTest
# in test_config.py pins on the other side of the same setting.
NUMERIC_OPTIONS = (
    ("--summarizer-max-retries", 0, None),
    ("--max-topics", 1, 6),
    ("--lookback-hours", 1, None),
    ("--arxiv-max-results", 1, None),
    ("--http-timeout", 1, None),
    ("--max-output-tokens", 1, None),
    ("--summarizer-timeout", 1, None),
)


class NumericOptionParityTest(unittest.TestCase):
    """ Keep numeric option bounds aligned with environment settings. """

    def dest(self, option):
        return option.lstrip("-").replace("-", "_")

    def test_only_retries_accepts_zero(self):
        for option, minimum, _maximum in NUMERIC_OPTIONS:
            with self.subTest(option=option):
                if minimum == 0:
                    args = cli.parse_args(["run", option, "0"])
                    self.assertEqual(0, getattr(args, self.dest(option)))
                else:
                    self.assertEqual(2, refused(["run", option, "0"]))

    def test_every_option_rejects_a_non_integer_value(self):
        for option, _minimum, _maximum in NUMERIC_OPTIONS:
            with self.subTest(option=option):
                self.assertEqual(2, refused(["run", option, "not-a-number"]))

    def test_every_option_rejects_a_negative_value(self):
        for option, _minimum, _maximum in NUMERIC_OPTIONS:
            with self.subTest(option=option):
                self.assertEqual(2, refused(["run", option, "-1"]))

    def test_only_max_topics_has_a_fixed_maximum(self):
        for option, _minimum, maximum in NUMERIC_OPTIONS:
            with self.subTest(option=option):
                if maximum is None:
                    args = cli.parse_args(["run", option, "1000000"])
                    self.assertEqual(1000000, getattr(args, self.dest(option)))
                else:
                    args = cli.parse_args(["run", option, str(maximum)])
                    self.assertEqual(maximum, getattr(args, self.dest(option)))
                    self.assertEqual(
                        2, refused(["run", option, str(maximum + 1)]))


class MaxTopicsOptionTest(unittest.TestCase):
    """
    --max-topics is bounded to 1 through 6, the topics the fixed 3x2
    summary image grid can draw, on 'run' and 'demo' alike, so a report's
    HTML, report.json and summary.png always describe the same topic set.
    """

    def test_run_accepts_the_lower_bound(self):
        args = cli.parse_args(["run", "--max-topics", "1"])

        self.assertEqual(1, args.max_topics)

    def test_run_accepts_the_upper_bound(self):
        args = cli.parse_args(["run", "--max-topics", "6"])

        self.assertEqual(6, args.max_topics)

    def test_run_rejects_seven(self):
        self.assertEqual(2, refused(["run", "--max-topics", "7"]))

    def test_run_rejects_zero(self):
        self.assertEqual(2, refused(["run", "--max-topics", "0"]))

    def test_demo_accepts_the_lower_bound(self):
        args = cli.parse_args(["demo", "--max-topics", "1"])

        self.assertEqual(1, args.max_topics)

    def test_demo_accepts_the_upper_bound(self):
        args = cli.parse_args(["demo", "--max-topics", "6"])

        self.assertEqual(6, args.max_topics)

    def test_demo_rejects_seven(self):
        self.assertEqual(2, refused(["demo", "--max-topics", "7"]))


# Fixed current times for the look back window bound, each with the
# number of whole hours between it and datetime.min in UTC, written out
# here rather than derived from the code under test.
MIDNIGHT_UTC = datetime(2026, 11, 15, tzinfo=timezone.utc)
MIDNIGHT_MAX_HOURS = 17758416
ONE_AM_UTC = datetime(2026, 11, 15, 1, tzinfo=timezone.utc)
ONE_AM_MAX_HOURS = 17758417
OUT_OF_RANGE_WINDOWS = (str(MIDNIGHT_MAX_HOURS + 1), "100000000",
                        str(10 ** 100))


def at(now):
    """ Fix the current UTC time the look back window bound is read at. """
    return mock.patch.object(config_module, "_utc_now", return_value=now,
                             create=True)


class LookbackWindowOptionTest(unittest.TestCase):
    """
    --lookback-hours is bounded by the window the collectors can subtract
    from the current UTC time, the same bound load_run_config() applies to
    LOOKBACK_HOURS, and a value beyond it is a parser error.
    """

    def rejected(self, argv):
        """ Return (exit code, standard error) of a refused cli.main(). """
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            with self.assertRaises(SystemExit) as exit_request:
                cli.main(argv)
        return exit_request.exception.code, errors.getvalue()

    def test_accepts_a_window_up_to_the_bound(self):
        for hours in (1, 24, 72, MIDNIGHT_MAX_HOURS):
            with self.subTest(hours=hours), at(MIDNIGHT_UTC):
                args = cli.parse_args(["run", "--lookback-hours", str(hours)])
                self.assertEqual(hours, args.lookback_hours)

    def test_the_bound_follows_the_current_time(self):
        with at(ONE_AM_UTC):
            args = cli.parse_args(
                ["run", "--lookback-hours", str(ONE_AM_MAX_HOURS)])
            self.assertEqual(ONE_AM_MAX_HOURS, args.lookback_hours)
            self.assertEqual(2, refused(
                ["run", "--lookback-hours", str(ONE_AM_MAX_HOURS + 1)]))

    def test_rejects_a_window_beyond_the_datetime_range_before_loading(self):
        for raw in OUT_OF_RANGE_WINDOWS:
            with self.subTest(raw=raw), at(MIDNIGHT_UTC), \
                    mock.patch.dict(os.environ, {"LOOKBACK_HOURS": "24"},
                                    clear=True), \
                    mock.patch.object(config_module, "_dotenv_values",
                                      return_value={}) as dotenv, \
                    mock.patch.object(cli, "command_run") as handler:
                code, errors = self.rejected(
                    ["run", "--lookback-hours", raw,
                     "--summarizer-backend", "plain"])

                self.assertEqual(2, code)
                self.assertIn("usage:", errors)
                self.assertIn("--lookback-hours", errors)
                self.assertIn("representable UTC datetime", errors)
                self.assertNotIn("Traceback", errors)
                dotenv.assert_not_called()
                handler.assert_not_called()

    def test_still_rejects_zero_and_a_non_integer(self):
        for raw in ("0", "-1", "soon"):
            with self.subTest(raw=raw), at(MIDNIGHT_UTC):
                self.assertEqual(2, refused(["run", "--lookback-hours", raw]))

    def test_help_names_the_datetime_range(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit):
                cli.parse_args(["run", "--help"])

        self.assertIn("within the representable UTC datetime range",
                      " ".join(output.getvalue().split()))


class LookbackWindowSettingTest(unittest.TestCase):
    """
    cli.main ends a run whose effective LOOKBACK_HOURS is beyond the
    representable UTC datetime range with exit code 1, before anything is
    collected, while a valid --lookback-hours wins without reading it.
    """

    def main(self, argv, environment, dotenv=None, handler="command_run"):
        """ Return (exit code, configuration, error log, collector mocks). """
        seen = []

        def record(_args, configured):
            seen.append(configured)
            return 0

        with at(MIDNIGHT_UTC), \
                mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(config_module, "_dotenv_values",
                                  return_value=dict(dotenv or {})), \
                mock.patch.object(config_module, "detect_font_path",
                                  return_value=None), \
                mock.patch.object(cli.arxiv, "collect") as arxiv_collect, \
                mock.patch.object(cli.news_rss, "collect") as rss_collect, \
                mock.patch.object(cli, handler, side_effect=record), \
                self.assertLogs("ai_digest.cli", level="INFO") as logs:
            code = cli.main(argv)
            # assertLogs needs at least one record on a successful run.
            cli.logger.info("done")
        return (code, (seen[0] if seen else None), "\n".join(logs.output),
                (arxiv_collect, rss_collect))

    def test_an_out_of_range_setting_ends_the_run_before_collecting(self):
        for source in ("environment", ".env"):
            for raw in OUT_OF_RANGE_WINDOWS:
                with self.subTest(source=source, raw=raw):
                    setting = {"LOOKBACK_HOURS": raw}
                    if source == "environment":
                        result = self.main(
                            ["run", "--summarizer-backend", "plain"], setting)
                    else:
                        result = self.main(
                            ["run", "--summarizer-backend", "plain"], {},
                            dotenv=setting)
                    code, configured, log, collectors = result

                    self.assertEqual(1, code)
                    self.assertIsNone(configured)
                    self.assertIn("ERROR", log)
                    self.assertIn("LOOKBACK_HOURS", log)
                    self.assertIn("representable UTC datetime", log)
                    self.assertNotIn("Traceback", log)
                    for collect in collectors:
                        collect.assert_not_called()

    def test_a_valid_option_wins_over_an_out_of_range_setting(self):
        for environment, dotenv in (({"LOOKBACK_HOURS": "100000000"}, {}),
                                    ({}, {"LOOKBACK_HOURS": "100000000"})):
            with self.subTest(environment=environment, dotenv=dotenv):
                code, configured, _log, _collectors = self.main(
                    ["run", "--lookback-hours", "72",
                     "--summarizer-backend", "plain"],
                    environment, dotenv)

                self.assertEqual(0, code)
                self.assertEqual(72, configured.lookback_hours)

    def test_an_invalid_option_is_not_rescued_by_a_valid_setting(self):
        with at(MIDNIGHT_UTC), \
                mock.patch.dict(os.environ, {"LOOKBACK_HOURS": "24"},
                                clear=True):
            self.assertEqual(2, refused(
                ["run", "--lookback-hours", "100000000"]))

    def test_other_settings_are_still_validated_beside_the_option(self):
        for environment in ({"LOOKBACK_HOURS": "100000000",
                             "MAX_TOPICS": "0"},
                            {"LOOKBACK_HOURS": "100000000",
                             "ANTHROPIC_MODEL": "old"}):
            with self.subTest(environment=environment):
                code, configured, log, _collectors = self.main(
                    ["run", "--lookback-hours", "72",
                     "--summarizer-backend", "plain"], environment)

                self.assertEqual(1, code)
                self.assertIsNone(configured)
                self.assertNotIn("LOOKBACK_HOURS", log)

    def test_render_keeps_a_large_stored_report_window(self):
        code, configured, _log, _collectors = self.main(
            ["render", VALID_DATE], {"LOOKBACK_HOURS": "100000000"},
            handler="command_render")

        self.assertEqual(0, code)
        self.assertEqual(100000000, configured.lookback_hours)

    def test_demo_and_list_ignore_the_window(self):
        for argv, handler in ((["demo"], "command_demo"),
                              (["list"], "command_list")):
            with self.subTest(argv=argv):
                code, configured, _log, _collectors = self.main(
                    argv, {"LOOKBACK_HOURS": "100000000"}, handler=handler)

                self.assertEqual(0, code)
                self.assertIsNotNone(configured)


# A leap day only 2024 actually has, and a shape-valid but impossible
# calendar date, for the three subcommands that take an explicit date.
VALID_DATE = "2024-02-29"
IMPOSSIBLE_DATE = "2026-02-31"
NON_CANONICAL_DATE = "2026-2-1"
FULLWIDTH_DATE = "\uff12\uff10\uff12\uff16-11-07"


class ReportDateOptionTest(unittest.TestCase):
    """ 'run', 'demo' and 'render' reject an impossible date at the parser. """

    def test_run_accepts_a_real_calendar_date(self):
        args = cli.parse_args(["run", "--date", VALID_DATE])

        self.assertEqual(VALID_DATE, args.date)

    def test_demo_accepts_a_real_calendar_date(self):
        args = cli.parse_args(["demo", "--date", VALID_DATE])

        self.assertEqual(VALID_DATE, args.date)

    def test_render_accepts_a_real_calendar_date(self):
        args = cli.parse_args(["render", VALID_DATE])

        self.assertEqual(VALID_DATE, args.date)

    def test_only_run_refuses_a_date_after_today(self):
        # The refusal of a future date is run's, as the window it would
        # collect has not happened yet. demo files its sample under any
        # real date, and render reads whatever date is stored.
        future = "2099-01-01"
        self.assertEqual(2, refused(["run", "--date", future]))
        self.assertEqual(future, cli.parse_args(
            ["demo", "--date", future]).date)
        self.assertEqual(future, cli.parse_args(["render", future]).date)
        with mock.patch.object(config_module, "_dotenv_values",
                               return_value={}), \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(cli, "command_demo",
                                  return_value=0) as demo, \
                mock.patch.object(cli, "command_list",
                                  return_value=0) as listing:
            self.assertEqual(0, cli.main(["demo", "--date", future]))
            self.assertEqual(0, cli.main(["list"]))
        self.assertEqual(future, demo.call_args.args[0].date)
        self.assertFalse(hasattr(demo.call_args.args[0], "window_end"))
        self.assertFalse(hasattr(listing.call_args.args[0], "window_end"))

    def test_run_rejects_an_impossible_calendar_date(self):
        self.assertEqual(2, refused(["run", "--date", IMPOSSIBLE_DATE]))

    def test_demo_rejects_an_impossible_calendar_date(self):
        self.assertEqual(2, refused(["demo", "--date", IMPOSSIBLE_DATE]))

    def test_render_rejects_an_impossible_calendar_date(self):
        self.assertEqual(2, refused(["render", IMPOSSIBLE_DATE]))

    def test_run_rejects_a_non_canonical_date(self):
        self.assertEqual(2, refused(["run", "--date", NON_CANONICAL_DATE]))

    def test_demo_rejects_a_non_canonical_date(self):
        self.assertEqual(2, refused(["demo", "--date", NON_CANONICAL_DATE]))

    def test_render_rejects_a_non_canonical_date(self):
        self.assertEqual(2, refused(["render", NON_CANONICAL_DATE]))

    def test_every_command_rejects_a_date_in_full_width_digits(self):
        for argv in (["run", "--date", FULLWIDTH_DATE],
                     ["demo", "--date", FULLWIDTH_DATE],
                     ["render", FULLWIDTH_DATE]):
            with self.subTest(argv=argv):
                self.assertEqual(2, refused(argv))


class OverridePrecedenceTest(unittest.TestCase):
    """ A valid option wins without its lower priority value being read. """

    def main(self, argv, environment, handler="command_run"):
        """ Return (exit code, configuration the handler received). """
        seen = []

        def record(_args, configured):
            seen.append(configured)
            return 0

        with mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(config_module, "_dotenv_values",
                                  return_value={}), \
                mock.patch.object(cli, "is_usable_font_path",
                                  return_value=True), \
                mock.patch.object(cli, handler, side_effect=record):
            code = cli.main(argv)
        return code, (seen[0] if seen else None)

    def test_run_option_wins_over_an_invalid_environment_value(self):
        code, configured = self.main(
            ["run", "--max-topics", "3", "--lookback-hours", "5",
             "--font-path", "/x.ttf"],
            {"MAX_TOPICS": "0", "LOOKBACK_HOURS": "abc",
             "AI_DIGEST_FONT_PATH": "/no/such/font.ttf"})

        self.assertEqual(0, code)
        self.assertEqual((3, 5, "/x.ttf"), (
            configured.max_topics, configured.lookback_hours,
            configured.font_path))

    def test_demo_option_wins_over_an_invalid_environment_value(self):
        code, configured = self.main(
            ["demo", "--max-topics", "3", "--font-path", "/x.ttf"],
            {"MAX_TOPICS": "7", "AI_DIGEST_FONT_PATH": "/no/such/font.ttf"},
            handler="command_demo")

        self.assertEqual(0, code)
        self.assertEqual(3, configured.max_topics)

    def test_render_option_wins_over_an_invalid_environment_value(self):
        code, configured = self.main(
            ["render", VALID_DATE, "--font-path", "/x.ttf"],
            {"AI_DIGEST_FONT_PATH": "/no/such/font.ttf",
             "LOOKBACK_HOURS": "0"},
            handler="command_render")

        # LOOKBACK_HOURS is not replaced, so render still refuses it.
        self.assertEqual(1, code)
        self.assertIsNone(configured)

        code, configured = self.main(
            ["render", VALID_DATE, "--font-path", "/x.ttf"],
            {"AI_DIGEST_FONT_PATH": "/no/such/font.ttf"},
            handler="command_render")

        self.assertEqual(0, code)
        self.assertEqual("/x.ttf", configured.font_path)

    def test_an_invalid_value_without_an_override_still_fails(self):
        for argv, environment, handler in (
                (["run"], {"MAX_TOPICS": "0"}, "command_run"),
                (["run", "--lookback-hours", "5"], {"MAX_TOPICS": "0"},
                 "command_run"),
                (["demo"], {"MAX_TOPICS": "0"}, "command_demo")):
            with self.subTest(argv=argv):
                code, configured = self.main(argv, environment, handler)
                self.assertEqual(1, code)
                self.assertIsNone(configured)

    def test_an_invalid_option_is_still_a_parser_error(self):
        self.assertEqual(2, refused(["run", "--max-topics", "0"]))

    def test_a_legacy_variable_is_refused_beside_an_override(self):
        code, configured = self.main(
            ["run", "--summarizer-model", "m"],
            {"ANTHROPIC_MODEL": "old"})

        self.assertEqual(1, code)
        self.assertIsNone(configured)

    def test_list_ignores_an_invalid_setting_outside_its_scope(self):
        code, configured = self.main(
            ["list"], {"MAX_TOPICS": "0", "LOOKBACK_HOURS": "abc"},
            handler="command_list")

        self.assertEqual(0, code)
        self.assertIsNotNone(configured)


class FontPathOptionTest(unittest.TestCase):
    """
    'run', 'demo' and 'render' reject an unusable --font-path at the
    parser boundary. is_usable_font_path() is mocked for the usable and
    the Pillow-refused cases, so nothing here depends on a font actually
    installed on the host. The missing-file and directory cases need no
    mock, since they fail the existence check on their own.
    """

    def test_accepts_a_usable_path(self):
        with mock.patch.object(cli, "is_usable_font_path", return_value=True):
            args = cli.parse_args(["run", "--font-path", "/some/font.ttf"])

        self.assertEqual("/some/font.ttf", args.font_path)

    def test_rejects_a_path_pillow_cannot_load(self):
        with mock.patch.object(cli, "is_usable_font_path",
                               return_value=False):
            self.assertEqual(
                2, refused(["run", "--font-path", "/bad/font.ttf"]))

    def test_rejects_a_missing_file(self):
        self.assertEqual(
            2, refused(["run", "--font-path", "/no/such/font.ttf"]))

    def test_rejects_a_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(2, refused(["run", "--font-path", directory]))

    def test_rejects_a_blank_value(self):
        self.assertEqual(2, refused(["run", "--font-path", ""]))

    def test_rejects_a_whitespace_only_value(self):
        self.assertEqual(2, refused(["run", "--font-path", "   "]))

    def test_demo_and_render_reject_the_same_way(self):
        self.assertEqual(2, refused(["demo", "--font-path", ""]))
        self.assertEqual(
            2, refused(["render", "2026-08-02", "--font-path", ""]))


class ModeOptionTest(unittest.TestCase):
    """ Token settings must accept the documented values only. """

    def test_accepts_a_known_backend(self):
        applied = cli.apply_overrides(
            Config(), cli.parse_args(["run", "--summarizer-backend", "plain"]))

        self.assertEqual("plain", applied.summarizer_backend)

    def test_rejects_an_unknown_backend(self):
        self.assertEqual(2, refused(["run", "--summarizer-backend", "claud"]))

    def test_accepts_a_backend_with_surrounding_whitespace_and_case(self):
        # _env_token() normalizes SUMMARIZER_BACKEND the same way, so a
        # value that would be accepted from the environment must not be
        # refused here just because it arrived as a CLI option instead.
        applied = cli.apply_overrides(
            Config(),
            cli.parse_args(["run", "--summarizer-backend", " PLAIN "]))

        self.assertEqual("plain", applied.summarizer_backend)

    def test_thinking_mode_and_tool_choice_mode_are_normalized_too(self):
        args = cli.parse_args([
            "run", "--summarizer-thinking-mode", " DISABLED ",
            "--summarizer-tool-choice-mode", " AUTO ",
            "--summarizer-text-json-fallback", " ENABLED ",
        ])

        self.assertEqual("disabled", args.summarizer_thinking_mode)
        self.assertEqual("auto", args.summarizer_tool_choice_mode)
        self.assertEqual("enabled", args.summarizer_text_json_fallback)


class NewsFeedUrlsOptionTest(unittest.TestCase):
    """
    --news-feed-urls must reject any non-HTTPS item at the parser
    boundary, the same place --font-path and --date do it, so an
    override reaches command_run() only once every item is HTTPS.
    """

    def test_accepts_a_single_https_url(self):
        args = cli.parse_args(
            ["run", "--news-feed-urls", "https://a.example/feed"])

        self.assertEqual(["https://a.example/feed"], args.news_feed_urls)

    def test_accepts_several_https_urls(self):
        args = cli.parse_args([
            "run", "--news-feed-urls",
            "https://a.example/feed,https://b.example/feed",
        ])

        self.assertEqual(
            ["https://a.example/feed", "https://b.example/feed"],
            args.news_feed_urls)

    def test_accepts_a_blank_value_as_an_empty_list(self):
        args = cli.parse_args(["run", "--news-feed-urls", ""])

        self.assertEqual([], args.news_feed_urls)

    def test_rejects_an_http_url(self):
        self.assertEqual(
            2, refused(["run", "--news-feed-urls", "http://a.example/feed"]))

    def test_rejects_a_relative_value(self):
        self.assertEqual(
            2, refused(["run", "--news-feed-urls", "a.example/feed"]))

    def test_rejects_a_hostless_https_url(self):
        self.assertEqual(
            2, refused(["run", "--news-feed-urls", "https:///feed"]))

    def test_rejects_a_mixed_list(self):
        self.assertEqual(2, refused([
            "run", "--news-feed-urls",
            "https://a.example/feed,http://b.example/feed",
        ]))


if __name__ == "__main__":
    unittest.main()
