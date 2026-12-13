#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_prune_command.py: Tests for the prune command of cli.py
#
#  Description:
#  This test suite covers 'prune' end to end, through cli.main(). The
#  command lists the stored reports older than --keep-days calendar
#  days on the host's local calendar, today included, and deletes their
#  date directories only when --apply is given.
#
#  Every case builds its archive in a temporary directory, with a
#  sentinel file beside it that must never change, and compares the
#  whole tree byte for byte before and after. The host's date is fixed
#  through cli._now() under a fixed TZ, so these cases need
#  time.tzset(). Collection, summarization, drawing and font probing
#  are replaced by mocks that must never be called, and no setting is
#  read from a real .env.
#
#  The suite also covers the independent clean command and its preview,
#  removal, safety checks and failure behavior.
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
#      python -m unittest tests.test_prune_command
#
#  Test Cases:
#    - Default to 90 days and no deletion, print help with exit status 0,
#      keep --version equal to the application version, state in the root
#      help that the viewer port has no option, and refuse --keep-days and
#      --apply on the other commands with exit status 2.
#    - List only the reports at least N days old, oldest first, and
#      change nothing without --apply.
#    - Delete exactly those directories with --apply, leaving the rest
#      byte for byte, and find nothing on a second run.
#    - Keep the calendar boundary across month, year and leap days, for
#      N of 1, 180 and beyond the date range, whatever the gaps, mtimes,
#      generated_at and collection windows.
#    - Refuse a zero, negative, fractional, non-numeric, empty or missing
#      --keep-days with exit status 2 before reading any setting.
#    - Leave alone everything that is not a report, and remove an old
#      report in an older format like any other.
#    - Never follow a symbolic link during deletion or remove a report with
#      a mount at or below it, including a same-filesystem bind mount.
#    - Stop on unknown mount state before deleting a candidate, and recheck
#      mountinfo just before each removal.
#    - Fail with exit status 1 on a missing, non-directory or unreadable
#      archive, creating nothing, and succeed on an empty one.
#    - Stop at the first failed deletion, naming what was deleted, and
#      refuse a candidate whose report.json became corrupt after listing.
#    - Fail with exit status 1, deleting nothing in either mode, when a
#      candidate's report.json cannot be examined, opened or read, even
#      after lstat() succeeded, or when the archive cannot be examined
#      to tell whether the date is a mount point, while a corrupt or
#      missing one is still skipped, as is one nested past the recursion
#      limit or holding a lone surrogate. Stop a deletion whose recheck fails
#      the same way, after what was already deleted, and keep render
#      reading an unreadable report as missing.
#    - Read DATA_DIR by the existing precedence, alone, untroubled by
#      invalid batch settings and credentials.
#    - Fix the host's local date once, at the start of the command.
#    - Run demo, list, prune and the viewer offline on one archive.
#    - Clean only eligible invalid date directories, preview without
#      changes, and stop at the first failed or refused removal.
#    - Protect valid dates, reserved names, links, mounted subtrees and the
#      filesystem root. Escape special names and keep clean offline.
#    - Refuse unresolved archive paths and bind-mounted roots, and
#      preserve filesystem path resolution for clean.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt (the command line module imports the whole pipeline)
#
#  Version History:
#  v1.3 2026-12-13
#       Cover corrupt report exclusion and check CLI version and help against
#       their contracts.
#  v1.2 2026-12-04
#       Cover clean selection, preview, removal and safety boundaries.
#  v1.1 2026-12-03
#       Cover bind mounts, nested mounts and unreadable mount information.
#  v1.0 2026-12-02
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
import stat
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import cli
import config as config_module
from ai_digest import Topic, __version__, storage
from ai_digest.storage import save_report

# 2026-12-02 12:00 in Japan, the host date every case uses unless it
# says otherwise.
NOW = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)
JAPAN = "JST-9"


def topic():
    """ Return a topic the stored report reader accepts. """
    return Topic(category="分類", title="見出し", bullets=["一つ目。", "二つ目。"],
                 sources=[{"title": "s", "url": "https://example.test/a"}],
                 image="topic-1.png")


def make_report(data_dir, date, stats=None):
    """ Store a complete report: JSON, images, HTML and CSS. """
    path = save_report(data_dir, date, [topic()],
                       {"model": "plain"} if stats is None else stats)
    directory = os.path.dirname(path)
    for name, content in (("summary.png", b"png summary"),
                          ("topic-1.png", b"png topic"),
                          ("index.html", b"<html></html>"),
                          ("style.css", b"body {}")):
        with open(os.path.join(directory, name), "wb") as handle:
            handle.write(content)
    return directory


def corrupt_report_texts(date):
    """
    Return report.json texts the reader must refuse: one nested past
    the recursion limit, and one whose title holds a lone surrogate
    written as an ASCII escape.
    """
    depth = sys.getrecursionlimit() + 100
    return {
        "deep nesting": '{{"date": "{0}", "topics": [], "stats": {1}}}'.format(
            date, "[" * depth + "]" * depth),
        "lone surrogate": json.dumps({
            "date": date, "stats": {},
            "topics": [{"category": "c", "title": "\ud800",
                        "bullets": ["a"],
                        "sources": [{"title": "s",
                                     "url": "https://example.test/a"}]}]}),
    }


def snapshot(root):
    """ Return every entry under root: file bytes, link targets, dirs. """
    tree = {}
    for current, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(current, name)
            key = os.path.relpath(path, root)
            if os.path.islink(path):
                tree[key] = ("link", os.readlink(path))
            elif os.path.isdir(path):
                tree[key] = ("dir",)
            else:
                with open(path, "rb") as handle:
                    tree[key] = ("file", handle.read())
    return tree


def mount_points(root, kinds):
    """
    Patch os.lstat() so that some date directories look like mount points.

    kinds maps a date to 'device', a directory on another device than
    the archive, or 'inode', one sharing the archive's inode, the two
    things os.path.ismount() also looks for. Nothing is mounted.
    """
    real_lstat = os.lstat

    def fake_lstat(path, *args, **kwargs):
        result = real_lstat(path, *args, **kwargs)
        path_text = os.fspath(path)
        kind = (kinds.get(os.path.basename(path_text))
                if os.path.dirname(path_text) == root else None)
        if kind is None:
            return result
        fields = list(result[:10])
        parent = real_lstat(root)
        if kind == "device":
            fields[2] = parent.st_dev + 1
        else:
            fields[1] = parent.st_ino
        return os.stat_result(fields)
    return mock.patch.object(storage.os, "lstat", side_effect=fake_lstat)


def without(tree, *dates):
    """ Return tree without the entries of the given date directories. """
    return {key: value for key, value in tree.items()
            if not any(key == os.path.join("archive", date)
                       or key.startswith(os.path.join("archive", date)
                                         + os.sep)
                       for date in dates)}


def mount_table(*targets):
    """ Build a Linux mount table with the given mount targets. """
    records = [b"36 25 8:1 / / rw - ext4 /dev/test rw\n"]
    for identifier, target in enumerate(targets, 37):
        path = os.fsencode(os.path.realpath(target))
        for character, escape in ((b"\\", rb"\134"), (b" ", rb"\040"),
                                  (b"\t", rb"\011"), (b"\n", rb"\012")):
            path = path.replace(character, escape)
        records.append(b"%d 36 8:1 / %s rw - ext4 /dev/test rw\n"
                       % (identifier, path))
    return b"".join(records)


def mountinfo_open(read_table):
    """ Replace only mountinfo, leaving all other opens real. """
    real_open = open

    def fake_open(path, *args, **kwargs):
        if path == "/proc/self/mountinfo":
            return io.BytesIO(read_table())
        return real_open(path, *args, **kwargs)

    return mock.patch.object(storage, "open", create=True,
                             side_effect=fake_open)


@unittest.skipUnless(hasattr(time, "tzset"), "requires time.tzset")
class PruneTestCase(unittest.TestCase):
    """ A temporary archive with a sentinel beside it. """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.archive = os.path.join(self.root, "archive")
        os.makedirs(self.archive)
        self.outside = os.path.join(self.root, "outside")
        os.makedirs(self.outside)
        with open(os.path.join(self.outside, "sentinel.txt"), "wb") as handle:
            handle.write(b"must never change")

    def prune(self, argv, now=NOW, zone=JAPAN, environment=None,
              dotenv=None, data_dir=True, command="prune"):
        """
        Run cli.main([command, ...]) offline, 'prune' unless told
        otherwise.

        Returns:
            The exit code, standard output, standard error and the log.
        """
        variables = dict(environment or {}, TZ=zone)
        if data_dir:
            argv = argv + ["--data-dir", self.archive]
        clock = (mock.patch.object(cli, "_now", side_effect=now)
                 if isinstance(now, list)
                 else mock.patch.object(cli, "_now", return_value=now))
        output, errors = io.StringIO(), io.StringIO()
        try:
            with mock.patch.dict(os.environ, variables, clear=True), \
                    clock, \
                    mock.patch.object(config_module, "_dotenv_values",
                                      return_value=dict(dotenv or {})), \
                    mock.patch.object(config_module,
                                      "detect_font_path") as fonts, \
                    mock.patch.object(cli.arxiv, "collect") as papers, \
                    mock.patch.object(cli.news_rss, "collect") as news, \
                    mock.patch.object(cli.summarizer, "summarize") as api, \
                    mock.patch.object(cli.plain, "summarize") as plain, \
                    mock.patch.object(cli.compose_image,
                                      "compose") as compose, \
                    contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors), \
                    self.assertLogs("ai_digest", "INFO") as logs:
                time.tzset()
                cli.logger.info("start")
                try:
                    code = cli.main([command] + argv)
                except SystemExit as stop:
                    code = stop.code
        finally:
            time.tzset()
        for stub in (fonts, papers, news, api, plain, compose):
            stub.assert_not_called()
        return code, output.getvalue(), errors.getvalue(), \
            "\n".join(logs.output)

    def listed(self, output):
        """ Return the dates the output lists as candidates. """
        return [line.strip() for line in output.splitlines()
                if line.startswith("  ")]

    def make(self, *dates):
        for date in dates:
            make_report(self.archive, date)


