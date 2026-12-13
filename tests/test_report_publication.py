#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_report_publication.py: Publication failure atomicity of cli.py
#
#  Description:
#  This test suite covers the writer paths of cli.py end to end: 'run',
#  'demo' and 'render' all build a report in a staging directory and
#  publish it to <DATA_DIR>/<date> only once every artifact it needs
#  exists, so a failure partway through must never leave a half-written
#  or mixed-version report where a complete one used to stand, or should
#  now stand.
#
#  Each case injects a failure into one stage of the pipeline -
#  illustration, the JSON write, the summary image, the standalone HTML,
#  or the final publish itself - and checks the archive from the
#  outside, through list_dates() and load_report(), exactly as the
#  viewer would. 'run' uses SUMMARIZER_BACKEND=plain and collect_entries()
#  is replaced by a stub, so no network access and no credential are
#  needed. Every case uses a temporary directory as the archive and
#  touches nothing under data/.
#
#  The past date cases drive cli.main() through both real collectors,
#  with only the request and the feed parser replaced by fixtures, so
#  that the window decides what is collected. They fix the clock and set
#  TZ, so they need time.tzset().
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
#      python -m unittest tests.test_report_publication
#
#  Test Cases:
#    - 'run' on a new date: a failure in illustration, in the JSON write,
#      in the summary image, in the standalone HTML, or in the final
#      publish itself leaves no final report and exits 1.
#    - 'run' on an existing date: the same failures leave the existing
#      report exactly as it was and exit 1.
#    - 'run' on an existing date: a successful rerun replaces the report
#      as a whole and drops an artifact only the previous report had.
#    - A credential an image credit picked up refuses the publication
#      before report.json is written, keeping the existing report byte for
#      byte and leaving no staging directory.
#    - 'demo' follows the same new-date and same-date publication
#      contract as 'run', for one generation failure, one publication
#      failure and a successful replacement.
#    - 'demo' rejects an impossible sample date before any report work,
#      when '--date' does not override it.
#    - 'render' on a generation failure leaves the stored report
#      untouched. On a publication failure it rolls the stored report
#      back. On success it keeps the authoritative report.json and topic
#      assets while replacing the derived artifacts.
#    - Require style.css on every publication path. Missing, non-regular
#      or inaccessible stylesheets cause failure without changing stored
#      reports.
#    - 'run' with no --date files the report under the host's local
#      calendar date, not UTC's, when the two disagree.
#    - 'run' with a past --date, through both real collectors over a
#      stubbed network, collects that day rather than the hours before
#      the run, records its UTC window and when it was generated, and
#      replaces only that day as a whole, twice, leaving other days.
#    - Every failure of such a run, from no source read to a failed
#      publication, exits 1 and leaves the archive byte for byte.
#    - A partly failed collection, arXiv refused or out of HTTP 429
#      retries, warns and publishes what the feeds offered.
#    - The window reaches the HTML, the viewer, the summary image and the
#      prompt of both API backends, and an offline smoke run goes from a
#      past run through the viewer and render to an ordinary run.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt (the command line module imports the whole pipeline)
#
#  Version History:
#  v1.4 2026-12-13
#       Cover refusal to publish reports with credentials in image credits.
#  v1.3 2026-12-03
#       Cover stylesheet failures and successful copying in all writers.
#  v1.2 2026-12-02
#       Cover collecting a past date again end to end, and take the local
#       date from the clock 'run' reads once.
#  v1.1 2026-09-23
#       Cover an implicit report date filing under the host's local
#       calendar date, not UTC's, when the two disagree.
#  v1.0 2026-09-06
#       Initial release.
#
########################################################################

import contextlib
import errno
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qsl

import requests
from PIL import Image

import cli
from ai_digest import CollectionResult, Entry, Topic
from ai_digest.storage import (BACKUP_PREFIX, list_dates, load_report,
                               report_dir, save_report)
from config import Config

DATE = "2026-08-02"


def tiny_png_bytes() -> bytes:
    """ Return a minimal, decodable one pixel PNG for a topic image. """
    buffer = io.BytesIO()
    Image.new("RGB", (1, 1), "red").save(buffer, format="PNG")
    return buffer.getvalue()


def make_entries():
    """ Return two distinct entries, recent enough to survive dedup. """
    return [
        Entry(source_type="paper", title="Paper about A",
             url="https://example.test/a",
             summary="One sentence about A. Another sentence.",
             published="2026-08-02T00:00:00+00:00", origin="cs.AI"),
        Entry(source_type="news", title="News about B",
             url="https://example.test/b",
             summary="One sentence about B.",
             published="2026-08-02T01:00:00+00:00", origin="Example Feed"),
    ]


def make_topic(marker: str = "old") -> Topic:
    """ Return a minimal topic usable as a stored report's content. """
    return Topic(category="テスト", title="見出し", bullets=[marker],
                sources=[{"title": "出典", "url": "https://example.test/a"}])


def make_config(data_dir: str, **overrides) -> Config:
    """ Return a config that never touches the network or a credential. """
    return replace(Config(), data_dir=data_dir, summarizer_backend="plain",
                   **overrides)


def run_with_stub_collection(argv, config):
    """ Run cli.command_run with collect_entries() replaced by a stub. """
    args = cli.parse_args(argv)
    result = CollectionResult(entries=make_entries(), sources_total=2)
    with mock.patch.object(cli, "collect_entries", return_value=result):
        return cli.command_run(args, config)


