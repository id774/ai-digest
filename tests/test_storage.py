#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_storage.py: Tests for ai_digest/storage.py
#
#  Description:
#  This test suite covers the persistence of a report and, above all,
#  the validation of the date strings that name its directory. Those
#  strings arrive from URL path segments in the Flask viewer, so a
#  crafted one has to end as a refusal rather than as a path outside
#  DATA_DIR: the cases below pin the refusal of a traversal, of a
#  loosely formatted date and of a trailing newline, and they pin that
#  a lookup answers with None instead of raising, so that the viewer
#  can answer 404 rather than a traceback.
#
#  The round trip cases cover the rest of the module: a report saved and
#  loaded again, and a directory that is not named after a date being
#  passed over when the archive is listed.
#
#  The publication cases cover publication_workspace(), which is what
#  keeps a report from becoming visible under its date directory before
#  it is complete: a staging directory is never listed as a date, a new
#  date only appears once its staging directory is published, a failure
#  before publication leaves no final directory at all, an existing
#  report survives a failure that happens while its replacement is
#  being staged or published, a successful replacement drops whatever
#  artifact only the previous report had, and a publication failure
#  that cannot be rolled back is reported rather than swallowed.
#
#  The storage cases also cover the selection and removal of invalid
#  date directories without reading report.json.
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
#      python -m unittest tests.test_storage
#
#  Test Cases:
#    - Accept a plain YYYY-MM-DD date.
#    - Reject anything that could escape the archive, a trailing newline included.
#    - Refuse a traversal in report_dir() with a ValueError.
#    - Return None from a lookup rather than raising on a crafted date.
#    - Accept a leap day in a leap year, and reject one shape-valid but
#      impossible calendar date after another - a non-leap Feb 29, Feb 31,
#      April 31, month 13, month 0, day 0 - from is_valid_date(),
#      report_dir(), a lookup and list_dates() alike.
#    - Reject a date written with full width or other non-ASCII digits,
#      answer a lookup with None, skip such a directory when listing, and
#      let the viewer answer 404 while an ASCII report is still served.
#    - Refuse a stored report above six topics in load_report() and the
#      viewer, accept six, and keep the file and the listing unchanged.
#    - Read a report nested past the recursion limit, or holding a lone
#      surrogate in a title or in the statistics, as no report in
#      load_report() and the viewer, while another date and /healthz
#      still answer 200.
#    - Serve summary.png with 200 only from its report directory, and answer
#      404 for a missing file, an outside symlink and an invalid date.
#    - Omit a topic image outside its report directory from the viewer
#      page, keeping a local one and the other topics.
#    - Return None for syntactically valid JSON with an invalid structure.
#    - Return None when a stored topic contains an invalid field type.
#      Category, title, and image_credit must be strings.
#      Bullets must be a list of strings.
#      Sources must be a list of dictionaries with string titles and URLs.
#      Image must be a string or null.
#    - Rebuild a topic from a minimal stored dict missing every optional
#      field, relying on Topic.from_dict()'s own defaults.
#    - Return None when the stored date does not match its directory.
#    - Save a report and load it back, listing its date in the archive.
#    - Ignore a directory that is not named after a date.
#    - Never list a staging directory as a report date.
#    - Publish a new date only once its staging directory is complete.
#    - Leave no final directory behind when staging a new date fails.
#    - Leave an existing report untouched when staging its replacement fails.
#    - Replace an existing report as a whole on a successful rerun, dropping
#      the artifact only the previous report had.
#    - Roll an existing report back when publishing its replacement fails.
#    - Report a publication failure whose rollback also fails, keeping the
#      backup rather than discarding it.
#    - Remove the staging directory, on a best effort basis, after a
#      generation failure.
#    - Copy report.json and a referenced topic image into a staging
#      directory, skip an unreferenced stale artifact, and skip a topic
#      image name that is not a bare file name.
#    - Read a recorded collection window at full precision only when its
#      UTC start and end agree with lookback_hours, leaving the
#      statistics unchanged.
#    - Select prunable reports by calendar age, oldest first, skipping
#      what is not a real, readable report, and remove one whole without
#      following links, refusing a link, a mount point told apart by
#      device or inode, a report that is no longer eligible or is missing,
#      and raising for a missing or file archive and for a mount state
#      that cannot be examined.
#    - Refuse same-filesystem bind mounts, nested mounts and mounted files,
#      preserve archive-level mounts and distinguish escaped path components,
#      and raise when the Linux mount table cannot be read or parsed.
#    - Keep reading an unreadable report.json as no report in
#      load_report() and the viewer, while prunable_dates() raises,
#      naming the date.
#    - Keep load_report() reading a missing, non-regular, corrupt,
#      dangling, looping or unstattable report.json as no report, and a
#      regular or linked one as before.
#    - Select only safe non-date directories, refuse unsafe basenames and
#      the filesystem root, and recheck eligibility and mounts before
#      removal.
#    - Refuse unresolved archive paths and bind-mounted roots, and
#      preserve filesystem path resolution for clean.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Standard library only
#
#  Version History:
#  v1.8 2026-12-13
#       Cover corrupt JSON nesting and invalid Unicode in stored reports.
#  v1.7 2026-12-04
#       Cover invalid date directory selection and removal safety.
#  v1.6 2026-12-03
#       Cover stored UTC collection windows and pruning with mount boundaries.
#  v1.5 2026-11-11
#       Keep the absolute-path rejection test artifact inside its own workspace.
#  v1.4 2026-11-07
#       Cover rejection of non-ASCII digit dates, stored reports above six
#       topics, and topic or summary images outside their report directory.
#  v1.3 2026-09-23
#       Cover the whitelist re-render copy and report_local_asset_path()
#       refusing a traversal, an absolute path, or an outside symlink.
#  v1.2 2026-09-12
#       Cover corrupt topic field types in stored report.json.
#  v1.1 2026-09-06
#       Cover publication_workspace(), copy_existing_report(), the failure-atomic publish/replace/rollback
#       semantics they add, and is_valid_date() rejecting an impossible calendar date.
#  v1.0 2026-08-05
#       Initial release.
#
########################################################################

import errno
import io
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest import mock

from ai_digest import Topic
from ai_digest import storage
from ai_digest.storage import (REPORT_FILENAME, ReportPublicationError,
                               copy_existing_report,
                               is_valid_date, list_dates, load_report,
                               publication_workspace, report_dir,
                               report_local_asset_path, save_report,
                               summary_image_path, write_report_json)

TRAVERSAL_DATES = (
    "../../etc",
    "2026-08-02/../..",
    "..%2F..%2Fetc",
    "2026-8-2",
    "20260802",
    "2026-08-02\n",
    "",
)

# Dates with the exact YYYY-MM-DD shape that name no real calendar day.
IMPOSSIBLE_CALENDAR_DATES = (
    "2026-02-29",  # 2026 is not a leap year
    "2026-02-30",
    "2026-02-31",
    "2026-04-31",  # April has 30 days
    "2026-13-01",  # no month 13
    "2026-00-01",  # no month 0
    "2026-01-00",  # no day 0
)


class DateValidationTest(unittest.TestCase):

    def test_accepts_a_plain_date(self):
        self.assertTrue(is_valid_date("2026-08-02"))

    def test_rejects_anything_that_could_escape_the_archive(self):
        for date in TRAVERSAL_DATES:
            with self.subTest(date=date):
                self.assertFalse(is_valid_date(date))

    def test_report_dir_refuses_a_traversal(self):
        for date in TRAVERSAL_DATES:
            with self.subTest(date=date):
                with self.assertRaises(ValueError):
                    report_dir("/tmp/archive", date)

    def test_lookups_return_none_instead_of_raising(self):
        # The viewer passes URL segments straight through. A crafted one
        # has to end as a 404, not as a traceback or a file outside the
        # archive.
        self.assertIsNone(load_report("/tmp/archive", "../../etc"))
        self.assertIsNone(summary_image_path("/tmp/archive", "../../etc"))

    def test_accepts_a_leap_day_in_a_leap_year(self):
        self.assertTrue(is_valid_date("2024-02-29"))

    def test_rejects_a_shape_valid_but_impossible_calendar_date(self):
        for date in IMPOSSIBLE_CALENDAR_DATES:
            with self.subTest(date=date):
                self.assertFalse(is_valid_date(date))

    def test_report_dir_refuses_an_impossible_calendar_date(self):
        for date in IMPOSSIBLE_CALENDAR_DATES:
            with self.subTest(date=date):
                with self.assertRaises(ValueError):
                    report_dir("/tmp/archive", date)

    def test_lookups_return_none_for_an_impossible_calendar_date(self):
        self.assertIsNone(load_report("/tmp/archive", "2026-02-31"))
        self.assertIsNone(summary_image_path("/tmp/archive", "2026-02-31"))