class OptionContractTest(PruneTestCase):
    """ V01: defaults, help, version and the options of other commands. """

    def test_defaults_help_and_version(self):
        args = cli.parse_args(["prune"])
        self.assertEqual((90, False), (args.keep_days, args.apply))
        self.assertFalse(hasattr(args, "window_end"))

        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                self.assertRaises(SystemExit) as stop:
            cli.parse_args(["prune", "--help"])
        self.assertEqual(0, stop.exception.code)
        for option in ("--keep-days", "--apply", "--data-dir", "--verbose"):
            self.assertIn(option, output.getvalue())

        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                self.assertRaises(SystemExit) as stop:
            cli.parse_args(["--help"])
        self.assertEqual(0, stop.exception.code)
        self.assertIn("viewer port", " ".join(output.getvalue().split()))

        for flag in ("-v", "--version"):
            output = io.StringIO()
            with contextlib.redirect_stdout(output), \
                    self.assertRaises(SystemExit) as stop:
                cli.parse_args([flag])
            self.assertEqual(0, stop.exception.code)
            self.assertEqual(__version__, output.getvalue().strip())

    def test_keep_days_and_apply_option_scope(self):
        for argv in (["run", "--apply"], ["run", "--keep-days", "9"],
                     ["demo", "--apply"], ["demo", "--keep-days", "9"],
                     ["render", "2026-08-01", "--apply"],
                     ["render", "2026-08-01", "--keep-days", "9"],
                     ["list", "--apply"], ["list", "--keep-days", "9"]):
            with self.subTest(argv=argv):
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors), \
                        self.assertRaises(SystemExit) as stop:
                    cli.parse_args(argv)
                self.assertEqual(2, stop.exception.code)
                self.assertIn("usage:", errors.getvalue())

    def test_the_verbose_option_is_accepted(self):
        self.make("2026-09-03")
        code, output, _errors, _log = self.prune(["--verbose"])

        self.assertEqual(0, code)
        self.assertEqual(["2026-09-03"], self.listed(output))


class CandidateTest(PruneTestCase):
    """ V02 and V03: listing, deleting, and running again. """

    DATES = ("2026-09-02", "2026-09-03", "2026-09-04", "2026-12-02",
             "2026-12-03")

    def test_the_dry_run_lists_and_changes_nothing(self):
        self.make(*self.DATES)
        before = snapshot(self.root)

        code, output, _errors, _log = self.prune([])

        self.assertEqual(0, code)
        self.assertEqual(["2026-09-02", "2026-09-03"], self.listed(output))
        self.assertIn("archive: {0}".format(os.path.realpath(self.archive)),
                      output)
        self.assertIn("keeping 90 calendar days up to 2026-12-02", output)
        self.assertIn("reports older than that: 2", output)
        self.assertIn("dry run: nothing was deleted", output)
        self.assertEqual(before, snapshot(self.root))

    def test_apply_deletes_those_directories_and_a_rerun_finds_none(self):
        self.make(*self.DATES)
        before = snapshot(self.root)

        code, output, _errors, _log = self.prune(["--apply"])

        self.assertEqual(0, code)
        self.assertIn("deleted 2026-09-02\ndeleted 2026-09-03\n", output)
        self.assertIn("deleted 2 of 2 reports", output)
        self.assertNotIn("dry run", output)
        self.assertEqual(without(before, "2026-09-02", "2026-09-03"),
                         snapshot(self.root))
        for date in ("2026-09-02", "2026-09-03"):
            self.assertFalse(os.path.lexists(
                os.path.join(self.archive, date)))

        code, output, _errors, _log = self.prune(["--apply"])
        self.assertEqual(0, code)
        self.assertEqual([], self.listed(output))
        self.assertIn("reports older than that: 0", output)
        self.assertIn("deleted 0 of 0 reports", output)


class BoundaryTest(PruneTestCase):
    """ V04: the calendar boundary, and nothing else, decides. """

    def candidates(self, dates, argv, now=NOW, apply=False):
        self.make(*dates)
        code, output, _errors, _log = self.prune(
            argv + (["--apply"] if apply else []), now=now)
        self.assertEqual(0, code)
        return self.listed(output)

    def test_one_day_keeps_only_today_and_later(self):
        self.assertEqual(
            ["2026-09-02", "2026-11-30", "2026-12-01"],
            self.candidates(("2026-09-02", "2026-11-30", "2026-12-01",
                             "2026-12-02", "2026-12-03"),
                            ["--keep-days", "1"]))

    def test_180_days_keep_from_june_6(self):
        self.assertEqual(
            ["2025-12-31", "2026-06-05"],
            self.candidates(("2025-12-31", "2026-06-05", "2026-06-06",
                             "2026-12-02"), ["--keep-days", "180"]))

    def test_a_leap_day_and_a_year_boundary(self):
        # 2024-03-01 in Japan, keeping 2 days: 02-29 and 03-01.
        self.assertEqual(
            ["2023-12-31", "2024-02-28"],
            self.candidates(("2023-12-31", "2024-02-28", "2024-02-29",
                             "2024-03-01"), ["--keep-days", "2"],
                            now=datetime(2024, 3, 1, 3, tzinfo=timezone.utc)))

    def test_a_year_boundary(self):
        # 2027-01-01 in Japan, keeping 1 day.
        self.assertEqual(
            ["2026-12-31"],
            self.candidates(("2026-12-31", "2027-01-01"),
                            ["--keep-days", "1"],
                            now=datetime(2027, 1, 1, 3, tzinfo=timezone.utc)))

    def test_a_window_beyond_the_date_range_keeps_everything(self):
        for days in ("3652060", str(10 ** 100)):
            with self.subTest(days=days):
                self.assertEqual([], self.candidates(
                    ("0001-01-01", "2026-09-02"), ["--keep-days", days],
                    apply=True))
                self.assertTrue(os.path.isdir(
                    os.path.join(self.archive, "0001-01-01")))

    def test_only_the_date_name_decides(self):
        # A recent report that claims to be old, and an old one that
        # claims to be recent, by mtime, generated_at and window.
        recent = make_report(self.archive, "2026-12-01", {
            "model": "plain", "lookback_hours": 24,
            "generated_at": "2000-01-01T00:00:00+00:00",
            "collection_start": "1999-12-31T00:00:00+00:00",
            "collection_end": "2000-01-01T00:00:00+00:00"})
        old = make_report(self.archive, "2026-09-03", {
            "model": "plain", "lookback_hours": 24,
            "generated_at": "2026-12-02T00:00:00+00:00",
            "collection_start": "2026-12-01T00:00:00+00:00",
            "collection_end": "2026-12-02T00:00:00+00:00"})
        os.utime(recent, (0, 0))
        os.utime(old, (time.time(), time.time()))

        code, output, _errors, _log = self.prune([])

        self.assertEqual(0, code)
        self.assertEqual(["2026-09-03"], self.listed(output))


class RefusedOptionTest(PruneTestCase):
    """ V05: values the parser refuses. """

    def test_invalid_keep_days_is_a_usage_error(self):
        self.make("2026-09-02")
        before = snapshot(self.root)
        for argv in (["--keep-days", "0"], ["--keep-days", "-1"],
                     ["--keep-days", "1.5"], ["--keep-days", "ninety"],
                     ["--keep-days", ""], ["--keep-days"]):
            with self.subTest(argv=argv), \
                    mock.patch.object(cli, "load_list_config") as loader:
                code, _output, errors, _log = self.prune(["--apply"] + argv)
                self.assertEqual(2, code)
                self.assertIn("usage:", errors)
                self.assertNotIn("Traceback", errors)
                loader.assert_not_called()
                self.assertEqual(before, snapshot(self.root))

    def test_a_value_int_cannot_parse_is_a_usage_error(self):
        # Account for the digit limit in Python 3.11 and later. Where it
        # applies, refuse the value as unparseable. Otherwise, the value
        # exceeds the date range and every report is kept.
        self.make("2026-09-02")
        before = snapshot(self.root)
        digits = "9" * 5000
        try:
            int(digits)
        except ValueError:
            expected = 2
        else:
            expected = 0
        code, _output, errors, _log = self.prune(
            ["--apply", "--keep-days", digits])

        self.assertEqual(expected, code)
        self.assertNotIn("Traceback", errors)
        self.assertEqual(before, snapshot(self.root))