# The failure is injected on the object cli.py itself calls, so a case
# proves the boundary command_run() and command_demo() actually use.
GENERATION_FAILURE_TARGETS = (
    "cli.attach_images",
    "cli.write_report_json",
    "cli.compose_image.compose",
    "cli.build.write_report_html",
)


class RunNewDateTest(unittest.TestCase):
    """ 'run' filing a date that has no report yet. """

    def test_a_generation_failure_leaves_no_final_report(self):
        for target in GENERATION_FAILURE_TARGETS:
            with self.subTest(target=target):
                with tempfile.TemporaryDirectory() as data_dir:
                    config = make_config(data_dir)
                    with mock.patch(target, side_effect=RuntimeError("boom")):
                        with self.assertLogs("ai_digest.cli", "ERROR"):
                            status = run_with_stub_collection(
                                ["run", "--date", DATE, "--no-images"],
                                config)

                    self.assertEqual(1, status)
                    self.assertEqual([], list_dates(data_dir))
                    self.assertFalse(os.path.isdir(
                        report_dir(data_dir, DATE)))

    def test_a_publication_failure_leaves_no_final_report(self):
        with tempfile.TemporaryDirectory() as data_dir:
            config = make_config(data_dir)
            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=OSError("simulated disk failure")):
                with self.assertLogs("ai_digest.cli", "ERROR"):
                    status = run_with_stub_collection(
                        ["run", "--date", DATE, "--no-images"], config)

            self.assertEqual(1, status)
            self.assertEqual([], list_dates(data_dir))
            self.assertFalse(os.path.isdir(report_dir(data_dir, DATE)))

    def test_success_publishes_a_complete_report(self):
        with tempfile.TemporaryDirectory() as data_dir:
            config = make_config(data_dir)
            status = run_with_stub_collection(
                ["run", "--date", DATE, "--no-images"], config)

            self.assertEqual(0, status)
            self.assertEqual([DATE], list_dates(data_dir))
            loaded = load_report(data_dir, DATE)
            self.assertTrue(loaded["topics"])
            directory = report_dir(data_dir, DATE)
            self.assertTrue(os.path.isfile(
                os.path.join(directory, "summary.png")))
            self.assertTrue(os.path.isfile(
                os.path.join(directory, "index.html")))