# The first is 2026-11-07 in full width digits, the second in Arabic-Indic.
NON_ASCII_DIGIT_DATES = (
    "\uff12\uff10\uff12\uff16-\uff11\uff11-\uff10\uff17",
    "\u0662\u0660\u0662\u0666-\u0661\u0661-\u0660\u0667",
)


def _load_viewer(directory):
    """ Import app.py with DATA_DIR pointing at directory. """
    import importlib
    import sys

    import config as config_module

    with mock.patch.dict(os.environ, {"DATA_DIR": directory}, clear=True), \
            mock.patch.object(config_module, "load_dotenv", None):
        if "app" in sys.modules:
            return importlib.reload(sys.modules["app"])
        return importlib.import_module("app")


class AsciiDigitDateTest(unittest.TestCase):
    """ Only ASCII digits name a report, wherever the date arrives from. """

    def make_report(self, directory, date):
        os.makedirs(os.path.join(directory, date))
        topic = Topic(category="c", title="t", bullets=["a", "b"],
                      sources=[{"title": "s", "url": "https://x.test/"}])
        write_report_json(os.path.join(directory, date), date, [topic])

    def test_a_non_ascii_digit_date_is_not_valid(self):
        for date in NON_ASCII_DIGIT_DATES:
            with self.subTest(date=date):
                self.assertFalse(is_valid_date(date))
                with self.assertRaises(ValueError):
                    report_dir("/tmp/archive", date)
                self.assertIsNone(load_report("/tmp/archive", date))

    def test_a_leap_day_is_still_valid_in_ascii(self):
        self.assertTrue(is_valid_date("2024-02-29"))
        self.assertFalse(is_valid_date("2026-02-29"))

    def test_listing_skips_a_non_ascii_directory_and_keeps_ascii_ones(self):
        with tempfile.TemporaryDirectory() as directory:
            self.make_report(directory, NON_ASCII_DIGIT_DATES[0])
            self.make_report(directory, "2026-11-06")

            self.assertEqual(["2026-11-06"], list_dates(directory))

    def test_the_viewer_answers_404_for_it_and_serves_an_ascii_report(self):
        with tempfile.TemporaryDirectory() as directory:
            viewer = _load_viewer(directory)
            self.make_report(directory, "2026-11-07")
            client = viewer.app.test_client()

            self.assertEqual(200, client.get("/reports/2026-11-07").status_code)
            for date in NON_ASCII_DIGIT_DATES:
                with self.subTest(date=date):
                    self.assertEqual(
                        404, client.get("/reports/" + date).status_code)
                    self.assertEqual(
                        404, client.get(
                            "/reports/" + date + "/image").status_code)


def corrupt_report_texts(date):
    """
    Return report.json texts that parse as JSON only in theory: one
    nested past the recursion limit, and others whose title, statistics
    value or statistics key holds a lone surrogate written as an ASCII
    escape.
    """
    depth = sys.getrecursionlimit() + 100
    topic = ('{{"category": "c", "title": {0}, "bullets": ["a"], '
             '"sources": [{{"title": "s", "url": "https://x.test/"}}]}}')
    report = '{{"date": "{0}", "topics": [{1}], "stats": {2}}}'
    return {
        "deep nesting": report.format(date, "", "[" * depth + "]" * depth),
        "title": report.format(date, topic.format('"\\ud800"'), "{}"),
        "stats value": report.format(date, "", '{"note": "\\ud800"}'),
        "stats key": report.format(date, "", '{"\\ud800": 1}'),
    }


class ReportBoundaryTest(unittest.TestCase):
    """ Stored topics and images are checked where they are read. """

    DATE = "2026-11-07"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "data")
        self.outside = os.path.join(self.temp.name, "outside.png")
        with open(self.outside, "wb") as handle:
            handle.write(b"OUTSIDE-BYTES")
        self.viewer = _load_viewer(self.data)
        self.client = self.viewer.app.test_client()

    def topics(self, count, image=None):
        return [Topic(category="c", title="見出し{0}".format(i),
                      bullets=["a", "b"],
                      sources=[{"title": "s", "url": "https://x.test/"}],
                      image=image if i == 0 else None)
                for i in range(count)]

    def store(self, topics):
        save_report(self.data, self.DATE, topics, {})
        return report_dir(self.data, self.DATE)

    def symlink(self, name, target=None):
        try:
            os.symlink(target or self.outside,
                       os.path.join(report_dir(self.data, self.DATE), name))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not supported here")

    def test_six_topics_load_and_seven_are_refused(self):
        self.store(self.topics(6))
        self.assertEqual(6, len(load_report(self.data, self.DATE)["topics"]))
        self.assertEqual(200, self.client.get(
            "/reports/" + self.DATE).status_code)

        directory = self.store(self.topics(7))
        path = os.path.join(directory, "report.json")
        with open(path, "rb") as handle:
            before = handle.read()

        with self.assertLogs(storage.logger, "WARNING"):
            self.assertIsNone(load_report(self.data, self.DATE))
        self.assertEqual(404, self.client.get(
            "/reports/" + self.DATE).status_code)
        with open(path, "rb") as handle:
            self.assertEqual(before, handle.read())
        self.assertEqual([self.DATE], list_dates(self.data))

    def test_an_empty_stored_report_still_loads(self):
        self.store([])

        self.assertEqual([], load_report(self.data, self.DATE)["topics"])

    def test_deep_nesting_and_a_lone_surrogate_are_corrupt(self):
        other = "2026-11-06"
        save_report(self.data, other, self.topics(1), {})
        for name, text in corrupt_report_texts(self.DATE).items():
            with self.subTest(case=name):
                path = os.path.join(self.store([]), REPORT_FILENAME)
                with open(path, "w", encoding="ascii") as handle:
                    handle.write(text)

                self.assertIsNone(load_report(self.data, self.DATE))
                self.assertEqual(404, self.client.get(
                    "/reports/" + self.DATE).status_code)
                self.assertEqual(200, self.client.get(
                    "/reports/" + other).status_code)
                self.assertEqual(200, self.client.get("/healthz").status_code)
                with open(path, encoding="ascii") as handle:
                    self.assertEqual(text, handle.read())

    def test_summary_image_is_served_only_from_its_directory(self):
        directory = self.store(self.topics(1))
        url = "/reports/" + self.DATE + "/image"
        self.assertEqual(404, self.client.get(url).status_code)  # missing

        with open(os.path.join(directory, "summary.png"), "wb") as handle:
            handle.write(b"LOCAL-PNG")
        with self.client.get(url) as response:
            self.assertEqual((200, b"LOCAL-PNG"),
                             (response.status_code, response.data))

        os.remove(os.path.join(directory, "summary.png"))
        self.symlink("summary.png")
        response = self.client.get(url)
        self.assertEqual(404, response.status_code)
        self.assertNotIn(b"OUTSIDE-BYTES", response.data)
        self.assertIsNone(summary_image_path(self.data, self.DATE))

    def test_a_symlink_that_stays_inside_the_directory_is_served(self):
        directory = self.store(self.topics(1))
        with open(os.path.join(directory, "real.png"), "wb") as handle:
            handle.write(b"INSIDE")
        self.symlink("summary.png", os.path.join(directory, "real.png"))

        with self.client.get("/reports/" + self.DATE + "/image") as response:
            self.assertEqual((200, b"INSIDE"),
                             (response.status_code, response.data))

    def test_an_invalid_date_has_no_summary_image(self):
        for date in ("2026-02-31", "..", "%2e%2e", NON_ASCII_DIGIT_DATES[0]):
            with self.subTest(date=date):
                self.assertEqual(404, self.client.get(
                    "/reports/" + date + "/image").status_code)

    def test_the_viewer_omits_only_an_unsafe_topic_image(self):
        directory = self.store(self.topics(1, image="topic-1.png"))
        with open(os.path.join(directory, "topic-1.png"), "wb") as handle:
            handle.write(b"LOCAL")
        page = self.client.get("/reports/" + self.DATE).get_data(as_text=True)
        self.assertIn("/assets/topic-1.png", page)

        self.symlink("link.png")
        for bad in ("https://evil.test/x.png", "/etc/passwd", "../x.png",
                    "sub/x.png", "missing.png", "link.png"):
            with self.subTest(image=bad):
                topics = self.topics(2, image=bad)
                topics[1].image = "topic-1.png"
                path = os.path.join(directory, "report.json")
                save_report(self.data, self.DATE, topics, {})
                with open(path, "rb") as handle:
                    before = handle.read()

                page = self.client.get(
                    "/reports/" + self.DATE).get_data(as_text=True)

                self.assertEqual(1, page.count('class="thumb"'))
                self.assertIn("/assets/topic-1.png", page)
                self.assertIn("見出し0", page)
                with open(path, "rb") as handle:
                    self.assertEqual(before, handle.read())