class NotAReportTest(PruneTestCase):
    """ V06 and V07: only real reports are candidates. """

    def build(self):
        archive = self.archive
        os.makedirs(os.path.join(archive, "notes"))
        with open(os.path.join(archive, "2026-01-01"), "wb") as handle:
            handle.write(b"a file named like a date")
        os.makedirs(os.path.join(archive, "2026-02-30"))
        os.makedirs(os.path.join(archive, "2026-01-02"))
        for date, content in (
                ("2026-01-03", "{"),
                ("2026-01-04", json.dumps({"date": "2026-01-05",
                                           "topics": [], "stats": {}})),
                ("2026-01-05", json.dumps({"date": "2026-01-05",
                                           "topics": "none",
                                           "stats": {}}))):
            os.makedirs(os.path.join(archive, date))
            with open(os.path.join(archive, date, "report.json"), "w",
                      encoding="utf-8") as handle:
                handle.write(content)
        for name in (".ai-digest-staging-x",
                     ".ai-digest-backup-2026-01-06-x"):
            os.makedirs(os.path.join(archive, name))
            with open(os.path.join(archive, name, "report.json"), "w",
                      encoding="utf-8") as handle:
                handle.write("{}")
        with open(os.path.join(archive, ".gitkeep"), "wb"):
            pass
        # An old report in the format stored before statistics were kept.
        os.makedirs(os.path.join(archive, "2026-01-07"))
        with open(os.path.join(archive, "2026-01-07", "report.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"date": "2026-01-07",
                       "topics": [topic().to_dict()]}, handle)

        # A linked date directory, and a linked report.json, both
        # pointing at a valid report outside the archive.
        make_report(self.outside, "2026-01-08")
        os.symlink(os.path.join(self.outside, "2026-01-08"),
                   os.path.join(archive, "2026-01-08"))
        os.makedirs(os.path.join(archive, "2026-01-09"))
        os.symlink(os.path.join(self.outside, "2026-01-08", "report.json"),
                   os.path.join(archive, "2026-01-09", "report.json"))
        # A valid report holding links to outside files and directories.
        inside = make_report(archive, "2026-01-10")
        os.symlink(os.path.join(self.outside, "sentinel.txt"),
                   os.path.join(inside, "link.png"))
        os.symlink(self.outside, os.path.join(inside, "linkdir"))
        # Two valid reports whose directories are made to look like mount
        # points: one on another device, one sharing the archive's inode.
        make_report(archive, "2026-01-11")
        make_report(archive, "2026-01-12")

    def test_only_reports_are_listed_and_links_are_not_followed(self):
        self.build()
        root = os.path.realpath(self.archive)
        mounts = mount_points(root, {"2026-01-11": "device",
                                     "2026-01-12": "inode"})
        before = snapshot(self.root)
        with mounts:
            code, output, _errors, _log = self.prune([])
            self.assertEqual(0, code)
            self.assertEqual(["2026-01-07", "2026-01-10"],
                             self.listed(output))
            self.assertEqual(before, snapshot(self.root))

            code, output, _errors, _log = self.prune(["--apply"])

        self.assertEqual(0, code)
        self.assertIn("deleted 2 of 2 reports", output)
        self.assertEqual(without(before, "2026-01-07", "2026-01-10"),
                         snapshot(self.root))
        with open(os.path.join(self.outside, "sentinel.txt"), "rb") as handle:
            self.assertEqual(b"must never change", handle.read())
        self.assertTrue(os.path.isfile(os.path.join(
            self.outside, "2026-01-08", "report.json")))


    def test_mounts_exclude_the_whole_report(self):
        self.make("2026-09-01", "2026-09-02", "2026-09-03")
        mounted_date = os.path.join(self.archive, "2026-09-01")
        nested = os.path.join(self.archive, "2026-09-02", "nested")
        os.makedirs(nested)
        with open(os.path.join(nested, "sentinel.txt"), "wb") as handle:
            handle.write(b"must also stay")
        data = mount_table(mounted_date, nested)
        before = snapshot(self.root)

        with mountinfo_open(lambda: data):
            code, output, _errors, _log = self.prune([])
            self.assertEqual(0, code)
            self.assertEqual(["2026-09-03"], self.listed(output))
            self.assertEqual(before, snapshot(self.root))

            code, output, _errors, _log = self.prune(["--apply"])
            self.assertEqual(0, code)
            self.assertEqual(["2026-09-03"], self.listed(output))
            self.assertIn("deleted 1 of 1 reports", output)
            after = without(before, "2026-09-03")
            self.assertEqual(after, snapshot(self.root))

            code, output, _errors, _log = self.prune(["--apply"])
            self.assertEqual(0, code)
            self.assertEqual([], self.listed(output))
            self.assertIn("deleted 0 of 0 reports", output)
            self.assertEqual(after, snapshot(self.root))


class ArchiveErrorTest(PruneTestCase):
    """ V08: an archive that cannot be read, and an empty one. """

    def test_a_missing_or_non_directory_archive_fails(self):
        missing = os.path.join(self.root, "missing")
        afile = os.path.join(self.root, "afile")
        with open(afile, "wb") as handle:
            handle.write(b"x")
        before = snapshot(self.root)
        for path in (missing, afile):
            with self.subTest(path=path):
                code, output, _errors, log = self.prune(
                    ["--apply", "--data-dir", path], data_dir=False)
                self.assertEqual(1, code)
                self.assertIn("ERROR ai_digest.cli", log.replace(":", " "))
                self.assertIn("cannot read the archive", log)
                self.assertEqual("", output)
                self.assertNotIn("Traceback", log)
                self.assertEqual(before, snapshot(self.root))
        self.assertFalse(os.path.exists(missing))

    def test_an_unlistable_archive_fails(self):
        self.make("2026-09-02")
        before = snapshot(self.root)
        with mock.patch.object(storage.os, "scandir",
                               side_effect=PermissionError("denied")):
            code, output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        self.assertIn("denied", log)
        self.assertEqual("", output)
        self.assertEqual(before, snapshot(self.root))

    def test_an_entry_that_cannot_be_examined_fails(self):
        self.make("2026-09-02")
        before = snapshot(self.root)
        with mock.patch.object(storage.os, "lstat",
                               side_effect=PermissionError("denied")):
            code, _output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        self.assertIn("denied", log)
        self.assertEqual(before, snapshot(self.root))

    def test_an_empty_archive_is_zero_reports(self):
        code, output, _errors, _log = self.prune(["--apply"])

        self.assertEqual(0, code)
        self.assertIn("reports older than that: 0", output)
        self.assertEqual([], os.listdir(self.archive))


class DeletionFailureTest(PruneTestCase):
    """ V09: stop at the first failure, keeping a corrupt candidate. """

    DATES = ("2026-09-01", "2026-09-02", "2026-09-03")

    def test_the_first_failure_stops_with_what_was_deleted(self):
        self.make(*self.DATES, "2026-12-01")
        before = snapshot(self.root)
        real_rmtree = shutil.rmtree
        calls = []

        def rmtree(path, *args, **kwargs):
            calls.append(os.path.basename(path))
            if len(calls) == 2:
                raise OSError("simulated failure")
            return real_rmtree(path, *args, **kwargs)

        with mock.patch.object(storage.shutil, "rmtree", side_effect=rmtree):
            code, output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        self.assertEqual(["2026-09-01", "2026-09-02"], calls)
        self.assertIn("deleted 2026-09-01", output)
        self.assertNotIn("deleted 2026-09-02", output)
        self.assertIn("deleting the report for 2026-09-02 failed, and its "
                      "directory may be partly deleted: simulated failure. "
                      "Before the failure, 1 of 3 reports were deleted "
                      "(2026-09-01). The remaining 1 were not attempted.", log)
        self.assertEqual(without(before, "2026-09-01"), snapshot(self.root))

    def test_a_candidate_that_became_corrupt_is_not_deleted(self):
        self.make(*self.DATES)
        real = cli.prunable_dates

        def then_corrupt(*args, **kwargs):
            dates = real(*args, **kwargs)
            with open(os.path.join(self.archive, dates[0], "report.json"),
                      "w", encoding="utf-8") as handle:
                handle.write("{")
            return dates

        with mock.patch.object(cli, "prunable_dates",
                               side_effect=then_corrupt), \
                mock.patch.object(storage.shutil, "rmtree") as rmtree:
            code, output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        rmtree.assert_not_called()
        self.assertIn("2026-09-01 no longer names a stored report", log)
        self.assertIn("0 of 3 reports were deleted (none)", log)
        self.assertNotIn("deleted 2026-", output)
        for date in self.DATES:
            self.assertTrue(os.path.isdir(os.path.join(self.archive, date)))