class ImplicitReportDateTest(unittest.TestCase):
    """
    An implicit report date - 'run' with --date left out - files the
    report under the host's local calendar date, not UTC's, since cron
    runs it on the host's own clock and a report naming the wrong day
    around the date boundary is filed where nobody looking for it that
    day would find it.
    """

    @unittest.skipUnless(hasattr(time, "tzset"), "requires time.tzset")
    def test_files_the_report_under_the_local_date_not_utc(self):
        # 00:30 on 2026-08-03 in Japan is still 2026-08-02 in UTC: the
        # two dates disagree by exactly one day, so which one
        # command_run() used is unambiguous.
        utc_now = datetime(2026, 8, 2, 15, 30, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as data_dir:
            config = make_config(data_dir)
            with host_zone("JST-9"), \
                    mock.patch.object(cli, "_now", return_value=utc_now):
                status = run_with_stub_collection(
                    ["run", "--no-images"], config)

            self.assertEqual(0, status)
            self.assertEqual(["2026-08-03"], list_dates(data_dir))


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


def snapshot(directory):
    """ Return every file under directory with its bytes. """
    files = {}
    for root, _dirs, names in os.walk(directory):
        for name in names:
            path = os.path.join(root, name)
            with open(path, "rb") as handle:
                files[os.path.relpath(path, directory)] = handle.read()
    return files


def utc(*fields):
    """ Return an aware UTC datetime. """
    return datetime(*fields, tzinfo=timezone.utc)


def _load_viewer(directory):
    """ Import app.py with DATA_DIR pointing at directory. """
    import config as config_module

    with mock.patch.dict(os.environ, {"DATA_DIR": directory}, clear=True), \
            mock.patch.object(config_module, "load_dotenv", None):
        if "app" in sys.modules:
            return importlib.reload(sys.modules["app"])
        return importlib.import_module("app")


# 2026-12-03 10:47 on a host in Japan. The run collects 2026-12-02, whose
# 24 hours end at 2026-12-03 00:00 JST, 2026-12-02 15:00 UTC.
E2E_NOW = utc(2026, 12, 3, 1, 47)
PAST_DATE = "2026-12-02"
PAST_START = utc(2026, 12, 1, 15)
PAST_END = utc(2026, 12, 2, 15)
PERIOD_TEXT = ("2026-12-01 15:00:00 UTC から 2026-12-02 15:00:00 UTC まで"
               "（24 時間）")
CATEGORIES = ("cs.AI", "cs.LG", "cs.CL")
FEEDS = ("https://feeds.test/one", "https://feeds.test/two",
         "https://feeds.test/three")


# Titles far enough apart that deduplication keeps every entry.
TITLES = {
    "https://arxiv.org/abs/late": "Sparse attention for long documents",
    "https://arxiv.org/abs/window": "Robust reward models under shift",
    "https://news.test/next-morning": "Chip maker opens a new data centre",
    "https://news.test/window-early": "Open weights released for coding",
    "https://news.test/at-midnight": "Regulator publishes safety guidance",
    "https://news.test/window-noon": "Benchmark update for speech systems",
    "https://news.test/old": "Quarterly survey of research labs",
}


def feed_item(url, published):
    """ Return a parsed feed entry published at an aware datetime. """
    return SimpleNamespace(link=url, title=TITLES[url],
                           summary="One sentence about it.",
                           published_parsed=published.timetuple())


# What each source offers, newest first for arXiv as its API sorts.
# Only the entries marked 'window' lie inside 2026-12-02 in Japan. The
# rest lie inside the 24 hours before the moment of the run, which is
# what a past --date used to collect.
PAPERS = {
    "cs.AI": [
        feed_item("https://arxiv.org/abs/late", utc(2026, 12, 2, 23)),
        feed_item("https://arxiv.org/abs/window", utc(2026, 12, 2, 10)),
    ],
    "cs.LG": [], "cs.CL": [],
}
ARTICLES = {
    FEEDS[0]: [
        feed_item("https://news.test/next-morning", utc(2026, 12, 2, 20)),
        feed_item("https://news.test/window-early", utc(2026, 12, 1, 16)),
        feed_item("https://news.test/at-midnight", PAST_END),
    ],
    FEEDS[1]: [feed_item("https://news.test/window-noon",
                         utc(2026, 12, 2, 3))],
    FEEDS[2]: [],
}
WINDOW_URLS = {"https://arxiv.org/abs/window",
               "https://news.test/window-early",
               "https://news.test/window-noon"}


class _Response:
    """ The response https_get() yields, carrying a key to the fixture. """

    def __init__(self, key, status_code=200):
        self.content = key.encode("utf-8")
        self.status_code = status_code

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("{0} error".format(self.status_code))

    def iter_content(self, chunk_size=None):
        yield self.content


class SourceFixture:
    """
    Stand in for the network under both real collectors.

    statuses maps a category or a feed URL to the HTTP statuses its
    requests answer with, in order, when it is not simply 200.
    """

    def __init__(self, papers=None, articles=None, statuses=None):
        self.papers = PAPERS if papers is None else papers
        self.articles = ARTICLES if articles is None else articles
        self.statuses = {key: list(value)
                         for key, value in (statuses or {}).items()}
        self.urls = []

    def get(self, url, _timeout, _user_agent, stream=False):
        self.urls.append(url)
        if url.startswith("https://export.arxiv.org/"):
            query = dict(parse_qsl(url.partition("?")[2]))
            key = query["search_query"].split()[0][len("cat:"):]
        else:
            key = url
        pending = self.statuses.get(key)
        status = pending.pop(0) if pending else 200
        return _Response(key, status)

    def parse(self, content):
        key = content.decode("utf-8")
        entries = self.papers.get(key, self.articles.get(key, []))
        return SimpleNamespace(entries=list(entries), bozo=0,
                               feed=SimpleNamespace(title="Feed"))


@unittest.skipUnless(hasattr(time, "tzset"), "requires time.tzset")
class PastDateRunTest(unittest.TestCase):
    """
    run --date with a past date, end to end: both real collectors over a
    stubbed network, the plain or a stubbed API backend, and the real
    publication into a temporary archive.
    """

    def run_cli(self, data_dir, argv, sources=None, environment=None):
        """ Run cli.main() at E2E_NOW in Japan. Return (code, logs). """
        sources = sources or SourceFixture()
        with host_zone("JST-9", environment), \
                mock.patch.object(cli, "_now", return_value=E2E_NOW,
                                  create=True), \
                mock.patch.object(cli.arxiv, "_utc_now",
                                  return_value=E2E_NOW), \
                mock.patch.object(cli.news_rss, "_utc_now",
                                  return_value=E2E_NOW), \
                mock.patch("config._dotenv_values", return_value={}), \
                mock.patch("config.detect_font_path", return_value=None), \
                mock.patch.object(cli.arxiv, "https_get",
                                  side_effect=sources.get), \
                mock.patch.object(cli.news_rss, "https_get",
                                  side_effect=sources.get), \
                mock.patch.object(cli.arxiv.feedparser, "parse",
                                  side_effect=sources.parse), \
                mock.patch.object(cli.arxiv.time, "sleep"), \
                self.assertLogs("ai_digest", "INFO") as logs:
            options = ["--data-dir", data_dir]
            if argv[0] == "run":
                options += ["--no-images",
                            "--arxiv-categories", ",".join(CATEGORIES),
                            "--news-feed-urls", ",".join(FEEDS)]
            cli.logger.info("start")
            code = cli.main(argv + options)
        return code, "\n".join(logs.output)

    def past_run(self, data_dir, sources=None, backend="plain",
                 environment=None):
        return self.run_cli(
            data_dir, ["run", "--date", PAST_DATE, "--lookback-hours", "24",
                       "--summarizer-backend", backend],
            sources, environment)

    def cited(self, data_dir, date=PAST_DATE):
        report = load_report(data_dir, date)
        return {source["url"] for topic in report["topics"]
                for source in topic.sources}

    def seed(self, data_dir):
        """ Store the past date and its neighbours, with a stale image. """
        for date in ("2026-11-15", "2026-12-01", PAST_DATE, "2026-12-03"):
            save_report(data_dir, date, [make_topic(date)],
                        {"run": "old", "lookback_hours": 24})
        stale = os.path.join(report_dir(data_dir, PAST_DATE), "topic-9.png")
        with open(stale, "wb") as handle:
            handle.write(b"stale image data")
        return stale

    def neighbours(self, files):
        return {name: content for name, content in files.items()
                if not name.startswith(PAST_DATE)}

    def test_collects_the_day_and_not_the_hours_before_the_run(self):
        with tempfile.TemporaryDirectory() as data_dir:
            code, log = self.past_run(data_dir)

            self.assertEqual(0, code)
            self.assertEqual(WINDOW_URLS, self.cited(data_dir))
            stats = load_report(data_dir, PAST_DATE)["stats"]
            self.assertEqual(PAST_START.isoformat(),
                             stats["collection_start"])
            self.assertEqual(PAST_END.isoformat(), stats["collection_end"])
            self.assertEqual(24, stats["lookback_hours"])
            self.assertEqual(E2E_NOW.isoformat(), stats["generated_at"])
            self.assertIn("between 2026-12-01T15:00:00+00:00 and "
                          "2026-12-02T15:00:00+00:00, end excluded", log)

    def test_two_runs_replace_the_day_whole_and_leave_other_days(self):
        with tempfile.TemporaryDirectory() as data_dir:
            stale = self.seed(data_dir)
            before = snapshot(data_dir)
            published = []
            for _ in range(2):
                code, _log = self.past_run(data_dir)
                self.assertEqual(0, code)
                self.assertFalse(os.path.exists(stale))
                self.assertEqual(WINDOW_URLS, self.cited(data_dir))
                after = snapshot(data_dir)
                self.assertEqual(self.neighbours(before),
                                 self.neighbours(after))
                published.append(sorted(
                    name for name in after if name.startswith(PAST_DATE)))

            self.assertEqual(published[0], published[1])
            self.assertIn(os.path.join(PAST_DATE, "summary.png"),
                          published[0])
            self.assertIn(os.path.join(PAST_DATE, "index.html"),
                          published[0])
            self.assertIn(os.path.join(PAST_DATE, "topic-1.png"),
                          published[0])
            self.assertNotIn(os.path.join(PAST_DATE, "topic-9.png"),
                             published[0])
            self.assertEqual(["2026-12-03", PAST_DATE, "2026-12-01",
                              "2026-11-15"], list_dates(data_dir))

    def test_every_failure_keeps_the_stored_day_and_its_neighbours(self):
        failed_sources = SourceFixture(statuses=dict(
            {category: [403] for category in CATEGORIES},
            **{feed: [500] for feed in FEEDS}))
        outside = SourceFixture(
            papers={"cs.AI": [feed_item("https://arxiv.org/abs/late",
                                        utc(2026, 12, 2, 23))]},
            articles={FEEDS[0]: [feed_item("https://news.test/old",
                                           utc(2026, 11, 20))]})
        cases = (
            ("every source failed", failed_sources, None, True),
            ("nothing inside the window", outside, None, True),
            ("the summarizer raised", None,
             mock.patch.object(cli.plain, "summarize",
                               side_effect=RuntimeError("boom")), False),
            ("no usable topic", None,
             mock.patch.object(cli.plain, "summarize", return_value=[]),
             False),
            ("generation failed", None,
             mock.patch("cli.compose_image.compose",
                        side_effect=RuntimeError("boom")), False),
            ("publication failed", None,
             mock.patch("ai_digest.storage.os.rename",
                        side_effect=OSError("simulated disk failure")),
             False),
        )
        for name, sources, failure, unsummarized in cases:
            with self.subTest(case=name), \
                    tempfile.TemporaryDirectory() as data_dir:
                self.seed(data_dir)
                before = snapshot(data_dir)
                with (failure or contextlib.nullcontext()), \
                        mock.patch.object(cli.plain, "summarize",
                                          wraps=cli.plain.summarize) \
                        if failure is None else contextlib.nullcontext() \
                        as watched:
                    code, log = self.past_run(data_dir, sources)

                self.assertEqual(1, code)
                self.assertIn("ERROR", log)
                self.assertEqual(before, snapshot(data_dir))
                self.assertEqual(
                    ["2026-11-15", "2026-12-01", PAST_DATE, "2026-12-03"],
                    sorted(os.listdir(data_dir)))
                if unsummarized:
                    watched.assert_not_called()

    def test_a_partly_failed_collection_publishes_what_was_read(self):
        # Every arXiv category refuses with 403, and one exhausts its 429
        # retries, while the three feeds answer.
        for statuses in ({category: [403] for category in CATEGORIES},
                         {"cs.AI": [429, 429, 429], "cs.LG": [403],
                          "cs.CL": [403]}):
            with self.subTest(statuses=statuses), \
                    tempfile.TemporaryDirectory() as data_dir:
                sources = SourceFixture(statuses=statuses)
                code, log = self.past_run(data_dir, sources)

                self.assertEqual(0, code)
                self.assertIn("WARNING ai_digest.cli", log.replace(":", " "))
                self.assertIn("continuing with 3 of 6 sources. A total of 3 "
                              "failed", log)
                self.assertEqual({"https://news.test/window-early",
                                  "https://news.test/window-noon"},
                                 self.cited(data_dir))
                arxiv_requests = [url for url in sources.urls
                                  if "export.arxiv.org" in url]
                self.assertEqual(
                    len(CATEGORIES) + (2 if 429 in statuses["cs.AI"] else 0),
                    len(arxiv_requests))

    def test_the_period_reaches_html_viewer_and_image(self):
        with tempfile.TemporaryDirectory() as data_dir:
            code, _log = self.past_run(data_dir)
            self.assertEqual(0, code)

            directory = report_dir(data_dir, PAST_DATE)
            with open(os.path.join(directory, "index.html"),
                      encoding="utf-8") as handle:
                html = handle.read()
            self.assertIn("収集期間: " + PERIOD_TEXT, html)
            self.assertNotIn("過去 24 時間", html)
            with Image.open(os.path.join(directory, "summary.png")) as image:
                self.assertEqual((1536, 1024), image.size)

            viewer = _load_viewer(data_dir)
            page = viewer.app.test_client().get(
                "/reports/" + PAST_DATE).get_data(as_text=True)
            self.assertIn("収集期間: " + PERIOD_TEXT, page)
            self.assertNotIn("過去 24 時間", page)

    def test_both_api_backends_are_told_the_same_period(self):
        prompts = {}

        def tool_input(candidates):
            return {"topics": [{
                "category": "分類", "title": "見出し",
                "bullets": ["一つ目。", "二つ目。"],
                "source_indexes": list(range(len(candidates)))}]}

        def anthropic_client(*_args, **_kwargs):
            def create(**request):
                prompts["anthropic-compatible"] = (
                    request["messages"][0]["content"])
                return SimpleNamespace(
                    content=[SimpleNamespace(
                        type="tool_use", name="build_report",
                        input=tool_input(WINDOW_URLS))],
                    stop_reason="tool_use", id="m", model="m", usage=None)
            return SimpleNamespace(messages=SimpleNamespace(create=create))

        def openai_client(*_args, **_kwargs):
            def create(**request):
                prompts["openai-compatible"] = (
                    request["messages"][1]["content"])
                call = SimpleNamespace(function=SimpleNamespace(
                    name="build_report",
                    arguments=json.dumps(tool_input(WINDOW_URLS))))
                return SimpleNamespace(
                    choices=[SimpleNamespace(
                        finish_reason="tool_calls",
                        message=SimpleNamespace(tool_calls=[call]))],
                    id="r", model="m", usage=None)
            return SimpleNamespace(
                chat=SimpleNamespace(completions=SimpleNamespace(
                    create=create)))

        environment = {"SUMMARIZER_API_KEY": "test-key",
                       "SUMMARIZER_MODEL": "test-model",
                       "SUMMARIZER_BASE_URL": "https://api.example.test/v1"}
        with mock.patch.object(cli.summarizer, "_build_client",
                               side_effect=anthropic_client), \
                mock.patch.object(cli.openai_compat, "_build_client",
                                  side_effect=openai_client), \
                mock.patch.object(cli.openai_compat, "package_available",
                                  return_value=True):
            for backend in ("anthropic-compatible", "openai-compatible"):
                with self.subTest(backend=backend), \
                        tempfile.TemporaryDirectory() as data_dir:
                    code, _log = self.past_run(data_dir, backend=backend,
                                               environment=environment)
                    self.assertEqual(0, code)
                    stats = load_report(data_dir, PAST_DATE)["stats"]
                    self.assertEqual(PAST_START.isoformat(),
                                     stats["collection_start"])
                    self.assertEqual(PAST_END.isoformat(),
                                     stats["collection_end"])
                    self.assertEqual("test-model", stats["model"])

        for backend, prompt in prompts.items():
            with self.subTest(prompt=backend):
                self.assertIn("以下は" + PERIOD_TEXT + "に公開された", prompt)
                self.assertNotIn("過去", prompt)
        self.assertEqual(2, len(prompts))

    def test_smoke_past_run_view_render_and_an_ordinary_run(self):
        with tempfile.TemporaryDirectory() as data_dir:
            code, _log = self.past_run(data_dir)
            self.assertEqual(0, code)
            directory = report_dir(data_dir, PAST_DATE)
            stored = load_report(data_dir, PAST_DATE)
            with open(os.path.join(directory, "report.json"), "rb") as handle:
                stored_bytes = handle.read()
            topic_images = {name: content for name, content
                            in snapshot(directory).items()
                            if name.startswith("topic-")}
            self.assertEqual(len(stored["topics"]), len(topic_images))
            self.assertEqual(len(stored["topics"]),
                             stored["stats"]["topics"])

            viewer = _load_viewer(data_dir)
            client = viewer.app.test_client()
            self.assertEqual(200, client.get("/reports/" + PAST_DATE)
                             .status_code)
            self.assertEqual(200, client.get(
                "/reports/" + PAST_DATE + "/image").status_code)

            with mock.patch.object(cli.arxiv, "collect") as papers, \
                    mock.patch.object(cli.news_rss, "collect") as news:
                code, _log = self.run_cli(data_dir, ["render", PAST_DATE])
            self.assertEqual(0, code)
            papers.assert_not_called()
            news.assert_not_called()
            after = snapshot(directory)
            self.assertEqual(stored_bytes, after["report.json"])
            for name, content in topic_images.items():
                self.assertEqual(content, after[name])
            with open(os.path.join(directory, "index.html"),
                      encoding="utf-8") as handle:
                self.assertIn(PERIOD_TEXT, handle.read())

            # The ordinary run of the same moment files today's report,
            # with the 24 hours up to the moment it started.
            code, _log = self.run_cli(
                data_dir, ["run", "--summarizer-backend", "plain"])
            self.assertEqual(0, code)
            today = load_report(data_dir, "2026-12-03")["stats"]
            self.assertEqual(utc(2026, 12, 2, 1, 47).isoformat(),
                             today["collection_start"])
            self.assertEqual(E2E_NOW.isoformat(), today["collection_end"])
            self.assertEqual({"https://arxiv.org/abs/late",
                              "https://arxiv.org/abs/window",
                              "https://news.test/next-morning",
                              "https://news.test/at-midnight",
                              "https://news.test/window-noon"},
                             self.cited(data_dir, "2026-12-03"))


class RunSameDateTest(unittest.TestCase):
    """ 'run' filing a date that already holds a complete report. """

    def seed_existing_report(self, data_dir):
        save_report(data_dir, DATE, [make_topic("old")], {"run": "old"})
        # A name the new report's two topics never produce, so its
        # survival can only mean the old report's directory was not
        # replaced as a whole.
        stale_path = os.path.join(report_dir(data_dir, DATE), "topic-9.png")
        with open(stale_path, "wb") as handle:
            handle.write(b"stale image data")
        return stale_path

    def test_a_generation_failure_keeps_the_existing_report(self):
        for target in GENERATION_FAILURE_TARGETS:
            with self.subTest(target=target):
                with tempfile.TemporaryDirectory() as data_dir:
                    self.seed_existing_report(data_dir)
                    config = make_config(data_dir)
                    with mock.patch(target, side_effect=RuntimeError("boom")):
                        with self.assertLogs("ai_digest.cli", "ERROR"):
                            status = run_with_stub_collection(
                                ["run", "--date", DATE, "--no-images"],
                                config)

                    self.assertEqual(1, status)
                    loaded = load_report(data_dir, DATE)
                    self.assertEqual({"run": "old"}, loaded["stats"])
                    self.assertEqual("old", loaded["topics"][0].bullets[0])

    def test_a_publication_failure_keeps_the_existing_report(self):
        with tempfile.TemporaryDirectory() as data_dir:
            self.seed_existing_report(data_dir)
            config = make_config(data_dir)
            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=OSError("simulated disk failure")):
                with self.assertLogs("ai_digest.cli", "ERROR"):
                    status = run_with_stub_collection(
                        ["run", "--date", DATE, "--no-images"], config)

            self.assertEqual(1, status)
            loaded = load_report(data_dir, DATE)
            self.assertEqual({"run": "old"}, loaded["stats"])

    def test_a_credential_in_an_image_credit_keeps_the_existing_report(self):
        secret = "fixture-secret-ABC123"

        def credit(topics, *_args, **_kwargs):
            topics[0].image_credit = "Photo by " + secret

        with tempfile.TemporaryDirectory() as data_dir:
            self.seed_existing_report(data_dir)
            before = snapshot(data_dir)
            config = make_config(data_dir, summarizer_api_key=secret)
            with mock.patch.object(cli, "attach_images",
                                   side_effect=credit) as images, \
                    mock.patch.object(cli, "write_report_json") as write, \
                    mock.patch.object(cli.compose_image,
                                      "compose") as compose, \
                    mock.patch.object(cli.build,
                                      "write_report_html") as html, \
                    self.assertLogs("ai_digest.cli", "ERROR") as logs:
                published = cli.build_and_publish_report(
                    config, DATE, [make_topic("new")], {"run": "new"},
                    scrape=True)

            self.assertFalse(published)
            images.assert_called_once()
            for stub in (write, compose, html):
                stub.assert_not_called()
            self.assertEqual(before, snapshot(data_dir))
            self.assertEqual([DATE], os.listdir(data_dir))
            self.assertFalse(any(secret in line for line in logs.output))

    def test_success_replaces_the_report_and_drops_stale_artifacts(self):
        with tempfile.TemporaryDirectory() as data_dir:
            stale_path = self.seed_existing_report(data_dir)
            config = make_config(data_dir)

            status = run_with_stub_collection(
                ["run", "--date", DATE, "--no-images"], config)

            self.assertEqual(0, status)
            self.assertFalse(os.path.isfile(stale_path))
            loaded = load_report(data_dir, DATE)
            self.assertNotEqual({"run": "old"}, loaded["stats"])
            self.assertEqual([DATE], list_dates(data_dir))
            leftover = [name for name in os.listdir(data_dir)
                       if name.startswith(BACKUP_PREFIX)]
            self.assertEqual([], leftover)