class RoundTripTest(unittest.TestCase):

    def test_returns_none_for_a_report_with_an_invalid_structure(self):
        invalid_payloads = (
            [],
            {"topics": {}},
            {"topics": [None]},
            {"topics": [{"bullets": None}]},
            {"stats": []},
            {"date": None},
        )
        with tempfile.TemporaryDirectory() as data_dir:
            directory = os.path.join(data_dir, "2026-08-02")
            os.makedirs(directory)
            path = os.path.join(directory, "report.json")

            for payload in invalid_payloads:
                with self.subTest(payload=payload):
                    with open(path, "w", encoding="utf-8") as handle:
                        json.dump(payload, handle)
                    self.assertIsNone(load_report(data_dir, "2026-08-02"))

    def test_returns_none_for_stored_topic_field_types_the_renderer_rejects(self):
        invalid_topics = (
            {"category": None},
            {"title": 1},
            {"bullets": "not a list"},
            {"bullets": [1]},
            {"sources": "not a list"},
            {"sources": [1]},
            {"sources": [{"url": 1}]},
            {"image": 1},
            {"image_credit": 1},
        )
        with tempfile.TemporaryDirectory() as data_dir:
            directory = os.path.join(data_dir, "2026-08-02")
            os.makedirs(directory)
            path = os.path.join(directory, "report.json")

            for topic in invalid_topics:
                with self.subTest(topic=topic):
                    payload = {"date": "2026-08-02", "topics": [topic]}
                    with open(path, "w", encoding="utf-8") as handle:
                        json.dump(payload, handle)
                    self.assertIsNone(load_report(data_dir, "2026-08-02"))

    def test_rebuilds_a_topic_missing_every_optional_field(self):
        with tempfile.TemporaryDirectory() as data_dir:
            directory = os.path.join(data_dir, "2026-08-02")
            os.makedirs(directory)
            path = os.path.join(directory, "report.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"date": "2026-08-02", "topics": [{}]}, handle)

            loaded = load_report(data_dir, "2026-08-02")
            self.assertIsNotNone(loaded)
            topic = loaded["topics"][0]
            self.assertEqual("", topic.category)
            self.assertEqual("", topic.title)
            self.assertEqual([], topic.bullets)
            self.assertEqual([], topic.sources)
            self.assertIsNone(topic.image)
            self.assertEqual("", topic.image_credit)

    def test_returns_none_when_stored_date_does_not_match_directory(self):
        with tempfile.TemporaryDirectory() as data_dir:
            directory = os.path.join(data_dir, "2026-08-02")
            os.makedirs(directory)
            path = os.path.join(directory, "report.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"date": "2026-08-03", "topics": []}, handle)

            self.assertIsNone(load_report(data_dir, "2026-08-02"))

    def test_saves_and_loads_a_report(self):
        topic = Topic(category="テスト", title="見出し", bullets=["本文"],
                      sources=[{"title": "出典",
                                "url": "https://example.test/a"}])
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, "2026-08-02", [topic], {"topics": 1})

            loaded = load_report(data_dir, "2026-08-02")
            self.assertEqual("2026-08-02", loaded["date"])
            self.assertEqual("見出し", loaded["topics"][0].title)
            self.assertEqual(["2026-08-02"], list_dates(data_dir))

    def test_ignores_directories_that_are_not_dates(self):
        with tempfile.TemporaryDirectory() as data_dir:
            os.makedirs(os.path.join(data_dir, "scratch"))

            self.assertEqual([], list_dates(data_dir))

    def test_ignores_a_directory_named_after_an_impossible_calendar_date(self):
        with tempfile.TemporaryDirectory() as data_dir:
            directory = os.path.join(data_dir, "2026-02-31")
            os.makedirs(directory)
            path = os.path.join(directory, "report.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"date": "2026-02-31", "topics": []}, handle)

            self.assertEqual([], list_dates(data_dir))


DATE = "2026-08-02"


def make_topic(marker: str = "本文") -> Topic:
    """ Return a minimal topic usable as staged or stored report content. """
    return Topic(category="テスト", title="見出し", bullets=[marker],
                sources=[{"title": "出典", "url": "https://example.test/a"}])


class PublicationWorkspaceTest(unittest.TestCase):
    """ publication_workspace() and the publish it performs on success. """

    def test_staging_directory_is_never_listed_as_a_date(self):
        with tempfile.TemporaryDirectory() as data_dir:
            with publication_workspace(data_dir, DATE) as staging_dir:
                self.assertFalse(
                    is_valid_date(os.path.basename(staging_dir)))
                write_report_json(staging_dir, DATE, [make_topic()])
                self.assertEqual([], list_dates(data_dir))

    def test_publishes_a_new_date_only_once_complete(self):
        with tempfile.TemporaryDirectory() as data_dir:
            with publication_workspace(data_dir, DATE) as staging_dir:
                self.assertFalse(os.path.isdir(report_dir(data_dir, DATE)))
                write_report_json(staging_dir, DATE, [make_topic()])

            self.assertEqual([DATE], list_dates(data_dir))
            loaded = load_report(data_dir, DATE)
            self.assertEqual("見出し", loaded["topics"][0].title)

    def test_new_date_failure_leaves_no_final_directory(self):
        with tempfile.TemporaryDirectory() as data_dir:
            with self.assertRaises(RuntimeError):
                with publication_workspace(data_dir, DATE) as staging_dir:
                    write_report_json(staging_dir, DATE, [make_topic()])
                    raise RuntimeError("generation failed")

            self.assertFalse(os.path.isdir(report_dir(data_dir, DATE)))
            self.assertEqual([], list_dates(data_dir))

    def test_staging_is_removed_on_a_best_effort_basis_after_failure(self):
        with tempfile.TemporaryDirectory() as data_dir:
            captured = {}
            with self.assertRaises(RuntimeError):
                with publication_workspace(data_dir, DATE) as staging_dir:
                    captured["staging_dir"] = staging_dir
                    raise RuntimeError("generation failed")

            self.assertFalse(os.path.exists(captured["staging_dir"]))
            # Nothing but the archive root itself remains.
            self.assertEqual([], os.listdir(data_dir))

    def test_new_date_publication_failure_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as data_dir:
            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=OSError("simulated disk failure")):
                with self.assertRaises(ReportPublicationError):
                    with publication_workspace(data_dir, DATE) as staging_dir:
                        write_report_json(staging_dir, DATE, [make_topic()])

            self.assertFalse(os.path.isdir(report_dir(data_dir, DATE)))
            self.assertEqual([], list_dates(data_dir))
            self.assertEqual([], os.listdir(data_dir))

    def test_existing_report_survives_a_staging_failure(self):
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, DATE, [make_topic("old")], {"run": 1})
            before = load_report(data_dir, DATE)

            with self.assertRaises(RuntimeError):
                with publication_workspace(data_dir, DATE) as staging_dir:
                    write_report_json(staging_dir, DATE, [make_topic("new")],
                                      {"run": 2})
                    raise RuntimeError("generation failed")

            after = load_report(data_dir, DATE)
            self.assertEqual(before["stats"], after["stats"])
            self.assertEqual("old", after["topics"][0].bullets[0])

    def test_successful_replacement_drops_stale_old_artifacts(self):
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, DATE, [make_topic("old")], {"run": 1})
            stale_path = os.path.join(report_dir(data_dir, DATE),
                                      "topic-1.png")
            with open(stale_path, "wb") as handle:
                handle.write(b"stale image data")

            with publication_workspace(data_dir, DATE) as staging_dir:
                write_report_json(staging_dir, DATE, [make_topic("new")],
                                  {"run": 2})

            self.assertFalse(os.path.isfile(stale_path))
            loaded = load_report(data_dir, DATE)
            self.assertEqual({"run": 2}, loaded["stats"])
            self.assertEqual("new", loaded["topics"][0].bullets[0])
            self.assertEqual([DATE], list_dates(data_dir))

    def test_rolls_back_when_publishing_a_replacement_fails(self):
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, DATE, [make_topic("old")], {"run": 1})
            before = load_report(data_dir, DATE)

            original_rename = os.rename
            calls = []

            def flaky_rename(src, dst):
                calls.append((src, dst))
                # The first rename moves the existing report aside. The
                # second, moving the new one into place, is the one that
                # fails here so the rollback path is exercised.
                if len(calls) == 2:
                    raise OSError("simulated disk failure")
                return original_rename(src, dst)

            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=flaky_rename):
                with self.assertRaises(ReportPublicationError):
                    with publication_workspace(data_dir, DATE) as staging_dir:
                        write_report_json(staging_dir, DATE,
                                          [make_topic("new")], {"run": 2})

            after = load_report(data_dir, DATE)
            self.assertEqual(before["stats"], after["stats"])
            self.assertEqual("old", after["topics"][0].bullets[0])
            self.assertEqual([DATE], list_dates(data_dir))
            # The rollback succeeded, so no backup directory is left behind.
            leftover = [name for name in os.listdir(data_dir)
                       if name.startswith(storage.BACKUP_PREFIX)]
            self.assertEqual([], leftover)

    def test_a_rollback_failure_is_reported_and_the_backup_is_kept(self):
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, DATE, [make_topic("old")], {"run": 1})

            original_rename = os.rename
            calls = []

            def always_flaky_rename(src, dst):
                calls.append((src, dst))
                if len(calls) == 1:
                    # Move the existing report aside, as usual.
                    return original_rename(src, dst)
                # Both putting the new report in place and rolling the
                # old one back fail, so neither tree ends up named DATE.
                raise OSError("simulated disk failure")

            with mock.patch("ai_digest.storage.os.rename",
                            side_effect=always_flaky_rename):
                with self.assertRaises(ReportPublicationError):
                    with publication_workspace(data_dir, DATE) as staging_dir:
                        write_report_json(staging_dir, DATE,
                                          [make_topic("new")], {"run": 2})

            # A rollback failure must not be mistaken for success: the
            # previous report is not silently back in place...
            self.assertFalse(os.path.isdir(report_dir(data_dir, DATE)))
            # ...and its backup copy is kept rather than discarded, so
            # the evidence needed to recover it by hand still exists.
            backups = [name for name in os.listdir(data_dir)
                      if name.startswith(storage.BACKUP_PREFIX)]
            self.assertEqual(1, len(backups))