class _UnreadableFile:
    """ A report.json that opens but fails while it is read. """

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        return False

    def read(self, *_args):
        raise OSError(errno.EIO, "Input/output error")


class ReportReadErrorTest(PruneTestCase):
    """
    A report.json that cannot be read is not a corrupt report: listing
    stops with an error before anything is deleted, and a removal whose
    recheck cannot read it stops there.
    """

    DATES = ("2026-09-01", "2026-09-02", "2026-09-03")

    def test_mountinfo_failure_stops_both_modes(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        data = mount_table()
        for failure, cause in (
                (FileNotFoundError(errno.ENOENT, "No such file"),
                 "No such file"),
                (PermissionError(errno.EACCES, "Permission denied"),
                 "Permission denied"),
                (OSError(errno.EIO, "Input/output error"),
                 "Input/output error"),
                (b"malformed record\n", "invalid /proc/self/mountinfo")):
            for argv in ([], ["--apply"]):
                read_table = mock.Mock(side_effect=(data, failure))
                with self.subTest(cause=cause, argv=argv), \
                        mountinfo_open(read_table), \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.prune(argv)

                    self.assertEqual(1, code)
                    self.assertEqual("", output)
                    self.assertIn("ERROR ai_digest.cli",
                                  log.replace(":", " "))
                    self.assertIn("2026-09-02", log)
                    self.assertIn("/proc/self/mountinfo", log)
                    self.assertIn(cause, log)
                    self.assertEqual(2, read_table.call_count)
                    rmtree.assert_not_called()
                    self.assertEqual(before, snapshot(self.root))

    def test_mountinfo_is_read_again_before_deletion(self):
        data = mount_table()
        target = os.path.join(os.path.realpath(self.archive), "2026-09-02")
        nested = os.path.join(target, "topic-1.png")
        no_longer_stored = "no longer names a stored report"
        for label, failure, cause in (
                ("date mount", mount_table(target), no_longer_stored),
                ("nested mount", mount_table(nested), no_longer_stored),
                ("read failure", OSError(errno.EIO, "Input/output error"),
                 "cannot read /proc/self/mountinfo: [Errno 5] Input/output error")):
            with self.subTest(failure=label):
                self.make(*self.DATES)
                before = snapshot(self.root)
                read_table = mock.Mock(side_effect=(data, data, data, data,
                                                    failure))
                with mountinfo_open(read_table), \
                        mock.patch.object(storage.shutil, "rmtree",
                                          wraps=shutil.rmtree) as rmtree:
                    code, output, _errors, log = self.prune(["--apply"])

                self.assertEqual(1, code)
                self.assertEqual(list(self.DATES), self.listed(output))
                self.assertIn("deleted 2026-09-01\n", output)
                self.assertNotIn("deleted 2026-09-02\n", output)
                self.assertNotIn("deleted 2026-09-03\n", output)
                self.assertIn("ERROR ai_digest.cli", log.replace(":", " "))
                self.assertIn("deleting the report for 2026-09-02 failed", log)
                self.assertIn(cause, log)
                self.assertIn("1 of 3 reports were deleted (2026-09-01). "
                              "The remaining 1 were not attempted.", log)
                self.assertEqual(5, read_table.call_count)
                rmtree.assert_called_once_with(
                    os.path.join(os.path.dirname(target), "2026-09-01"))
                self.assertEqual(without(before, "2026-09-01"),
                                 snapshot(self.root))

    def failing_open(self, date, failure, active=lambda: True):
        """ Return an open() that fails for one date's report.json. """
        target = os.path.join(os.path.realpath(self.archive), date,
                              "report.json")
        real_open = open

        def fake_open(path, *args, **kwargs):
            if active() and os.path.realpath(path) == target:
                if failure == "open":
                    raise PermissionError(errno.EACCES, "Permission denied",
                                          path)
                return _UnreadableFile()
            return real_open(path, *args, **kwargs)
        return fake_open

    def test_an_unreadable_candidate_stops_both_modes(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        for failure, cause in (("open", "Permission denied"),
                               ("read", "Input/output error")):
            for argv in ([], ["--apply"]):
                with self.subTest(failure=failure, argv=argv), \
                        mock.patch.object(
                            storage, "open", create=True,
                            side_effect=self.failing_open("2026-09-02",
                                                          failure)), \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.prune(argv)

                    self.assertEqual(1, code)
                    self.assertIn("ERROR ai_digest.cli",
                                  log.replace(":", " "))
                    self.assertIn("2026-09-02", log)
                    self.assertIn(cause, log)
                    self.assertEqual("", output)
                    rmtree.assert_not_called()
                    self.assertEqual(before, snapshot(self.root))

    def failing_stat(self, date, error, active=lambda: True):
        """ Return an os.stat() that fails for one date's report.json. """
        target = os.path.join(os.path.realpath(self.archive), date,
                              "report.json")
        real_stat = os.stat
        lstats = []
        real_lstat = os.lstat

        def fake_stat(path, *args, **kwargs):
            if active() and os.fspath(path) == target:
                raise error
            return real_stat(path, *args, **kwargs)

        def fake_lstat(path, *args, **kwargs):
            if os.fspath(path) == target:
                lstats.append(path)
            return real_lstat(path, *args, **kwargs)
        return fake_stat, fake_lstat, lstats

    def test_a_report_json_that_cannot_be_stat_stops_both_modes(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        for error, cause in (
                (OSError(errno.EIO, "Input/output error"),
                 "Input/output error"),
                (PermissionError(errno.EACCES, "Permission denied"),
                 "Permission denied")):
            for argv in ([], ["--apply"]):
                fake_stat, fake_lstat, lstats = self.failing_stat(
                    "2026-09-02", error)
                with self.subTest(cause=cause, argv=argv), \
                        mock.patch.object(storage.os, "stat",
                                          side_effect=fake_stat), \
                        mock.patch.object(storage.os, "lstat",
                                          side_effect=fake_lstat), \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.prune(argv)

                    self.assertEqual(1, code)
                    self.assertTrue(lstats, "lstat must succeed first")
                    self.assertIn("ERROR ai_digest.cli",
                                  log.replace(":", " "))
                    self.assertIn("2026-09-02", log)
                    self.assertIn(cause, log)
                    self.assertEqual("", output)
                    rmtree.assert_not_called()
                    self.assertEqual(before, snapshot(self.root))

    def test_a_recheck_that_cannot_stat_stops_after_what_was_deleted(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        listed = []
        real = cli.prunable_dates

        def listing(*args, **kwargs):
            listed.extend(real(*args, **kwargs))
            return list(listed)

        fake_stat, _fake_lstat, _lstats = self.failing_stat(
            "2026-09-02", OSError(errno.EIO, "Input/output error"),
            active=lambda: bool(listed))
        with mock.patch.object(cli, "prunable_dates", side_effect=listing), \
                mock.patch.object(storage.os, "stat", side_effect=fake_stat):
            code, output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        self.assertEqual(list(self.DATES), listed)
        self.assertIn("deleted 2026-09-01", output)
        self.assertNotIn("deleted 2026-09-02", output)
        self.assertIn("deleting the report for 2026-09-02 failed", log)
        self.assertIn("Input/output error", log)
        self.assertIn("1 of 3 reports were deleted (2026-09-01). "
                      "The remaining 1 were not attempted.", log)
        self.assertEqual(without(before, "2026-09-01"), snapshot(self.root))

    def failing_parent(self, date, error, active=lambda: True):
        """
        Patch os.lstat() to fail on the archive while one date is checked.

        Telling a mount point apart compares a date directory with its
        parent, the archive itself. The archive is examined at other
        times too, so it fails only after that one date directory was
        examined and before another date directory is. The parent is
        named either as the archive or as '<date>/..', the two forms
        os.path.ismount() has used across Python versions.
        """
        root = os.path.realpath(self.archive)
        target = os.path.join(root, date)
        parents = (root, os.path.join(target, os.pardir))
        real_lstat = os.lstat
        armed = []
        calls = []

        def fake_lstat(path, *args, **kwargs):
            path_text = os.fspath(path)
            if os.path.dirname(path_text) == root:
                armed[:] = [path_text == target]
            elif (path_text in parents and armed and armed[0]
                  and active()):
                calls.append(path_text)
                raise error
            return real_lstat(path, *args, **kwargs)
        return (mock.patch.object(storage.os, "lstat",
                                  side_effect=fake_lstat),
                contextlib.nullcontext(), calls)

    def test_an_unknown_mount_state_stops_both_modes(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        for error, cause in (
                (OSError(errno.EIO, "Input/output error"),
                 "Input/output error"),
                (PermissionError(errno.EACCES, "Permission denied"),
                 "Permission denied")):
            for argv in ([], ["--apply"]):
                lstat_patch, stat_patch, calls = self.failing_parent(
                    "2026-09-02", error)
                with self.subTest(cause=cause, argv=argv), lstat_patch, \
                        stat_patch, \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.prune(argv)

                    self.assertTrue(calls, "the mount check must run")
                    self.assertEqual(1, code)
                    self.assertIn("ERROR ai_digest.cli",
                                  log.replace(":", " "))
                    self.assertIn("2026-09-02", log)
                    self.assertIn(cause, log)
                    self.assertEqual("", output)
                    rmtree.assert_not_called()
                    self.assertEqual(before, snapshot(self.root))

    def test_a_recheck_with_an_unknown_mount_state_stops(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        listed = []
        real = cli.prunable_dates

        def listing(*args, **kwargs):
            listed.extend(real(*args, **kwargs))
            return list(listed)

        lstat_patch, stat_patch, _calls = self.failing_parent(
            "2026-09-02", OSError(errno.EIO, "Input/output error"),
            active=lambda: bool(listed))
        with mock.patch.object(cli, "prunable_dates", side_effect=listing), \
                lstat_patch, stat_patch:
            code, output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        self.assertEqual(list(self.DATES), listed)
        self.assertIn("deleted 2026-09-01", output)
        self.assertNotIn("deleted 2026-09-02", output)
        self.assertIn("deleting the report for 2026-09-02 failed", log)
        self.assertIn("Input/output error", log)
        self.assertIn("1 of 3 reports were deleted (2026-09-01). "
                      "The remaining 1 were not attempted.", log)
        self.assertEqual(without(before, "2026-09-01"), snapshot(self.root))

    def test_a_corrupt_or_missing_report_is_still_skipped(self):
        for name, content in (
                ("corrupt", "{"),
                ("mismatched", json.dumps({"date": "2026-01-01",
                                           "topics": [], "stats": {}})),
                ("bad structure", json.dumps({"date": "2026-09-02",
                                              "topics": "none"})),
                ("missing", None)):
            with self.subTest(case=name):
                for date in self.DATES:
                    shutil.rmtree(os.path.join(self.archive, date),
                                  ignore_errors=True)
                self.make("2026-09-01", "2026-09-03")
                broken = os.path.join(self.archive, "2026-09-02")
                os.makedirs(broken)
                if content is not None:
                    with open(os.path.join(broken, "report.json"), "w",
                              encoding="utf-8") as handle:
                        handle.write(content)
                before = snapshot(self.root)

                code, output, _errors, _log = self.prune([])
                self.assertEqual(0, code)
                self.assertEqual(["2026-09-01", "2026-09-03"],
                                 self.listed(output))

                code, output, _errors, _log = self.prune(["--apply"])
                self.assertEqual(0, code)
                self.assertIn("deleted 2 of 2 reports", output)
                self.assertEqual(without(before, "2026-09-01", "2026-09-03"),
                                 snapshot(self.root))

    def test_deep_nesting_and_a_lone_surrogate_are_not_listed(self):
        for name, content in corrupt_report_texts("2026-09-02").items():
            with self.subTest(case=name):
                for date in self.DATES:
                    shutil.rmtree(os.path.join(self.archive, date),
                                  ignore_errors=True)
                self.make("2026-09-01", "2026-09-03")
                broken = os.path.join(self.archive, "2026-09-02")
                os.makedirs(broken)
                with open(os.path.join(broken, "report.json"), "w",
                          encoding="ascii") as handle:
                    handle.write(content)
                before = snapshot(self.root)

                code, output, _errors, _log = self.prune([])
                self.assertEqual(0, code)
                self.assertEqual(["2026-09-01", "2026-09-03"],
                                 self.listed(output))
                self.assertEqual(before, snapshot(self.root))

    def test_an_unreadable_recheck_stops_after_what_was_deleted(self):
        self.make(*self.DATES)
        before = snapshot(self.root)
        listed = []
        real = cli.prunable_dates

        def listing(*args, **kwargs):
            listed.extend(real(*args, **kwargs))
            return list(listed)

        with mock.patch.object(cli, "prunable_dates", side_effect=listing), \
                mock.patch.object(storage, "open", create=True,
                                  side_effect=self.failing_open(
                                      "2026-09-02", "open",
                                      active=lambda: bool(listed))):
            code, output, _errors, log = self.prune(["--apply"])

        self.assertEqual(1, code)
        self.assertEqual(list(self.DATES), listed)
        self.assertIn("deleted 2026-09-01", output)
        self.assertNotIn("deleted 2026-09-02", output)
        self.assertIn("deleting the report for 2026-09-02 failed", log)
        self.assertIn("Permission denied", log)
        self.assertIn("1 of 3 reports were deleted (2026-09-01). "
                      "The remaining 1 were not attempted.", log)
        self.assertEqual(without(before, "2026-09-01"), snapshot(self.root))

    def test_render_still_reads_an_unreadable_report_as_missing(self):
        self.make("2026-09-02")
        directory = os.path.join(self.archive, "2026-09-02")
        before = snapshot(self.root)
        config = config_module.Config(data_dir=self.archive)
        args = cli.parse_args(["render", "2026-09-02"])
        with mock.patch.object(storage, "open", create=True,
                               side_effect=self.failing_open("2026-09-02",
                                                             "open")), \
                mock.patch.object(cli.compose_image, "compose") as compose, \
                self.assertLogs("ai_digest.cli", "ERROR") as logs:
            self.assertEqual(1, cli.command_render(args, config))

        compose.assert_not_called()
        self.assertIn("no stored report for 2026-09-02", logs.output[0])
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual(0, cli.command_render(args, config))
        self.assertTrue(os.path.isfile(os.path.join(directory,
                                                    "summary.png")))


class SettingScopeTest(PruneTestCase):
    """ V10: DATA_DIR alone, by the existing precedence. """

    BATCH = {"SUMMARIZER_BACKEND": "bogus", "MAX_TOPICS": "0",
             "LOOKBACK_HOURS": "soon", "AI_DIGEST_FONT_PATH": "/no/font",
             "SUMMARIZER_API_KEY": "test-key", "ANTHROPIC_API_KEY": "old",
             "NEWS_FEED_URLS": "http://insecure.test/feed"}

    def setUp(self):
        super().setUp()
        self.other = os.path.join(self.root, "other")
        make_report(self.other, "2026-09-02")
        self.make("2026-09-02")

    def check(self, chosen, **kwargs):
        before = snapshot(self.root)
        code, output, _errors, _log = self.prune(["--apply"], **kwargs)
        self.assertEqual(0, code)
        self.assertIn("archive: {0}".format(os.path.realpath(chosen)),
                      output)
        changed = os.path.join(os.path.relpath(chosen, self.root),
                               "2026-09-02")
        expected = {key: value for key, value in before.items()
                    if key != changed
                    and not key.startswith(changed + os.sep)}
        self.assertEqual(expected, snapshot(self.root))

    def test_the_environment_and_dotenv(self):
        self.check(self.other, environment=dict(self.BATCH,
                                                DATA_DIR=self.other),
                   data_dir=False)

    def test_dotenv_when_nothing_is_exported(self):
        self.check(self.other, dotenv=dict(self.BATCH, DATA_DIR=self.other),
                   data_dir=False)

    def test_the_environment_wins_over_dotenv(self):
        self.check(self.archive, environment={"DATA_DIR": self.archive},
                   dotenv={"DATA_DIR": self.other}, data_dir=False)

    def test_the_option_wins_and_is_trimmed(self):
        before = snapshot(self.root)
        code, output, _errors, log = self.prune(
            ["--apply", "--data-dir", "  {0}  ".format(self.archive)],
            environment=dict(self.BATCH, DATA_DIR=self.other),
            data_dir=False)

        self.assertEqual(0, code)
        self.assertIn("archive: {0}".format(os.path.realpath(self.archive)),
                      output)
        self.assertIn("command line overrides: data_dir=", log)
        self.assertEqual(without(before, "2026-09-02"), snapshot(self.root))

    def test_the_default_archive(self):
        base = os.path.join(self.root, "base")
        default = os.path.join(base, "data", "reports")
        make_report(default, "2026-09-02")
        with mock.patch.object(config_module, "BASE_DIR", base):
            self.check(default, environment=self.BATCH, data_dir=False)


class FixedDateTest(PruneTestCase):
    """ V11: the host's local date, read once at the start. """

    def test_a_clock_crossing_midnight_changes_nothing(self):
        # 2026-12-02 23:59:59 in Japan, then a day later.
        self.make("2026-09-03", "2026-09-04")
        first = datetime(2026, 12, 2, 14, 59, 59, tzinfo=timezone.utc)
        later = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
        code, output, _errors, _log = self.prune(
            ["--apply"], now=[first, later, later, later])

        self.assertEqual(0, code)
        self.assertEqual(["2026-09-03"], self.listed(output))
        self.assertTrue(os.path.isdir(
            os.path.join(self.archive, "2026-09-04")))

    def test_the_local_date_wins_over_utc(self):
        # 00:30 on 2026-12-02 in Japan is still 2026-12-01 in UTC.
        self.make("2026-09-03", "2026-09-04")
        code, output, _errors, _log = self.prune(
            [], now=datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc))

        self.assertEqual(0, code)
        self.assertEqual(["2026-09-03"], self.listed(output))
        self.assertIn("up to 2026-12-02", output)


class OfflineSmokeTest(PruneTestCase):
    """ V12: demo, list, prune and the viewer on one archive. """

    def main(self, argv):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"TZ": JAPAN}, clear=True), \
                mock.patch.object(config_module, "_dotenv_values",
                                  return_value={}), \
                mock.patch.object(config_module, "detect_font_path",
                                  return_value=None), \
                contextlib.redirect_stdout(output), \
                self.assertLogs("ai_digest", "INFO"):
            cli.logger.info("start")
            code = cli.main(argv + ["--data-dir", self.archive])
        return code, output.getvalue().split()

    def viewer(self):
        with mock.patch.dict(os.environ, {"DATA_DIR": self.archive},
                             clear=True), \
                mock.patch.object(config_module, "load_dotenv", None):
            if "app" in sys.modules:
                module = importlib.reload(sys.modules["app"])
            else:
                module = importlib.import_module("app")
        return module.app.test_client()

    def test_demo_list_prune_and_view(self):
        repository_data = os.path.join(config_module.BASE_DIR, "data")
        data_before = snapshot(repository_data)
        for date in ("2026-08-01", "2026-11-30"):
            self.assertEqual(0, self.main(["demo", "--date", date])[0])
        self.assertEqual((0, ["2026-11-30", "2026-08-01"]),
                         self.main(["list"]))
        before = snapshot(self.root)

        code, output, _errors, _log = self.prune([])
        self.assertEqual(0, code)
        self.assertEqual(["2026-08-01"], self.listed(output))
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual((0, ["2026-11-30", "2026-08-01"]),
                         self.main(["list"]))

        code, output, _errors, _log = self.prune(["--apply"])
        self.assertEqual(0, code)
        self.assertEqual((0, ["2026-11-30"]), self.main(["list"]))
        self.assertEqual(without(before, "2026-08-01"), snapshot(self.root))

        client = self.viewer()
        self.assertEqual(200, client.get("/reports/2026-11-30").status_code)
        self.assertEqual(200, client.get(
            "/reports/2026-11-30/image").status_code)
        self.assertEqual(404, client.get("/reports/2026-08-01").status_code)
        self.assertEqual(404, client.get(
            "/reports/2026-08-01/image").status_code)
        index = client.get("/").get_data(as_text=True)
        self.assertIn("2026-11-30", index)
        self.assertNotIn("2026-08-01", index)
        self.assertEqual(data_before, snapshot(repository_data))


class CleanCommandTest(PruneTestCase):
    """ clean: directories with invalid date names, apart from prune. """

    BATCH = SettingScopeTest.BATCH

    def clean(self, argv, **kwargs):
        """ Run cli.main(['clean', ...]) offline, as prune() runs prune. """
        return self.prune(argv, command="clean", **kwargs)

    def directories(self, *names, root=None):
        """ Create real directories, each holding a file. """
        for name in names:
            path = os.path.join(root or self.archive, name)
            os.makedirs(path)
            with open(os.path.join(path, "file.txt"), "wb") as handle:
                handle.write(b"content")

    def sentinel(self):
        with open(os.path.join(self.outside, "sentinel.txt"), "rb") as handle:
            return handle.read()

    def expected_output(self, names, apply):
        lines = ["archive: {0}".format(os.path.realpath(self.archive)),
                 "invalid date directories: {0}".format(len(names))]
        lines += ["  {0}".format(name) for name in names]
        if apply:
            lines += ["deleted {0}".format(name) for name in names]
            lines.append("deleted {0} of {0} directories".format(len(names)))
        else:
            lines.append("dry run: nothing was deleted. Add --apply to "
                         "delete the {0} directories listed.".format(
                             len(names)))
        return "\n".join(lines) + "\n"

    def assert_usage_error(self, argv):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), \
                self.assertRaises(SystemExit) as stop:
            cli.parse_args(argv)
        self.assertEqual(2, stop.exception.code)
        self.assertIn("usage:", errors.getvalue())

    def test_clean_options(self):
        args = cli.parse_args(["clean"])
        self.assertFalse(args.apply)
        self.assertFalse(args.verbose)
        self.assertIsNone(args.data_dir)
        self.assertIs(cli.command_clean, args.handler)
        self.assertIs(cli.load_clean_config, args.loader)
        self.assertFalse(hasattr(args, "keep_days"))
        self.assertTrue(cli.parse_args(["clean", "--apply"]).apply)
        self.assertTrue(cli.parse_args(["clean", "--verbose"]).verbose)

        for argv, present, absent in (
                (["clean", "--help"],
                 ("--apply", "--data-dir", "--verbose"), ("--keep-days",)),
                (["--help"], ("clean", "prune"), ())):
            with self.subTest(argv=argv):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), \
                        self.assertRaises(SystemExit) as stop:
                    cli.parse_args(argv)
                self.assertEqual(0, stop.exception.code)
                for text in present:
                    self.assertIn(text, output.getvalue())
                for text in absent:
                    self.assertNotIn(text, output.getvalue())

        for argv in (["clean", "--keep-days", "90"],
                     ["clean", "--invalid-dates"], ["clean", "extra"],
                     ["prune", "--invalid-dates"], ["prune-invalid-dates"]):
            with self.subTest(argv=argv):
                self.assert_usage_error(argv)

        for flag in ("-v", "--version"):
            output = io.StringIO()
            with contextlib.redirect_stdout(output), \
                    self.assertRaises(SystemExit) as stop:
                cli.parse_args([flag])
            self.assertEqual(0, stop.exception.code)
            self.assertEqual(__version__, output.getvalue().strip())

    def test_valid_dates_and_reserved_names_are_kept(self):
        self.make("0001-01-01", "2024-02-29", "2026-09-01", "2026-12-04",
                  "2027-01-01", "9999-12-31")
        os.makedirs(os.path.join(self.archive, "2026-10-01"))
        self.directories("2026-10-02")
        with open(os.path.join(self.archive, "2026-10-02", "report.json"),
                  "w", encoding="utf-8") as handle:
            handle.write("{")
        self.directories(".ai-digest-staging-x", ".ai-digest-backup-x",
                         "2026-02-31", "unknown")
        before = snapshot(self.root)

        code, output, _errors, _log = self.clean(["--apply"])

        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(["2026-02-31", "unknown"],
                                              True), output)
        self.assertEqual(without(before, "2026-02-31", "unknown"),
                         snapshot(self.root))

    def test_clean_preview_and_apply(self):
        os.makedirs(os.path.join(self.archive, "2026-02-31"))
        os.makedirs(os.path.join(self.archive, "2026-13-01"))
        with open(os.path.join(self.archive, "2026-13-01", "report.json"),
                  "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.directories("unknown")
        self.make("2026-12-01")
        names = ["2026-02-31", "2026-13-01", "unknown"]
        before = snapshot(self.root)

        code, output, _errors, _log = self.clean([])
        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(names, False), output)
        self.assertEqual(before, snapshot(self.root))

        code, output, _errors, _log = self.clean(["--apply"])
        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(names, True), output)
        self.assertEqual(without(before, *names), snapshot(self.root))
        self.assertEqual(b"must never change", self.sentinel())

    def test_clean_keeps_files_and_links(self):
        archive = self.archive
        with open(os.path.join(archive, "notes"), "wb") as handle:
            handle.write(b"file")
        with open(os.path.join(archive, ".gitkeep"), "wb") as handle:
            handle.write(b"")
        os.mkfifo(os.path.join(archive, "fifo"))
        self.directories("outside-dir", root=self.outside)
        os.symlink(os.path.join(self.outside, "outside-dir"),
                   os.path.join(archive, "dir-link"))
        os.symlink(os.path.join(self.outside, "sentinel.txt"),
                   os.path.join(archive, "file-link"))
        os.symlink(os.path.join(self.root, "missing"),
                   os.path.join(archive, "dangling"))
        self.directories("unknown")
        os.symlink(self.outside, os.path.join(archive, "unknown", "out"))
        os.symlink(os.path.join(self.outside, "sentinel.txt"),
                   os.path.join(archive, "unknown", "sentinel-link"))
        outside_before = snapshot(self.outside)
        links = {name: os.readlink(os.path.join(archive, name))
                 for name in ("dir-link", "file-link", "dangling")}

        code, output, _errors, _log = self.clean(["--apply"])

        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(["unknown"], True), output)
        self.assertEqual([".gitkeep", "dangling", "dir-link", "fifo",
                          "file-link", "notes"], sorted(os.listdir(archive)))
        for name, target in links.items():
            self.assertEqual(target, os.readlink(os.path.join(archive, name)))
        self.assertTrue(stat.S_ISFIFO(
            os.lstat(os.path.join(archive, "fifo")).st_mode))
        with open(os.path.join(archive, "notes"), "rb") as handle:
            self.assertEqual(b"file", handle.read())
        self.assertEqual(outside_before, snapshot(self.outside))

    def test_clean_mount_boundaries(self):
        archive = os.path.realpath(self.archive)
        self.directories("bind", "child", "file-mount", "share",
                         "share-safe", "plain", "device", "inode")
        os.makedirs(os.path.join(archive, "child", "nested"))
        data = mount_table(archive, os.path.join(archive, "bind"),
                           os.path.join(archive, "child", "nested"),
                           os.path.join(archive, "file-mount", "file.txt"),
                           os.path.join(archive, "share"))
        before = snapshot(self.root)

        with mountinfo_open(lambda: data), \
                mount_points(archive, {"device": "device",
                                       "inode": "inode"}):
            code, output, _errors, _log = self.clean([])
            self.assertEqual(0, code)
            self.assertEqual(["plain", "share-safe"], self.listed(output))
            self.assertEqual(before, snapshot(self.root))

            code, output, _errors, _log = self.clean(["--apply"])

        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(["plain", "share-safe"], True),
                         output)
        self.assertEqual(without(before, "plain", "share-safe"),
                         snapshot(self.root))
        self.assertEqual(b"must never change", self.sentinel())

    def test_clean_mountinfo_failure(self):
        self.directories("unknown", "work")
        before = snapshot(self.root)
        for failure, cause in (
                (PermissionError(errno.EACCES, "Permission denied"),
                 "Permission denied"),
                (FileNotFoundError(errno.ENOENT, "No such file"),
                 "No such file"),
                (b"malformed record\n", "invalid /proc/self/mountinfo")):
            def read_table(failure=failure):
                if isinstance(failure, OSError):
                    raise failure
                return failure
            for argv in ([], ["--apply"]):
                with self.subTest(cause=cause, argv=argv), \
                        mountinfo_open(read_table), \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.clean(argv)

                    self.assertEqual(1, code)
                    self.assertEqual("", output)
                    self.assertIn("ERROR:ai_digest.cli:cannot read the "
                                  "archive", log)
                    self.assertIn("unknown", log)
                    self.assertIn(cause, log)
                    self.assertNotIn("Traceback", log)
                    rmtree.assert_not_called()
                    self.assertEqual(before, snapshot(self.root))

    def test_clean_archive_and_inspection_failure(self):
        missing = os.path.join(self.root, "missing")
        afile = os.path.join(self.root, "afile")
        with open(afile, "wb") as handle:
            handle.write(b"x")
        self.directories("a-first", "z-late")
        archive = os.path.realpath(self.archive)
        before = snapshot(self.root)
        real_lstat = os.lstat

        def lstat_failing(target, error):
            def fake_lstat(path, *args, **kwargs):
                if os.fspath(path) == target:
                    raise error
                return real_lstat(path, *args, **kwargs)
            return mock.patch.object(storage.os, "lstat",
                                     side_effect=fake_lstat)

        denied = PermissionError(errno.EACCES, "Permission denied")
        broken = OSError(errno.EIO, "Input/output error")
        cases = [
            ("missing", ["--data-dir", missing], contextlib.nullcontext(),
             "No such file"),
            ("file", ["--data-dir", afile], contextlib.nullcontext(),
             "Not a directory")]
        for error in (denied, broken):
            cases += [
                ("scandir", [], mock.patch.object(storage.os, "scandir",
                                                  side_effect=error),
                 error.strerror),
                ("candidate", [], lstat_failing(
                    os.path.join(archive, "a-first"), error),
                 error.strerror),
                ("root", [], lstat_failing(archive, error), error.strerror),
                ("late", [], lstat_failing(
                    os.path.join(archive, "z-late"), error),
                 error.strerror)]
        for label, extra, failure, cause in cases:
            for argv in ([], ["--apply"]):
                with self.subTest(case=label, cause=cause, argv=argv), \
                        failure, \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.clean(
                        argv + (extra or ["--data-dir", self.archive]),
                        data_dir=False)

                    self.assertEqual(1, code)
                    self.assertEqual("", output)
                    self.assertIn("ERROR:ai_digest.cli:cannot read the "
                                  "archive", log)
                    self.assertIn(cause, log)
                    if label in ("candidate", "root"):
                        self.assertIn("a-first", log)
                    if label == "late":
                        self.assertIn("z-late", log)
                    self.assertNotIn("Traceback", log)
                    rmtree.assert_not_called()
                self.assertEqual(before, snapshot(self.root))
        self.assertFalse(os.path.lexists(missing))

    def test_clean_stops_on_removal_failure(self):
        archive = os.path.realpath(self.archive)
        real_rmtree = shutil.rmtree

        def failing_rmtree(path, *args, **kwargs):
            if os.path.basename(path) == "b":
                raise OSError(errno.EIO, "Input/output error")
            return real_rmtree(path, *args, **kwargs)

        data = mount_table()
        mounted_b = mount_table(os.path.join(archive, "b"))
        for label, cause, patches in (
                ("rmtree", "Input/output error",
                 lambda: (mountinfo_open(lambda: data),
                          mock.patch.object(storage.shutil, "rmtree",
                                            side_effect=failing_rmtree))),
                ("recheck", "no longer names an invalid date directory",
                 lambda: (mountinfo_open(mock.Mock(side_effect=(
                              data, data, data, data, mounted_b))),
                          mock.patch.object(storage.shutil, "rmtree",
                                            wraps=real_rmtree)))):
            with self.subTest(case=label):
                self.directories("a", "b", "c")
                before = snapshot(self.root)
                table, removal = patches()
                with table, removal as rmtree:
                    code, output, _errors, log = self.clean(["--apply"])

                self.assertEqual(1, code)
                self.assertEqual(
                    "archive: {0}\ninvalid date directories: 3\n  a\n  b\n"
                    "  c\ndeleted a\n".format(archive), output)
                self.assertIn(
                    "ERROR:ai_digest.cli:deleting the directory b failed, "
                    "and it may be partly deleted: ", log)
                self.assertIn(cause, log)
                self.assertIn(". Before the failure, 1 of 3 directories were "
                              "deleted (a). The remaining 1 were not "
                              "attempted.",
                              log)
                attempted = [os.path.basename(call.args[0])
                             for call in rmtree.call_args_list]
                self.assertEqual(["a", "b"] if label == "rmtree" else ["a"],
                                 attempted)
                self.assertEqual(without(before, "a"), snapshot(self.root))
                real_rmtree(os.path.join(archive, "b"))
                real_rmtree(os.path.join(archive, "c"))

    def test_clean_refuses_root(self):
        alias = os.path.join(self.root, "alias")
        os.symlink("/", alias)
        for data_dir in ("/", alias):
            for argv in ([], ["--apply"]):
                with self.subTest(data_dir=data_dir, argv=argv), \
                        mock.patch.object(storage.os,
                                          "scandir") as scandir, \
                        mock.patch.object(storage.shutil,
                                          "rmtree") as rmtree:
                    code, output, _errors, log = self.clean(
                        argv + ["--data-dir", data_dir], data_dir=False)

                    self.assertEqual(1, code)
                    self.assertEqual("", output)
                    self.assertIn("ERROR:ai_digest.cli:cannot read the "
                                  "archive", log)
                    self.assertIn("filesystem root", log)
                    scandir.assert_not_called()
                    rmtree.assert_not_called()

    def test_clean_resolves_parent_after_symlink(self):
        for source in ("absolute option", "relative option",
                       "environment", "dotenv"):
            with self.subTest(source=source), \
                    tempfile.TemporaryDirectory(dir=self.root) as workspace:
                srv = os.path.join(workspace, "srv")
                live = os.path.join(workspace, "mnt", "digests", "live")
                intended = os.path.join(workspace, "mnt", "digests",
                                        "reports")
                wrong = os.path.join(srv, "reports")
                os.makedirs(live)
                self.directories("unknown", "2026-12-04", root=intended)
                self.directories("unknown", "2026-12-04", root=wrong)
                os.symlink(live, os.path.join(srv, "current"))
                path = os.path.join(srv, "current", "..", "reports")
                argv, kwargs = [], {}
                if source.endswith("option"):
                    chosen = (os.path.relpath(srv, workspace)
                              + "/current/../reports"
                              if source == "relative option" else path)
                    argv = ["--data-dir", chosen]
                    kwargs = {"environment": {"DATA_DIR": os.path.join(
                                  workspace, "missing", "..", "reports")},
                              "dotenv": {"DATA_DIR": "bad\x00path"}}
                elif source == "environment":
                    kwargs = {"environment": {"DATA_DIR": path}}
                else:
                    kwargs = {"dotenv": {"DATA_DIR": path}}
                before = snapshot(self.root)
                removed = os.path.relpath(
                    os.path.join(intended, "unknown"), self.root)
                after = {key: value for key, value in before.items()
                         if key != removed
                         and not key.startswith(removed + os.sep)}
                cwd = os.getcwd()
                try:
                    os.chdir(workspace)
                    for apply, expected in ((False, before), (True, after)):
                        options = argv + (["--apply"] if apply else [])
                        with mock.patch.object(
                                config_module, "_resolve_data_dir",
                                wraps=config_module._resolve_data_dir) \
                                as resolve:
                            code, output, _errors, _log = self.clean(
                                options, data_dir=False, **kwargs)
                            if source.endswith("option"):
                                resolve.assert_not_called()
                        self.assertEqual(0, code)
                        lines = self.expected_output(
                            ["unknown"], apply).splitlines()
                        lines[0] = "archive: " + os.path.realpath(intended)
                        self.assertEqual("\n".join(lines) + "\n", output)
                        self.assertEqual(expected, snapshot(self.root))
                finally:
                    os.chdir(cwd)

    def test_clean_refuses_unresolved_archive_components(self):
        self.directories("unknown")
        file_path = os.path.join(self.root, "file")
        with open(file_path, "wb") as handle:
            handle.write(b"not a directory")
        dangling = os.path.join(self.root, "dangling")
        os.symlink(os.path.join(self.root, "missing"), dangling)
        loop = os.path.join(self.root, "loop")
        os.symlink(loop, loop)
        before = snapshot(self.root)
        real_stat = os.stat
        cases = [
            (os.path.join(self.root, name, "..", "archive"), None)
            for name in ("missing", "file", "dangling", "loop")]
        cases.extend([
            (file_path, None),
            (self.archive, PermissionError(errno.EACCES, "Permission denied")),
            (self.archive, OSError(errno.EIO, "Input/output error")),
            (os.path.join(self.root, "bad\x00path", "..", "archive"), None)])

        for path, failure in cases:
            def checked_stat(target, *args, **kwargs):
                if target == path and failure is not None:
                    raise failure
                return real_stat(target, *args, **kwargs)

            sources = (("option",) if "\x00" in path
                       else ("option", "environment"))
            for source in sources:
                kwargs = ({"environment": {"DATA_DIR": path}}
                          if source == "environment" else {})
                for apply in (False, True):
                    argv = ["--apply"] if apply else []
                    if source == "option":
                        argv += ["--data-dir", path]
                    with self.subTest(path=path, failure=failure,
                                      source=source, apply=apply), \
                            mock.patch.object(storage.os, "stat",
                                              side_effect=checked_stat), \
                            mock.patch.object(storage.shutil,
                                              "rmtree") as rmtree:
                        code, output, errors, log = self.clean(
                            argv, data_dir=False, **kwargs)
                        self.assertEqual(1, code)
                        self.assertEqual("", output)
                        self.assertIn(
                            "ERROR:ai_digest.cli:cannot read the archive",
                            log)
                        self.assertNotIn("Traceback", errors + log)
                        rmtree.assert_not_called()
                    self.assertEqual(before, snapshot(self.root))

    def test_clean_refuses_bind_mounted_root(self):
        self.directories("unknown")
        before = snapshot(self.root)
        real_stat = os.stat
        root_stat = real_stat("/")

        def same_root(path, *args, **kwargs):
            if path == self.archive:
                return root_stat
            return real_stat(path, *args, **kwargs)

        for argv in ([], ["--apply"]):
            with self.subTest(argv=argv), \
                    mock.patch.object(storage.os, "stat",
                                      side_effect=same_root), \
                    mock.patch.object(storage.os, "scandir") as scandir, \
                    mock.patch.object(storage.shutil, "rmtree") as rmtree:
                code, output, _errors, log = self.clean(argv)
                self.assertEqual(1, code)
                self.assertEqual("", output)
                self.assertIn("ERROR:ai_digest.cli:cannot read the archive",
                              log)
                self.assertIn("filesystem root", log)
                scandir.assert_not_called()
                rmtree.assert_not_called()
            self.assertEqual(before, snapshot(self.root))

    def test_clean_escapes_names(self):
        names = ["new\nline", "tab\tname", "esc\x1bname", "back\\slash",
                 "日本語", " spaced ", os.fsdecode(b"bad\xff")]
        for name in names:
            os.makedirs(os.path.join(self.archive, name))
        self.make("2026-12-01")
        shown = {"new\nline": r"'new\nline'", "tab\tname": r"'tab\tname'",
                 "esc\x1bname": r"'esc\x1bname'",
                 "back\\slash": r"'back\\slash'", "日本語": "日本語",
                 " spaced ": " spaced ",
                 os.fsdecode(b"bad\xff"): r"'bad\udcff'"}
        ordered = [shown[name] for name in sorted(names)]
        before = snapshot(self.root)

        code, output, _errors, _log = self.clean([])
        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(ordered, False), output)
        self.assertEqual(len(names) + 3, len(output.splitlines()))
        self.assertEqual(before, snapshot(self.root))

        code, output, _errors, _log = self.clean(["--apply"])
        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(ordered, True), output)
        self.assertEqual(["2026-12-01"], os.listdir(self.archive))

    def test_clean_escapes_archive_override(self):
        basename = "archive\nforged\t\x1b\\name"
        archive = os.path.join(self.root, basename)
        self.directories("unknown", "2026-12-04", root=archive)
        before = snapshot(self.root)
        after = before.copy()
        del after[os.path.join(basename, "unknown")]
        del after[os.path.join(basename, "unknown", "file.txt")]
        archive_line = "archive: " + ascii(os.path.realpath(archive))
        log_prefix = "INFO:ai_digest.cli:command line overrides: data_dir="
        log_line = log_prefix + ascii(os.path.abspath(archive))
        argv = ["--data-dir", archive]

        for apply, expected_tree in ((False, before), (True, after)):
            with self.subTest(apply=apply):
                options = argv + (["--apply"] if apply else [])
                code, output, _errors, log = self.clean(options,
                                                        data_dir=False)

                self.assertEqual(0, code)
                expected_lines = self.expected_output(
                    ["unknown"], apply).splitlines()
                expected_lines[0] = archive_line
                self.assertEqual("\n".join(expected_lines) + "\n", output)
                self.assertEqual([log_line], [
                    line for line in log.splitlines()
                    if line.startswith(log_prefix)])
                self.assertNotIn("archive\nforged", log)
                self.assertNotIn("\t", log)
                self.assertNotIn("\x1b", log)
                self.assertNotIn(archive, log)
                self.assertEqual(expected_tree, snapshot(self.root))

    def test_clean_empty_and_repeat(self):
        for argv in ([], ["--apply"]):
            code, output, _errors, _log = self.clean(argv)
            self.assertEqual(0, code)
            self.assertEqual(self.expected_output([], bool(argv)), output)
        self.assertEqual([], os.listdir(self.archive))

        self.directories("unknown")
        self.make("2026-12-01")
        code, output, _errors, _log = self.clean(["--apply"])
        self.assertEqual(0, code)
        self.assertEqual(self.expected_output(["unknown"], True), output)
        after = snapshot(self.root)
        for argv in ([], ["--apply"]):
            code, output, _errors, _log = self.clean(argv)
            self.assertEqual(0, code)
            self.assertEqual(self.expected_output([], bool(argv)), output)
            self.assertEqual(after, snapshot(self.root))

    def test_clean_scope_and_no_clock(self):
        other = os.path.join(self.root, "other")
        base = os.path.join(self.root, "base")
        default = os.path.join(base, "data", "reports")
        for root in (self.archive, other, default):
            self.directories("unknown", root=root)
        trimmed = "  {0}  ".format(self.archive)
        for label, chosen, kwargs in (
                ("environment", other,
                 {"environment": dict(self.BATCH, DATA_DIR=other)}),
                ("dotenv", other,
                 {"dotenv": dict(self.BATCH, DATA_DIR=other)}),
                ("environment over dotenv", self.archive,
                 {"environment": {"DATA_DIR": self.archive},
                  "dotenv": {"DATA_DIR": other}}),
                ("option", self.archive,
                 {"environment": dict(self.BATCH, DATA_DIR=other),
                  "argv": ["--data-dir", trimmed]}),
                ("default", default, {"environment": self.BATCH})):
            argv = ["--apply"] + kwargs.pop("argv", [])
            before = snapshot(self.root)
            changed = os.path.join(os.path.relpath(chosen, self.root),
                                   "unknown")
            with self.subTest(case=label), \
                    mock.patch.object(config_module, "BASE_DIR", base), \
                    mock.patch.object(cli, "_host_date",
                                      side_effect=AssertionError("clock")), \
                    mock.patch("socket.socket",
                               side_effect=AssertionError("network")), \
                    mock.patch("socket.create_connection",
                               side_effect=AssertionError("network")):
                # Detect any clock read through the empty side effect.
                code, output, _errors, _log = self.clean(
                    argv, now=[], data_dir=False, **kwargs)

                self.assertEqual(0, code)
                self.assertEqual(
                    "archive: {0}\n".format(os.path.realpath(chosen)),
                    output.splitlines(True)[0])
                self.assertEqual(
                    {key: value for key, value in before.items()
                     if key != changed
                     and not key.startswith(changed + os.sep)},
                    snapshot(self.root))


if __name__ == "__main__":
    unittest.main()