class DemoPublicationTest(unittest.TestCase):
    """ 'demo' follows the same publication contract as 'run'. """

    def demo_config(self, data_dir):
        return make_config(data_dir, max_topics=2)

    def test_a_generation_failure_leaves_no_final_report(self):
        with tempfile.TemporaryDirectory() as data_dir:
            config = self.demo_config(data_dir)
            args = cli.parse_args(["demo", "--date", DATE])
            with mock.patch("cli.compose_image.compose",
                            side_effect=RuntimeError("boom")):
                with self.assertLogs("ai_digest.cli", "ERROR"):
                    status = cli.command_demo(args, config)

            self.assertEqual(1, status)
            self.assertEqual([], list_dates(data_dir))

    def test_a_publication_failure_keeps_the_existing_report(self):
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, DATE, [make_topic("old")], {"run": "old"})
            config = self.demo_config(data_dir)
            args = cli.parse_args(["demo", "--date", DATE])
            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=OSError("simulated disk failure")):
                with self.assertLogs("ai_digest.cli", "ERROR"):
                    status = cli.command_demo(args, config)

            self.assertEqual(1, status)
            loaded = load_report(data_dir, DATE)
            self.assertEqual({"run": "old"}, loaded["stats"])

    def test_success_replaces_an_existing_report(self):
        with tempfile.TemporaryDirectory() as data_dir:
            stale_path = os.path.join(report_dir(data_dir, DATE), "stale.png")
            save_report(data_dir, DATE, [make_topic("old")], {"run": "old"})
            os.makedirs(os.path.dirname(stale_path), exist_ok=True)
            with open(stale_path, "wb") as handle:
                handle.write(b"stale")
            config = self.demo_config(data_dir)
            args = cli.parse_args(["demo", "--date", DATE])

            status = cli.command_demo(args, config)

            self.assertEqual(0, status)
            self.assertFalse(os.path.isfile(stale_path))
            loaded = load_report(data_dir, DATE)
            self.assertNotEqual({"run": "old"}, loaded["stats"])

    def test_an_impossible_sample_date_stops_before_any_report_work(self):
        # '--date' is not given, so command_demo() falls back on the
        # sample's own date, which this custom sample makes impossible.
        sample = {
            "date": "2026-02-31",
            "entries": [{
                "source_type": "paper",
                "title": "A paper",
                "url": "https://example.test/paper",
            }],
            "build_report": {"topics": [{
                "category": "テスト",
                "title": "見出し",
                "bullets": ["箇条書き其の一。", "箇条書き其の二。"],
                "source_indexes": [0],
            }]},
        }
        with tempfile.TemporaryDirectory() as data_dir:
            sample_path = os.path.join(data_dir, "sample.json")
            with open(sample_path, "w", encoding="utf-8") as handle:
                json.dump(sample, handle)
            config = self.demo_config(data_dir)
            args = cli.parse_args(["demo", "--input", sample_path])

            with mock.patch("cli.compose_image.compose") as compose:
                with mock.patch("cli.build.write_report_html") as write_html:
                    with self.assertLogs("ai_digest.cli", "ERROR"):
                        status = cli.command_demo(args, config)

            self.assertEqual(1, status)
            self.assertEqual([], list_dates(data_dir))
            compose.assert_not_called()
            write_html.assert_not_called()