class CopyExistingReportTest(unittest.TestCase):
    """
    Only report.json and the files its topics reference are copied, so a
    stale artifact left over from before a fix does not survive into a
    rebuilt report.
    """

    def test_copies_report_json_and_a_referenced_topic_image(self):
        with tempfile.TemporaryDirectory() as data_dir:
            topic = replace(make_topic(), image="topic-1.png")
            save_report(data_dir, DATE, [topic], {"run": 1})
            source_dir = report_dir(data_dir, DATE)
            with open(os.path.join(source_dir, "topic-1.png"), "wb") as handle:
                handle.write(b"illustration bytes")

            with tempfile.TemporaryDirectory() as staging_dir:
                copy_existing_report(data_dir, DATE, staging_dir)

                self.assertTrue(os.path.isfile(
                    os.path.join(staging_dir, "report.json")))
                with open(os.path.join(staging_dir, "topic-1.png"), "rb") as h:
                    self.assertEqual(b"illustration bytes", h.read())
                # The source tree is untouched by the copy.
                self.assertTrue(os.path.isfile(
                    os.path.join(source_dir, "topic-1.png")))

    def test_does_not_copy_an_unreferenced_stale_artifact(self):
        with tempfile.TemporaryDirectory() as data_dir:
            save_report(data_dir, DATE, [make_topic()], {"run": 1})
            source_dir = report_dir(data_dir, DATE)
            for name in ("summary.png", "index.html", "style.css",
                        "leftover.png"):
                with open(os.path.join(source_dir, name), "wb") as handle:
                    handle.write(b"stale")

            with tempfile.TemporaryDirectory() as staging_dir:
                copy_existing_report(data_dir, DATE, staging_dir)

                for name in ("summary.png", "index.html", "style.css",
                            "leftover.png"):
                    self.assertFalse(os.path.exists(
                        os.path.join(staging_dir, name)))

    def test_skips_an_image_name_that_is_not_a_bare_file_name(self):
        with tempfile.TemporaryDirectory() as data_dir:
            topic = replace(make_topic(), image="../../etc/passwd")
            save_report(data_dir, DATE, [topic], {"run": 1})

            with tempfile.TemporaryDirectory() as staging_dir:
                copy_existing_report(data_dir, DATE, staging_dir)

                self.assertEqual(["report.json"], os.listdir(staging_dir))