class RenderPublicationTest(unittest.TestCase):
    """ 'render' rebuilding the derived artifacts of a stored report. """

    def seed_existing_report(self, data_dir):
        topic = make_topic("authoritative")
        save_report(data_dir, DATE, [topic], {"lookback_hours": 48})
        image_path = os.path.join(report_dir(data_dir, DATE), "topic-1.png")
        with open(image_path, "wb") as handle:
            handle.write(tiny_png_bytes())
        topic.image = "topic-1.png"
        save_report(data_dir, DATE, [topic], {"lookback_hours": 48})
        return image_path

    def test_a_generation_failure_leaves_the_report_untouched(self):
        with tempfile.TemporaryDirectory() as data_dir:
            image_path = self.seed_existing_report(data_dir)
            before = load_report(data_dir, DATE)
            config = make_config(data_dir)
            args = cli.parse_args(["render", DATE])

            with mock.patch("cli.build.write_report_html",
                            side_effect=RuntimeError("boom")):
                with self.assertLogs("ai_digest.cli", "ERROR"):
                    status = cli.command_render(args, config)

            self.assertEqual(1, status)
            after = load_report(data_dir, DATE)
            self.assertEqual(before["stats"], after["stats"])
            self.assertEqual("authoritative", after["topics"][0].bullets[0])
            with open(image_path, "rb") as handle:
                self.assertEqual(tiny_png_bytes(), handle.read())

    def test_a_publication_failure_rolls_back(self):
        with tempfile.TemporaryDirectory() as data_dir:
            self.seed_existing_report(data_dir)
            before = load_report(data_dir, DATE)
            config = make_config(data_dir)
            args = cli.parse_args(["render", DATE])

            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=OSError("simulated disk failure")):
                with self.assertLogs("ai_digest.cli", "ERROR"):
                    status = cli.command_render(args, config)

            self.assertEqual(1, status)
            after = load_report(data_dir, DATE)
            self.assertEqual(before["stats"], after["stats"])
            self.assertEqual("authoritative", after["topics"][0].bullets[0])

    def test_success_keeps_authoritative_data_and_updates_derived_artifacts(
            self):
        with tempfile.TemporaryDirectory() as data_dir:
            self.seed_existing_report(data_dir)
            before = load_report(data_dir, DATE)
            config = make_config(data_dir)
            args = cli.parse_args(["render", DATE])
            directory = report_dir(data_dir, DATE)
            old_summary = os.path.join(directory, "summary.png")
            if os.path.isfile(old_summary):
                os.remove(old_summary)

            status = cli.command_render(args, config)

            self.assertEqual(0, status)
            after = load_report(data_dir, DATE)
            self.assertEqual(before["stats"], after["stats"])
            self.assertEqual("authoritative", after["topics"][0].bullets[0])
            self.assertTrue(os.path.isfile(old_summary))
            self.assertTrue(os.path.isfile(
                os.path.join(directory, "index.html")))
            with open(os.path.join(directory, "topic-1.png"), "rb") as handle:
                self.assertEqual(tiny_png_bytes(), handle.read())