class ReportLocalAssetPathTest(unittest.TestCase):
    """
    report_local_asset_path() is the one place every consumer of a
    stored topic image - the summary renderer, the re-render staging
    copy, and the viewer asset route - resolves it through, so a name
    escaping the report directory, by any of those routes, is refused
    the same way here.
    """

    def test_accepts_a_bare_file_directly_inside_the_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "topic-1.png")
            with open(path, "wb") as handle:
                handle.write(b"x")

            self.assertEqual(
                path, report_local_asset_path(directory, "topic-1.png"))

    def test_rejects_a_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(
                report_local_asset_path(directory, "missing.png"))

    def test_rejects_a_blank_name(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(report_local_asset_path(directory, ""))

    def test_rejects_a_path_traversal_escape(self):
        with tempfile.TemporaryDirectory() as parent:
            directory = os.path.join(parent, "2026-08-04")
            os.makedirs(directory)
            outside = os.path.join(parent, "secret.png")
            with open(outside, "wb") as handle:
                handle.write(b"x")

            self.assertIsNone(report_local_asset_path(
                directory, "../secret.png"))

    def test_rejects_an_absolute_path(self):
        with tempfile.TemporaryDirectory() as workspace:
            directory = os.path.join(workspace, "report")
            os.makedirs(directory)
            outside = os.path.join(workspace, "secret.png")
            with open(outside, "wb") as handle:
                handle.write(b"x")

            self.assertIsNone(report_local_asset_path(
                directory, os.path.abspath(outside)))

    def test_rejects_a_name_with_an_embedded_separator(self):
        with tempfile.TemporaryDirectory() as directory:
            subdirectory = os.path.join(directory, "sub")
            os.makedirs(subdirectory)
            with open(os.path.join(subdirectory, "x.png"), "wb") as handle:
                handle.write(b"x")

            self.assertIsNone(report_local_asset_path(
                directory, "sub/x.png"))

    def test_rejects_a_symlink_resolving_outside_the_directory(self):
        if not hasattr(os, "symlink"):
            self.skipTest("platform has no symlink support")
        with tempfile.TemporaryDirectory() as parent:
            directory = os.path.join(parent, "2026-08-04")
            os.makedirs(directory)
            outside = os.path.join(parent, "secret.png")
            with open(outside, "wb") as handle:
                handle.write(b"x")
            link = os.path.join(directory, "topic-1.png")
            try:
                os.symlink(outside, link)
            except OSError:
                self.skipTest("cannot create symlinks in this environment")

            self.assertIsNone(
                report_local_asset_path(directory, "topic-1.png"))

    def test_accepts_a_symlink_resolving_inside_the_directory(self):
        if not hasattr(os, "symlink"):
            self.skipTest("platform has no symlink support")
        with tempfile.TemporaryDirectory() as directory:
            target = os.path.join(directory, "real.png")
            with open(target, "wb") as handle:
                handle.write(b"x")
            link = os.path.join(directory, "topic-1.png")
            try:
                os.symlink(target, link)
            except OSError:
                self.skipTest("cannot create symlinks in this environment")

            self.assertEqual(
                link, report_local_asset_path(directory, "topic-1.png"))


class StoredCollectionWindowTest(unittest.TestCase):
    """
    stored_collection_window() vouches for a recorded start and end only
    when both are UTC datetimes lying lookback_hours apart.
    """

    STATS = {"model": "plain", "lookback_hours": 24,
             "collection_start": "2026-12-02T01:47:00.123456+00:00",
             "collection_end": "2026-12-03T01:47:00.123456+00:00"}

    def test_reads_a_consistent_window_at_full_precision(self):
        start, end = storage.stored_collection_window(dict(self.STATS))

        self.assertEqual(123456, start.microsecond)
        self.assertEqual(self.STATS["collection_end"], end.isoformat())

    def test_refuses_anything_it_cannot_vouch_for(self):
        for name, change in (
                ("demo", {"model": "demo"}),
                ("bool length", {"lookback_hours": True}),
                ("zero length", {"lookback_hours": 0}),
                ("huge length", {"lookback_hours": 10 ** 100}),
                ("another length", {"lookback_hours": 23}),
                ("number", {"collection_start": 1}),
                ("local offset", {
                    "collection_start": "2026-12-02T10:47:00.123456+09:00",
                    "collection_end": "2026-12-03T10:47:00.123456+09:00"}),
                ("text", {"collection_end": "tomorrow"})):
            with self.subTest(case=name):
                stats = dict(self.STATS, **change)
                kept = dict(stats)
                self.assertIsNone(storage.stored_collection_window(stats))
                self.assertEqual(kept, stats)
        self.assertIsNone(storage.stored_collection_window({}))


class PruneStorageTest(unittest.TestCase):
    """
    prunable_dates() returns only real, readable reports at least
    keep_days old, oldest first, and remove_report() removes one whole
    directory without following a link, refusing anything else.
    """

    TODAY = datetime(2026, 12, 2).date()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "data")
        self.outside = os.path.join(self.temp.name, "outside")
        os.makedirs(self.outside)
        self.sentinel = os.path.join(self.outside, "sentinel.txt")
        with open(self.sentinel, "wb") as handle:
            handle.write(b"keep")

    def store(self, day):
        topic = Topic(category="c", title="t", bullets=["a", "b"],
                      sources=[{"title": "s", "url": "https://x.test/"}])
        return os.path.dirname(save_report(self.data, day, [topic], {}))

    def test_selects_by_calendar_age_oldest_first(self):
        for day in ("2026-12-03", "2026-09-04", "2026-09-02", "2026-09-03"):
            self.store(day)

        self.assertEqual(["2026-09-02", "2026-09-03"],
                         storage.prunable_dates(self.data, self.TODAY, 90))
        self.assertEqual(["2026-09-02", "2026-09-03", "2026-09-04"],
                         storage.prunable_dates(self.data, self.TODAY, 1))
        self.assertEqual([], storage.prunable_dates(self.data, self.TODAY,
                                                    10 ** 100))

    def test_skips_what_is_not_a_report(self):
        self.store("2026-01-01")
        os.makedirs(os.path.join(self.data, "2026-01-02"))
        with open(os.path.join(self.data, "2026-01-03"), "wb") as handle:
            handle.write(b"file")
        os.makedirs(os.path.join(self.data, "2026-01-04"))
        with open(os.path.join(self.data, "2026-01-04", REPORT_FILENAME),
                  "w", encoding="utf-8") as handle:
            handle.write("{")
        os.symlink(self.store("2026-01-05"),
                   os.path.join(self.data, "2026-01-06"))
        os.makedirs(os.path.join(self.data, "2026-01-07"))
        os.symlink(os.path.join(self.data, "2026-01-05", REPORT_FILENAME),
                   os.path.join(self.data, "2026-01-07", REPORT_FILENAME))
        os.makedirs(os.path.join(self.data, ".ai-digest-staging-x"))

        self.assertEqual(["2026-01-01", "2026-01-05"],
                         storage.prunable_dates(self.data, self.TODAY, 90))

    def test_removes_a_report_without_following_its_links(self):
        directory = self.store("2026-01-01")
        os.symlink(self.sentinel, os.path.join(directory, "link.png"))
        os.symlink(self.outside, os.path.join(directory, "linkdir"))

        storage.remove_report(self.data, "2026-01-01")

        self.assertFalse(os.path.lexists(directory))
        with open(self.sentinel, "rb") as handle:
            self.assertEqual(b"keep", handle.read())

    def test_refuses_what_no_longer_reads_as_a_report(self):
        target = self.store("2026-01-05")
        os.symlink(target, os.path.join(self.data, "2026-01-06"))
        broken = self.store("2026-01-08")
        with open(os.path.join(broken, REPORT_FILENAME), "w",
                  encoding="utf-8") as handle:
            handle.write("{")
        for day in ("2026-01-06", "2026-01-08", "2026-01-09", "../outside"):
            with self.subTest(day=day):
                with self.assertRaises(RuntimeError):
                    storage.remove_report(self.data, day)
        self.assertTrue(os.path.isdir(target))
        self.assertTrue(os.path.islink(os.path.join(self.data, "2026-01-06")))
        self.assertTrue(os.path.isdir(broken))
        self.assertTrue(os.path.isfile(self.sentinel))

    def test_refuses_a_mount_point(self):
        # Nothing is mounted: lstat() reports the date directory on
        # another device than the archive, or with the archive's inode,
        # which is what tells a mount point apart.
        directory = os.path.realpath(self.store("2026-01-01"))
        root = os.path.realpath(self.data)
        real_lstat = os.lstat
        for field in (2, 1):
            def fake_lstat(path, *args, field=field, **kwargs):
                result = real_lstat(path, *args, **kwargs)
                if os.fspath(path) != directory:
                    return result
                fields = list(result[:10])
                parent = real_lstat(root)
                fields[field] = (parent.st_dev + 1 if field == 2
                                 else parent.st_ino)
                return os.stat_result(fields)
            with self.subTest(field=field), \
                    mock.patch.object(storage.os, "lstat",
                                      side_effect=fake_lstat):
                self.assertEqual([], storage.prunable_dates(
                    self.data, self.TODAY, 90))
                with self.assertRaises(RuntimeError):
                    storage.remove_report(self.data, "2026-01-01")
            self.assertTrue(os.path.isdir(directory))
        self.assertEqual(["2026-01-01"], storage.prunable_dates(
            self.data, self.TODAY, 90))

    @staticmethod
    def mount_record(path):
        """ Encode a target in a Linux mountinfo record. """
        target = os.fsencode(path)
        for character, escape in ((b"\\", rb"\134"), (b" ", rb"\040"),
                                  (b"\t", rb"\011"), (b"\n", rb"\012")):
            target = target.replace(character, escape)
        return b"37 36 8:1 / " + target + b" rw shared:1 - ext4 /dev/data rw\n"

    def mount_table(self, *paths):
        """ Replace only the mountinfo file with the given records. """
        table = b"36 25 8:1 / / rw - ext4 /dev/test rw\n"
        return self.mountinfo_file(table + b"".join(self.mount_record(path)
                                                   for path in paths))

    @staticmethod
    def mountinfo_file(data, read_error=False):
        """ Patch the binary mount table open or read, leaving reports real. """
        real_open = open

        def fake_open(path, *args, **kwargs):
            if path != "/proc/self/mountinfo":
                return real_open(path, *args, **kwargs)
            if read_error:
                handle = io.BytesIO()
                handle.read = mock.Mock(side_effect=data)
                return handle
            if isinstance(data, OSError):
                raise data
            return io.BytesIO(data)

        return mock.patch.object(storage, "open", create=True,
                                 side_effect=fake_open)

    def test_refuses_a_same_device_bind_mount(self):
        day = "2026-01-01"
        directory = Path(self.store(day)).resolve()
        parent = os.lstat(directory.parent)
        entry = os.lstat(directory)
        self.assertEqual(parent.st_dev, entry.st_dev)
        self.assertNotEqual(parent.st_ino, entry.st_ino)
        report = directory / REPORT_FILENAME
        before = report.read_bytes()
        sentinel = Path(self.sentinel).read_bytes()

        with self.mount_table(directory), \
                mock.patch.object(storage.shutil, "rmtree") as rmtree:
            self.assertEqual([], storage.prunable_dates(
                self.data, self.TODAY, 90))
            with self.assertRaisesRegex(RuntimeError, day):
                storage.remove_report(self.data, day)
            rmtree.assert_not_called()

        self.assertEqual(before, report.read_bytes())
        self.assertEqual(sentinel, Path(self.sentinel).read_bytes())

    def test_refuses_mounts_below_a_report(self):
        day = "2026-01-01"
        directory = Path(self.store(day)).resolve()
        deep = directory / "nested" / "deep"
        deep.mkdir(parents=True)
        asset = deep.parent / "asset"
        asset.write_bytes(b"asset")
        marker = deep / "sentinel"
        marker.write_bytes(b"keep inside")
        report = directory / REPORT_FILENAME
        files = (asset, marker, report, Path(self.sentinel))
        before = [path.read_bytes() for path in files]

        for target in (deep, asset, report):
            with self.subTest(target=target), self.mount_table(target), \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                self.assertEqual([], storage.prunable_dates(
                    self.data, self.TODAY, 90))
                with self.assertRaisesRegex(RuntimeError, day):
                    storage.remove_report(self.data, day)
                rmtree.assert_not_called()
                self.assertEqual(before, [path.read_bytes() for path in files])

    def test_mount_paths_use_components_and_kernel_escapes(self):
        day = "2026-01-01"
        self.data = os.path.join(self.data, "archive space\tline\n\\雪\\040")
        directory = Path(self.store(day)).resolve()
        nested = directory / "nested"
        nested.mkdir()
        neighbor = directory.with_name(day + "-neighbor")
        neighbor.mkdir()
        sentinel = Path(self.sentinel).read_bytes()

        with self.mount_table(nested, neighbor):
            self.assertEqual([], storage.prunable_dates(
                self.data, self.TODAY, 90))
        with self.mount_table(neighbor):
            self.assertEqual([day], storage.prunable_dates(
                self.data, self.TODAY, 90))
        with self.mount_table(directory.parent, directory.parent.parent):
            self.assertEqual([day], storage.prunable_dates(
                self.data, self.TODAY, 90))
            storage.remove_report(self.data, day)

        self.assertFalse(directory.exists())
        self.assertTrue(neighbor.is_dir())
        self.assertEqual(sentinel, Path(self.sentinel).read_bytes())

    def test_accepts_namespace_mount_roots(self):
        day = "2026-01-01"
        directory = Path(self.store(day)).resolve()
        report = directory / REPORT_FILENAME
        before = report.read_bytes()
        sentinel = Path(self.sentinel).read_bytes()
        table = b"36 25 8:1 / / rw - ext4 /dev/test rw\n"

        for root in (b"mnt:[4026532364]", b"net:[4026532365]",
                     b"user:[4026532366]"):
            for target in (self.sentinel, report, "relative"):
                record = self.mount_record(target)
                record = record.replace(b"8:1 / ", b"0:4 " + root + b" ", 1)
                record = record.replace(b"- ext4 /dev/data", b"- nsfs nsfs")
                with self.subTest(root=root, target=target), \
                        self.mountinfo_file(table + record), \
                        mock.patch.object(storage.shutil, "rmtree") as rmtree:
                    if target == "relative":
                        with self.assertRaisesRegex(OSError, day + ".*mountinfo"):
                            storage.prunable_dates(self.data, self.TODAY, 90)
                        with self.assertRaisesRegex(OSError, day + ".*mountinfo"):
                            storage.remove_report(self.data, day)
                    elif target == report:
                        self.assertEqual([], storage.prunable_dates(
                            self.data, self.TODAY, 90))
                        with self.assertRaisesRegex(RuntimeError, day):
                            storage.remove_report(self.data, day)
                    else:
                        self.assertEqual([day], storage.prunable_dates(
                            self.data, self.TODAY, 90))
                    rmtree.assert_not_called()
                    self.assertEqual(before, report.read_bytes())
                    self.assertEqual(sentinel, Path(self.sentinel).read_bytes())

    def test_accepts_empty_mount_source(self):
        day = "2026-01-01"
        directory = Path(self.store(day)).resolve()
        report = directory / REPORT_FILENAME
        before = report.read_bytes()
        sentinel = Path(self.sentinel).read_bytes()
        table = b"36 25 8:1 / / rw - ext4 /dev/test rw\n"

        for target, expected in ((self.sentinel, [day]), (directory, []),
                                 (report, [])):
            record = self.mount_record(target).replace(b"- ext4 /dev/data rw",
                                                       b"- tmpfs  rw")
            with self.subTest(target=target), \
                    self.mountinfo_file(table + record), \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                self.assertEqual(expected, storage.prunable_dates(
                    self.data, self.TODAY, 90))
                if not expected:
                    with self.assertRaisesRegex(RuntimeError, day):
                        storage.remove_report(self.data, day)
                rmtree.assert_not_called()
                self.assertEqual(before, report.read_bytes())
                self.assertEqual(sentinel, Path(self.sentinel).read_bytes())

        record = self.mount_record(report).replace(b"- ext4 /dev/data rw",
                                                   b"- tmpfs  rw")
        failures = (
            ("missing source", record.replace(b"- tmpfs  rw", b"- tmpfs rw")),
            ("empty filesystem type", record.replace(b"- tmpfs  rw",
                                                      b"-  source rw")),
            ("empty superblock options", record.replace(b"- tmpfs  rw",
                                                         b"- tmpfs source ")),
            ("empty mount options", record.replace(b" rw shared:1 - ", b"  - ")),
        )
        for label, malformed in failures:
            with self.subTest(failure=label), \
                    self.mountinfo_file(table + malformed), \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                with self.assertRaisesRegex(OSError, day + ".*mountinfo"):
                    storage.prunable_dates(self.data, self.TODAY, 90)
                with self.assertRaisesRegex(OSError, day + ".*mountinfo"):
                    storage.remove_report(self.data, day)
                rmtree.assert_not_called()
                self.assertEqual(before, report.read_bytes())
                self.assertEqual(sentinel, Path(self.sentinel).read_bytes())

    def test_mountinfo_errors_are_not_absent_reports(self):
        day = "2026-01-01"
        report = Path(self.store(day)) / REPORT_FILENAME
        before = report.read_bytes()
        sentinel = Path(self.sentinel).read_bytes()
        record = b"36 25 8:1 / / rw - ext4 /dev/test rw\n"
        failures = (
            ("missing on open", FileNotFoundError(errno.ENOENT, "missing")),
            ("denied on open", PermissionError(errno.EACCES, "denied")),
            ("I/O on open", OSError(errno.EIO, "I/O error")),
            ("empty", b""),
            ("no final newline", record[:-1]),
            ("no separator", record.replace(b" - ", b" ")),
            ("missing field", record.replace(b" /dev/test", b"")),
            ("relative target", record.replace(b" / / ", b" / relative ")),
            ("unknown escape", record.replace(b" / / ", rb" / /\077 ")),
        )
        checks = [(label, self.mountinfo_file(data)) for label, data in failures]
        checks.extend((label.replace("open", "read"),
                       self.mountinfo_file(error, read_error=True))
                      for label, error in failures[:3])
        for label, mountinfo in checks:
            with self.subTest(failure=label), mountinfo, \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                with self.assertRaisesRegex(OSError, day + ".*mountinfo"):
                    storage.prunable_dates(self.data, self.TODAY, 90)
                with self.assertRaisesRegex(OSError, day + ".*mountinfo"):
                    storage.remove_report(self.data, day)
                rmtree.assert_not_called()
                self.assertEqual(before, report.read_bytes())
                self.assertEqual(sentinel, Path(self.sentinel).read_bytes())

    def test_an_unknown_mount_state_raises(self):
        self.store("2026-01-01")
        root = os.path.realpath(self.data)
        directory = os.path.join(root, "2026-01-01")
        real_lstat = os.lstat
        seen = []

        def fake_lstat(path, *args, **kwargs):
            path_text = os.fspath(path)
            if path_text == directory:
                seen.append(path_text)
            elif path_text == root and seen:
                raise OSError(5, "Input/output error")
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(storage.os, "lstat", side_effect=fake_lstat):
            with self.assertRaisesRegex(OSError, "2026-01-01.*Input/output"):
                storage.prunable_dates(self.data, self.TODAY, 90)
        self.assertTrue(os.path.isdir(directory))

    def test_load_report_still_reads_an_unreadable_report_as_none(self):
        directory = self.store("2026-01-01")
        path = os.path.join(directory, REPORT_FILENAME)
        real_open = open

        class Unreadable:
            def __enter__(self):
                return self

            def __exit__(self, *_exception):
                return False

            def read(self, *_args):
                raise OSError("read failure")

        def failing(kind):
            def fake_open(name, *args, **kwargs):
                if name == path:
                    if kind == "open":
                        raise PermissionError("denied")
                    return Unreadable()
                return real_open(name, *args, **kwargs)
            return fake_open

        viewer = _load_viewer(self.data)
        client = viewer.app.test_client()
        for kind in ("open", "read"):
            with self.subTest(kind=kind), \
                    mock.patch.object(storage, "open", create=True,
                                      side_effect=failing(kind)):
                self.assertIsNone(load_report(self.data, "2026-01-01"))
                self.assertEqual(
                    404, client.get("/reports/2026-01-01").status_code)
                with self.assertRaisesRegex(OSError, "2026-01-01"):
                    storage.prunable_dates(self.data, self.TODAY, 90)
        self.assertIsNotNone(load_report(self.data, "2026-01-01"))
        self.assertEqual(200, client.get("/reports/2026-01-01").status_code)

    def test_load_report_keeps_its_contract_for_every_kind_of_file(self):
        good = self.store("2026-01-01")
        good_json = os.path.join(good, REPORT_FILENAME)
        os.makedirs(os.path.join(self.data, "2026-01-02", REPORT_FILENAME))
        os.makedirs(os.path.join(self.data, "2026-01-03"))
        with open(os.path.join(self.data, "2026-01-03", REPORT_FILENAME),
                  "w", encoding="utf-8") as handle:
            handle.write("{")
        os.makedirs(os.path.join(self.data, "2026-01-04"))
        linked = self.store("2026-01-05")
        os.rename(os.path.join(linked, REPORT_FILENAME),
                  os.path.join(self.outside, REPORT_FILENAME))
        os.symlink(os.path.join(self.outside, REPORT_FILENAME),
                   os.path.join(linked, REPORT_FILENAME))
        os.makedirs(os.path.join(self.data, "2026-01-06"))
        os.symlink(os.path.join(self.temp.name, "nowhere"),
                   os.path.join(self.data, "2026-01-06", REPORT_FILENAME))
        os.makedirs(os.path.join(self.data, "2026-01-07"))
        loop = os.path.join(self.data, "2026-01-07", REPORT_FILENAME)
        os.symlink(loop, loop)

        self.assertIsNotNone(load_report(self.data, "2026-01-01"))
        for day in ("2026-01-02", "2026-01-03", "2026-01-04", "2026-01-06",
                    "2026-01-07", "2026-01-08"):
            with self.subTest(day=day):
                self.assertIsNone(load_report(self.data, day))
        # A linked report.json is read through the link, as it was
        # before. Only prune refuses it, by lstat().
        self.assertIsNotNone(load_report(self.data, "2026-01-05"))
        self.assertNotIn("2026-01-05", storage.prunable_dates(
            self.data, self.TODAY, 90))
        real_stat = os.stat
        for error in (OSError(5, "Input/output error"),
                      PermissionError(13, "Permission denied")):
            def fake_stat(path, *args, error=error, **kwargs):
                if os.fspath(path) == good_json:
                    raise error
                return real_stat(path, *args, **kwargs)
            with self.subTest(error=error), \
                    mock.patch.object(storage.os, "stat",
                                      side_effect=fake_stat):
                self.assertIsNone(load_report(self.data, "2026-01-01"))
        self.assertIsNotNone(load_report(self.data, "2026-01-01"))

    def test_a_missing_or_file_archive_raises(self):
        afile = os.path.join(self.temp.name, "afile")
        with open(afile, "wb") as handle:
            handle.write(b"x")
        for path in (os.path.join(self.temp.name, "missing"), afile):
            with self.subTest(path=path):
                with self.assertRaises(OSError):
                    storage.prunable_dates(path, self.TODAY, 90)

    def directories(self, *names):
        """ Create real directories directly under the archive. """
        for name in names:
            os.makedirs(os.path.join(self.data, name))

    def test_invalid_date_directory_selection(self):
        invalid = ("2026-02-29", "2026-02-31", "2026-13-01", "2026-9-1",
                   "0000-01-01", "20261204", "unknown", "backup", "work",
                   "\uff12\uff10\uff12\uff16-\uff11\uff12-\uff10\uff14")
        self.directories(*invalid)
        self.store("2026-12-04")
        os.makedirs(os.path.join(self.data, "2026-09-01"))
        # Verify selection independently of mtime and report.json.
        os.utime(os.path.join(self.data, "unknown"), (0, 0))
        with open(os.path.join(self.data, "backup", REPORT_FILENAME), "w",
                  encoding="utf-8") as handle:
            handle.write("{")
        self.store("2026-01-01")
        os.rename(os.path.join(self.data, "2026-01-01"),
                  os.path.join(self.data, "work-copy"))
        expected = sorted(invalid + ("work-copy",))

        self.assertEqual(expected, storage.prunable_invalid_dates(self.data))
        self.assertEqual(expected, storage.prunable_invalid_dates(self.data))
        for name in expected:
            self.assertTrue(os.path.isdir(os.path.join(self.data, name)))

    def test_invalid_date_removal_rechecks_eligibility(self):
        names = ("gone", "now-a-file", "now-a-link", "now-mounted")
        self.directories(*names)
        self.assertEqual(sorted(names),
                         storage.prunable_invalid_dates(self.data))
        os.rmdir(os.path.join(self.data, "gone"))
        os.rmdir(os.path.join(self.data, "now-a-file"))
        with open(os.path.join(self.data, "now-a-file"), "wb") as handle:
            handle.write(b"file")
        os.rmdir(os.path.join(self.data, "now-a-link"))
        os.symlink(self.outside, os.path.join(self.data, "now-a-link"))
        mounted = os.path.join(os.path.realpath(self.data), "now-mounted")

        with self.mount_table(mounted), \
                mock.patch.object(storage.shutil, "rmtree") as rmtree:
            for name in names:
                with self.subTest(name=name):
                    with self.assertRaisesRegex(RuntimeError, name):
                        storage.remove_invalid_date_directory(self.data, name)
            rmtree.assert_not_called()

        real_lstat = os.lstat

        def failing_lstat(path, *args, **kwargs):
            if os.path.basename(os.fspath(path)) == "now-mounted":
                raise OSError(errno.EIO, "Input/output error")
            return real_lstat(path, *args, **kwargs)

        for label, failure in (
                ("mountinfo", self.mountinfo_file(
                    OSError(errno.EIO, "Input/output error"))),
                ("lstat", mock.patch.object(storage.os, "lstat",
                                            side_effect=failing_lstat))):
            with self.subTest(failure=label), failure, \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                with self.assertRaisesRegex(OSError, "Input/output error"):
                    storage.remove_invalid_date_directory(self.data,
                                                          "now-mounted")
                rmtree.assert_not_called()

        self.assertTrue(os.path.isdir(mounted))
        self.assertTrue(os.path.isfile(os.path.join(self.data, "now-a-file")))
        self.assertTrue(os.path.islink(os.path.join(self.data, "now-a-link")))
        with open(self.sentinel, "rb") as handle:
            self.assertEqual(b"keep", handle.read())

    def test_invalid_date_removal_rejects_unsafe_names(self):
        self.directories("a", "a/b", "2026-12-04", ".ai-digest-staging-x",
                         ".ai-digest-backup-x")
        before = sorted(os.walk(self.temp.name))
        for name in ("", ".", "..", self.outside, "../outside", "a/b",
                     "a\x00b", "2026-12-04", ".ai-digest-staging-x",
                     ".ai-digest-backup-x"):
            with self.subTest(name=name), \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                with self.assertRaises(RuntimeError):
                    storage.remove_invalid_date_directory(self.data, name)
                rmtree.assert_not_called()
        self.assertEqual(before, sorted(os.walk(self.temp.name)))
        with open(self.sentinel, "rb") as handle:
            self.assertEqual(b"keep", handle.read())

    def test_clean_refuses_filesystem_root(self):
        alias = os.path.join(self.temp.name, "alias")
        real_realpath = os.path.realpath

        def to_root(path, *args, **kwargs):
            if path == alias:
                return "/"
            return real_realpath(path, *args, **kwargs)

        for data_dir in ("/", alias):
            with self.subTest(data_dir=data_dir), \
                    mock.patch.object(storage.os.path, "realpath",
                                      side_effect=to_root), \
                    mock.patch.object(storage.os, "scandir") as scandir, \
                    mock.patch.object(storage.os, "lstat") as lstat, \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                with self.assertRaisesRegex(RuntimeError, "filesystem root"):
                    storage.prunable_invalid_dates(data_dir)
                with self.assertRaisesRegex(RuntimeError, "filesystem root"):
                    storage.remove_invalid_date_directory(data_dir, "unknown")
                scandir.assert_not_called()
                lstat.assert_not_called()
                rmtree.assert_not_called()

    def test_clean_refuses_root_identity(self):
        self.directories("unknown", "2026-12-04")
        real_stat = os.stat
        root_stat = real_stat("/")
        before = sorted(os.walk(self.temp.name))

        def root_identity(path, *args, **kwargs):
            if path == self.data:
                return root_stat
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(storage.os, "stat",
                               side_effect=root_identity), \
                mock.patch.object(storage.os, "scandir") as scandir, \
                mock.patch.object(storage.shutil, "rmtree") as rmtree:
            with self.assertRaisesRegex(RuntimeError, "filesystem root"):
                storage.prunable_invalid_dates(self.data)
            with self.assertRaisesRegex(RuntimeError, "filesystem root"):
                storage.remove_invalid_date_directory(self.data, "unknown")
            scandir.assert_not_called()
            rmtree.assert_not_called()

        for target in (self.data, "/"):
            for code in (errno.EACCES, errno.EIO):
                failure = OSError(code, os.strerror(code), target)

                def failing_stat(path, *args, **kwargs):
                    if path == target:
                        raise failure
                    return real_stat(path, *args, **kwargs)

                with self.subTest(target=target, code=code), \
                        mock.patch.object(storage.os, "stat",
                                          side_effect=failing_stat), \
                        mock.patch.object(storage.os, "scandir") as scandir, \
                        mock.patch.object(storage.shutil, "rmtree") as rmtree:
                    with self.assertRaises(OSError) as selected:
                        storage.prunable_invalid_dates(self.data)
                    with self.assertRaises(OSError) as removed:
                        storage.remove_invalid_date_directory(self.data,
                                                              "unknown")
                    self.assertIs(failure, selected.exception)
                    self.assertIs(failure, removed.exception)
                    scandir.assert_not_called()
                    rmtree.assert_not_called()

        for device, inode in ((root_stat.st_dev, root_stat.st_ino + 1),
                              (root_stat.st_dev + 1, root_stat.st_ino)):
            fields = list(root_stat)
            fields[1], fields[2] = inode, device
            archive_stat = os.stat_result(fields)

            def distinct_identity(path, *args, **kwargs):
                if path == self.data:
                    return archive_stat
                return real_stat(path, *args, **kwargs)

            with self.subTest(device=device, inode=inode), \
                    mock.patch.object(storage.os, "stat",
                                      side_effect=distinct_identity), \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                self.assertEqual(["unknown"],
                                 storage.prunable_invalid_dates(self.data))
                storage.remove_invalid_date_directory(self.data, "unknown")
                rmtree.assert_called_once_with(
                    os.path.join(os.path.realpath(self.data), "unknown"))
        self.assertEqual(before, sorted(os.walk(self.temp.name)))
        self.assertEqual(b"keep", Path(self.sentinel).read_bytes())

    def test_clean_refuses_root_identity_on_recheck(self):
        self.directories("unknown")
        candidate = Path(self.data) / "unknown" / "file.txt"
        candidate.write_bytes(b"candidate")
        real_stat = os.stat
        root_stat = real_stat("/")
        use_root_identity = False

        def changing_identity(path, *args, **kwargs):
            if path == self.data and use_root_identity:
                return root_stat
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(storage.os, "stat",
                               side_effect=changing_identity), \
                mock.patch.object(storage.shutil, "rmtree") as rmtree:
            self.assertEqual(["unknown"],
                             storage.prunable_invalid_dates(self.data))
            use_root_identity = True
            with self.assertRaisesRegex(RuntimeError, "filesystem root"):
                storage.remove_invalid_date_directory(self.data, "unknown")
            rmtree.assert_not_called()
        self.assertEqual(b"candidate", candidate.read_bytes())
        self.assertEqual(b"keep", Path(self.sentinel).read_bytes())

    def test_clean_refuses_unresolved_archive_components(self):
        self.directories("unknown")
        candidate = Path(self.data) / "unknown" / "file.txt"
        candidate.write_bytes(b"candidate")
        file_path = Path(self.temp.name) / "file"
        file_path.write_bytes(b"not a directory")
        dangling = Path(self.temp.name) / "dangling"
        dangling.symlink_to(Path(self.temp.name) / "missing")
        loop = Path(self.temp.name) / "loop"
        loop.symlink_to(loop)
        paths = [os.path.join(self.temp.name, name, "..", "data")
                 for name in ("missing", "file", "dangling", "loop")]
        paths.extend([str(file_path),
                      os.path.join(self.temp.name, "bad\x00path", "..", "data")])
        before = sorted(os.walk(self.temp.name))

        for path in paths:
            error = RuntimeError if "\x00" in path else OSError
            with self.subTest(path=path), \
                    mock.patch.object(storage.os, "scandir") as scandir, \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                with self.assertRaises(error) as selected:
                    storage.prunable_invalid_dates(path)
                with self.assertRaises(error) as removed:
                    storage.remove_invalid_date_directory(path, "unknown")
                if path == str(file_path):
                    for caught in (selected, removed):
                        self.assertIsInstance(caught.exception,
                                              NotADirectoryError)
                        self.assertEqual(errno.ENOTDIR,
                                         caught.exception.errno)
                scandir.assert_not_called()
                rmtree.assert_not_called()
            self.assertEqual(before, sorted(os.walk(self.temp.name)))
            self.assertEqual(b"candidate", candidate.read_bytes())
            self.assertEqual(b"not a directory", file_path.read_bytes())
            self.assertEqual(b"keep", Path(self.sentinel).read_bytes())

    def test_invalid_date_cleanup_does_not_read_report(self):
        self.directories("no-report", "broken-report", "linked-report")
        with open(os.path.join(self.data, "broken-report", REPORT_FILENAME),
                  "w", encoding="utf-8") as handle:
            handle.write("{")
        target = os.path.join(self.outside, REPORT_FILENAME)
        with open(target, "wb") as handle:
            handle.write(b"outside report")
        os.symlink(target, os.path.join(self.data, "linked-report",
                                        REPORT_FILENAME))
        self.directories("2026-01-01")
        with open(os.path.join(self.data, "2026-01-01", REPORT_FILENAME),
                  "w", encoding="utf-8") as handle:
            handle.write("{")
        names = ["broken-report", "linked-report", "no-report"]

        with mock.patch.object(storage, "_read_report") as read, \
                mock.patch.object(storage, "load_report") as load:
            self.assertEqual(names, storage.prunable_invalid_dates(self.data))
            for name in names:
                storage.remove_invalid_date_directory(self.data, name)
            read.assert_not_called()
            load.assert_not_called()

        self.assertEqual(["2026-01-01"], sorted(os.listdir(self.data)))
        with open(os.path.join(self.data, "2026-01-01", REPORT_FILENAME),
                  encoding="utf-8") as handle:
            self.assertEqual("{", handle.read())
        with open(target, "rb") as handle:
            self.assertEqual(b"outside report", handle.read())


if __name__ == "__main__":
    unittest.main()