class StylesheetPublicationTest(unittest.TestCase):
    """ The standalone stylesheet is required by all publication paths. """

    CASES = (("run", False), ("run", True), ("demo", False),
             ("demo", True), ("render", True))
    CSS = b"body { color: #123456; }\n"
    OLD_CSS = b"body { color: #654321; }\n"
    NEIGHBOUR = "2026-08-01"

    def invoke(self, command, data_dir):
        config = make_config(data_dir, max_topics=2)
        with mock.patch.object(cli, "_now", return_value=E2E_NOW):
            if command == "run":
                return run_with_stub_collection(
                    ["run", "--date", DATE, "--no-images"], config)
            if command == "demo":
                return cli.command_demo(
                    cli.parse_args(["demo", "--date", DATE]), config)
            return cli.command_render(cli.parse_args(["render", DATE]),
                                      config)

    def seed(self, directory):
        self.assertEqual(0, self.invoke("demo", directory))
        report = report_dir(directory, DATE)
        with open(os.path.join(report, "style.css"), "wb") as handle:
            handle.write(self.OLD_CSS)
        with open(os.path.join(report, "old-only.txt"), "wb") as handle:
            handle.write(b"previous generation only")
        return report

    def prepare(self, directory, existing, seed):
        data_dir = os.path.join(directory, "archive")
        os.mkdir(data_dir)
        save_report(data_dir, self.NEIGHBOUR, [make_topic("neighbour")], {})
        with open(os.path.join(data_dir, "sentinel.txt"), "wb") as handle:
            handle.write(b"outside the report")
        if existing:
            shutil.copytree(seed, report_dir(data_dir, DATE))
        static_dir = os.path.join(directory, "static")
        os.mkdir(static_dir)
        return data_dir, static_dir

    def test_stylesheet_failure_prevents_publication(self):
        failures = ("missing", "directory", "fifo", "stat", "copy")
        with tempfile.TemporaryDirectory() as seed_dir:
            seed = self.seed(seed_dir)
            for command, existing in self.CASES:
                for failure in failures:
                    with self.subTest(command=command, existing=existing,
                                      failure=failure), \
                            tempfile.TemporaryDirectory() as directory:
                        data_dir, static_dir = self.prepare(
                            directory, existing, seed)
                        stylesheet = os.path.join(static_dir, "style.css")
                        if failure == "directory":
                            os.mkdir(stylesheet)
                        elif failure == "fifo":
                            os.mkfifo(stylesheet)
                        elif failure in ("stat", "copy"):
                            with open(stylesheet, "wb") as handle:
                                handle.write(self.CSS)

                        real_stat = os.stat
                        real_copyfile = shutil.copyfile

                        def check_stat(path, *args, **kwargs):
                            if failure == "stat" and path == stylesheet:
                                raise OSError(errno.EIO,
                                              "fixture stylesheet stat failure",
                                              stylesheet)
                            return real_stat(path, *args, **kwargs)

                        def check_copy(src, dst, *args, **kwargs):
                            if failure == "copy" and src == stylesheet:
                                raise PermissionError(
                                    errno.EACCES,
                                    "fixture stylesheet copy failure", stylesheet)
                            return real_copyfile(src, dst, *args, **kwargs)

                        before = snapshot(data_dir)
                        names = sorted(os.listdir(data_dir))
                        with mock.patch.object(cli.build, "STATIC_DIR",
                                               static_dir), \
                                mock.patch.object(cli.build.os, "stat",
                                                  side_effect=check_stat), \
                                mock.patch.object(cli.build.shutil, "copyfile",
                                                  side_effect=check_copy), \
                                self.assertLogs("ai_digest", "INFO") as logs:
                            status = self.invoke(command, data_dir)

                        self.assertEqual(1, status)
                        log = "\n".join(logs.output)
                        prefix = ("re-rendering the report for" if command ==
                                  "render" else "building the report for")
                        errors = [line for line in logs.output
                                  if line.startswith("ERROR:ai_digest.cli:")]
                        self.assertTrue(any(prefix in line and DATE in line
                                            and stylesheet in line
                                            for line in errors), log)
                        if failure == "stat":
                            self.assertIn("fixture stylesheet stat failure", log)
                        elif failure == "copy":
                            self.assertIn("fixture stylesheet copy failure", log)
                        elif failure in ("directory", "fifo"):
                            self.assertIn("stylesheet is not a regular file", log)
                        self.assertNotIn("rendered report HTML at", log)
                        self.assertEqual(before, snapshot(data_dir))
                        self.assertEqual(names, sorted(os.listdir(data_dir)))
                        self.assertEqual(existing, os.path.isdir(
                            report_dir(data_dir, DATE)))
                        self.assertEqual([DATE, self.NEIGHBOUR] if existing
                                         else [self.NEIGHBOUR],
                                         list_dates(data_dir))

    def test_stylesheet_success_publishes_a_complete_report(self):
        with tempfile.TemporaryDirectory() as seed_dir:
            seed = self.seed(seed_dir)
            for command, existing in self.CASES:
                with self.subTest(command=command, existing=existing), \
                        tempfile.TemporaryDirectory() as directory:
                    data_dir, static_dir = self.prepare(directory, existing,
                                                        seed)
                    with open(os.path.join(static_dir, "style.css"),
                              "wb") as handle:
                        handle.write(self.CSS)
                    before = snapshot(data_dir)
                    names = set(os.listdir(data_dir)) | {DATE}
                    with mock.patch.object(cli.build, "STATIC_DIR", static_dir):
                        status = self.invoke(command, data_dir)

                    self.assertEqual(0, status)
                    self.assertEqual(names, set(os.listdir(data_dir)))
                    self.assertEqual([DATE, self.NEIGHBOUR], list_dates(data_dir))
                    report = report_dir(data_dir, DATE)
                    with open(os.path.join(report, "style.css"), "rb") as handle:
                        self.assertEqual(self.CSS, handle.read())
                    with open(os.path.join(report, "index.html"),
                              encoding="utf-8") as handle:
                        self.assertIn('href="style.css"', handle.read())
                    with Image.open(os.path.join(report, "summary.png")) as image:
                        image.verify()
                    loaded = load_report(data_dir, DATE)
                    self.assertTrue(loaded["topics"])
                    for topic in loaded["topics"]:
                        self.assertTrue(topic.image)
                        self.assertTrue(os.path.isfile(
                            os.path.join(report, topic.image)))
                    after = snapshot(data_dir)
                    prefix = DATE + os.sep
                    self.assertEqual(
                        {k: v for k, v in before.items() if not k.startswith(prefix)},
                        {k: v for k, v in after.items() if not k.startswith(prefix)})
                    self.assertNotIn(os.path.join(DATE, "old-only.txt"), after)
                    if command == "render":
                        for name in ("report.json", *(
                                topic.image for topic in loaded["topics"])):
                            key = os.path.join(DATE, name)
                            self.assertEqual(before[key], after[key])


if __name__ == "__main__":
    unittest.main()
