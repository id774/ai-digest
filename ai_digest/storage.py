#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# ai_digest/storage.py: Report persistence
#
#  Description:
#  Reports are stored on the file system, one directory per day, so that
#  no database is required and the archive can be inspected, backed up
#  or served by any web server:
#
#      <DATA_DIR>/<YYYY-MM-DD>/report.json   metadata and topics
#      <DATA_DIR>/<YYYY-MM-DD>/summary.png   composite daily image
#      <DATA_DIR>/<YYYY-MM-DD>/topic-N.png   topic illustrations
#
#  This module computes all application paths. It also validates the date
#  strings it receives, because they arrive from URL
#  path segments in the Flask viewer and must never escape DATA_DIR.
#
#  A report is built in a staging directory beside the archive dates,
#  through publication_workspace(), and is only made visible under
#  <DATA_DIR>/<date> once every artifact it needs is written. Publishing
#  a date that already holds a complete report moves the previous tree
#  aside first, so that a failure while putting the new one in place can
#  restore it. The previous tree is discarded only once the new one has
#  taken its place. Neither directory is named like a date, so neither
#  is ever listed or served as a report of its own.
#
#  Old reports are removed only on an explicit request, through
#  prunable_dates() and remove_report(). Only a real date directory
#  directly under DATA_DIR whose report.json is a regular file that
#  load_report() accepts counts as a report. A mount at or below a
#  date directory, including a bind mount, excludes that entire report.
#  Linux mountinfo must be readable for the mount check. Symbolic links
#  are never followed during deletion.
#
#  Cleaning invalid date directories uses prunable_invalid_dates() and
#  remove_invalid_date_directory(), keeping valid date names, staging
#  and backup directories, links and mount boundaries. It does not
#  inspect report.json and refuses the filesystem root.
#  The clean guard also refuses a bind mount of the filesystem root
#  and an unresolved archive path.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - See requirements.txt (config.py supplies the topic limit)
#
#  Version History:
#  v2.0 2026-12-13
#       Reject excessively nested or non-UTF-8-encodable stored reports as
#       corrupt.
#  v1.9 2026-12-04
#       Select and remove invalid date directories with mount protection.
#  v1.8 2026-12-03
#       Read and format stored UTC collection windows and prune old reports
#       on request, protecting mount boundaries including bind mounts.
#  v1.7 2026-11-07
#       Reject non-ASCII digit dates, reports above six topics and summary
#       images outside their directory, all incompatible changes to what is read.
#  v1.6 2026-09-23
#       Copy only report.json and its referenced topic images, resolved
#       report-local, into a re-render staging directory, never the rest.
#  v1.5 2026-09-12
#       Reject stored topic field types that downstream renderers cannot consume.
#  v1.4 2026-09-06
#       Publish reports atomically and reject impossible calendar dates.
#  v1.3 2026-08-19
#       Reject a report whose stored date does not match its directory.
#  v1.2 2026-08-11
#       Treat a syntactically valid report with an invalid structure as
#       corrupt instead of letting it raise while the viewer loads it.
#  v1.1 2026-08-02
#       Anchor the date pattern so that a trailing newline no longer
#       passes validation.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import contextlib
import errno
import json
import logging
import os
import re
import shutil
import stat
import tempfile
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple

from ai_digest import Topic
from config import MAX_REPORT_TOPICS

logger = logging.getLogger(__name__)

# Report directories are named after their date and nothing else. The
# pattern is anchored with \A and \Z rather than ^ and $, because $ also
# matches in front of a trailing newline, which would let a date built
# from a URL segment name a directory of its own. The digits are spelled
# [0-9] because \d also matches the digits of other scripts, such as the
# full width ones, which must not name an archive directory.
DATE_PATTERN = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")

REPORT_FILENAME = "report.json"
SUMMARY_FILENAME = "summary.png"

# Staging and backup directories live beside the date directories, under
# DATA_DIR, so that publishing them is a same-filesystem rename rather
# than a cross-filesystem copy. Both prefixes start with a character
# DATE_PATTERN never matches, and neither is a plain YYYY-MM-DD name, so
# list_dates() and every date-validated lookup pass over them.
STAGING_PREFIX = ".ai-digest-staging-"
BACKUP_PREFIX = ".ai-digest-backup-"


class ReportPublicationError(RuntimeError):
    """ Raised when a staged report cannot be published as a whole. """


def is_valid_date(date: str) -> bool:
    """
    Return True when the string names a real Gregorian calendar date.

    The exact YYYY-MM-DD shape is checked first, anchored so that a
    trailing newline or a path traversal segment cannot pass. Only a
    string with that shape is then parsed for calendar validity, so a
    date that merely looks right - '2026-02-31', a non-leap
    '2026-02-29', an out-of-range month - is refused as well.
    """
    if not DATE_PATTERN.match(date):
        return False
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def report_dir(data_dir: str, date: str) -> str:
    """
    Return the directory of one report.

    Raises:
        ValueError: The date is not in YYYY-MM-DD form. This also
            prevents path traversal through crafted URLs.
    """
    if not is_valid_date(date):
        raise ValueError("invalid report date: {0}".format(date))
    return os.path.join(data_dir, date)


def report_local_asset_path(directory: str, name: str) -> Optional[str]:
    """
    Return the path of a report-local asset, or None when name does
    not name one directly inside directory.

    Every asset this application itself ever writes into a report
    directory - report.json, the summary image, a topic illustration,
    the standalone HTML and its stylesheet - is a bare file name with
    no path separator, sitting directly in that directory. A stored
    topic 'image' or a URL path segment naming one is untrusted by the
    time it reaches here, whether it came from report.json, a crafted
    request, or a symlink already sitting in the directory some other
    way: an absolute path, a name carrying a path separator, and a
    symlink that resolves outside directory are all refused the same
    way a missing file is, rather than joined and opened on the
    caller's behalf.

    Args:
        directory: Directory of one stored report, as report_dir()
            returns it.
        name: File name to resolve directly inside it.

    Returns:
        The path of the asset, unresolved, or None when name is not a
        bare file name, does not exist, or resolves (symlinks
        included) outside directory.
    """
    if not name or os.path.basename(name) != name:
        return None
    candidate = os.path.join(directory, name)
    if not os.path.isfile(candidate):
        return None
    if os.path.dirname(os.path.realpath(candidate)) != os.path.realpath(
            directory):
        return None
    return candidate


def ensure_report_dir(data_dir: str, date: str) -> str:
    """ Create and return the directory of one report. """
    path = report_dir(data_dir, date)
    os.makedirs(path, exist_ok=True)
    return path


def write_report_json(directory: str, date: str, topics: List[Topic],
                      stats: Optional[Dict[str, Any]] = None) -> str:
    """
    Write report.json directly into an existing directory.

    Unlike save_report(), the caller supplies the directory itself,
    which is what lets a report be built in a staging directory instead
    of the final archive location.

    Args:
        directory: Directory report.json is written into.
        date: Report date in YYYY-MM-DD form, stored inside the file.
        topics: Topics to store, in display order.
        stats: Optional counters describing the run, stored as is.

    Returns:
        The path of the written JSON file.
    """
    path = os.path.join(directory, REPORT_FILENAME)
    payload = {
        "date": date,
        "topics": [topic.to_dict() for topic in topics],
        "stats": stats or {},
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return path


def save_report(data_dir: str, date: str, topics: List[Topic],
                stats: Optional[Dict[str, Any]] = None) -> str:
    """
    Write report.json for one day directly under <data_dir>/<date>.

    Args:
        data_dir: Root directory of the archive.
        date: Report date in YYYY-MM-DD form.
        topics: Topics to store, in display order.
        stats: Optional counters describing the run, stored as is.

    Returns:
        The path of the written JSON file.
    """
    return write_report_json(ensure_report_dir(data_dir, date), date, topics,
                             stats)


def _remove_best_effort(path: str) -> None:
    """ Delete a staging or backup directory, logging rather than raising. """
    try:
        shutil.rmtree(path)
    except OSError as error:
        logger.warning("could not remove %s: %s", path, error)


def _publish(staging_dir: str, final_dir: str, date: str) -> None:
    """
    Replace final_dir with the complete staging_dir, as a whole.

    A date that is not yet published is a plain rename. One that is
    already published is moved aside under a backup name first, so that
    a failure renaming the new tree into place can restore it. The old
    tree is discarded only once the new one has taken its place.

    Raises:
        ReportPublicationError: The new report could not be published.
            When the previous report existed, the exception says whether
            it was restored.
    """
    if not os.path.exists(final_dir):
        try:
            os.rename(staging_dir, final_dir)
        except OSError as error:
            _remove_best_effort(staging_dir)
            raise ReportPublicationError(
                "could not publish the new report for {0}: {1}".format(
                    date, error)) from error
        return

    data_dir = os.path.dirname(final_dir)
    backup_dir = os.path.join(data_dir, "{0}{1}-{2}".format(
        BACKUP_PREFIX, date, os.path.basename(staging_dir)))
    try:
        os.rename(final_dir, backup_dir)
    except OSError as error:
        _remove_best_effort(staging_dir)
        raise ReportPublicationError(
            "could not move the existing report for {0} aside: {1}".format(
                date, error)) from error

    try:
        os.rename(staging_dir, final_dir)
    except OSError as error:
        try:
            os.rename(backup_dir, final_dir)
        except OSError as rollback_error:
            raise ReportPublicationError(
                "publishing the report for {0} failed ({1}), and the "
                "previous report could not be restored ({2}). "
                "It is kept at {3}.".format(date, error, rollback_error,
                               backup_dir)) from rollback_error
        _remove_best_effort(staging_dir)
        raise ReportPublicationError(
            "publishing the report for {0} failed and the previous report "
            "was restored: {1}".format(date, error)) from error
    else:
        _remove_best_effort(backup_dir)


@contextlib.contextmanager
def publication_workspace(data_dir: str, date: str) -> Iterator[str]:
    """
    Yield an empty staging directory to build one report in.

    The directory is created beside the date directories, on the same
    file system as DATA_DIR, so that publishing it is a rename rather
    than a cross-filesystem copy. Its name never matches DATE_PATTERN,
    so it is invisible to list_dates() and to every date-validated
    lookup even while the block below is still running.

    On a clean exit of the block, the staging directory replaces
    <data_dir>/<date> as a whole: a date not yet published appears for
    the first time, and one that already holds a complete report is
    replaced by it, with no artifact of the previous report left
    standing. Raising out of the block leaves an existing final report
    exactly as it was and removes the staging directory on a best
    effort basis. That cleanup failure never replaces the original
    error.

    Args:
        data_dir: Root directory of the archive.
        date: Report date in YYYY-MM-DD form.

    Yields:
        The path of the staging directory to build the report in.

    Raises:
        ValueError: The date is not in YYYY-MM-DD form.
        ReportPublicationError: The complete staging directory could
            not be published.
    """
    final_dir = report_dir(data_dir, date)
    os.makedirs(data_dir, exist_ok=True)
    staging_dir = tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=data_dir)
    try:
        yield staging_dir
    except Exception:
        _remove_best_effort(staging_dir)
        raise
    else:
        _publish(staging_dir, final_dir, date)


def copy_existing_report(data_dir: str, date: str, staging_dir: str) -> None:
    """
    Copy a stored report's authoritative files into a staging directory.

    Used by 're-render' to bring report.json and the topic illustrations
    it references, of an already published report, into a staging
    directory, without ever reading from or writing to the final
    directory while the derived artifacts are being rebuilt. Only those
    files are copied: a stale summary.png, index.html, style.css or any
    other leftover file the stored directory happens to hold is not
    carried into the rebuild, since compose_image.compose() and
    build.write_report_html() write their own replacements afterwards.
    A topic 'image' report_local_asset_path() does not resolve to a
    file directly inside the report directory is skipped, the same way
    a corrupt one would be.

    Args:
        data_dir: Root directory of the archive.
        date: Report date in YYYY-MM-DD form.
        staging_dir: Existing, empty staging directory to copy into.

    Raises:
        ValueError: The date is not in YYYY-MM-DD form.
    """
    source_dir = report_dir(data_dir, date)
    names = [REPORT_FILENAME]
    report = load_report(data_dir, date)
    if report is not None:
        for topic in report["topics"]:
            if topic.image and report_local_asset_path(
                    source_dir, topic.image):
                names.append(topic.image)
    for name in names:
        source_path = os.path.join(source_dir, name)
        if os.path.isfile(source_path):
            shutil.copy2(source_path, os.path.join(staging_dir, name))


def _is_valid_topic_payload(data: Dict[str, Any]) -> bool:
    """
    Return True when a stored topic dict has types Topic.from_dict() and
    the renderers built on it can consume.

    Every field here is optional: a payload missing one is accepted so
    that Topic.from_dict()'s own defaults still apply. A field that is
    present, including one explicitly set to null, is checked against
    the type the renderer requires - 'image' is the only field allowed
    to be null, since Topic.image itself is Optional[str]. What is not
    checked is any semantic property such as length, emptiness or
    content: that validation belongs to the analyzer, not to this
    defensive reader.
    """
    if "category" in data and not isinstance(data["category"], str):
        return False

    if "title" in data and not isinstance(data["title"], str):
        return False

    if "bullets" in data:
        bullets = data["bullets"]
        if not isinstance(bullets, list):
            return False
        if not all(isinstance(bullet, str) for bullet in bullets):
            return False

    if "sources" in data:
        sources = data["sources"]
        if not isinstance(sources, list):
            return False
        for source in sources:
            if not isinstance(source, dict):
                return False
            if "title" in source and not isinstance(source["title"], str):
                return False
            if "url" in source and not isinstance(source["url"], str):
                return False

    if "image" in data and data["image"] is not None \
            and not isinstance(data["image"], str):
        return False

    if "image_credit" in data and not isinstance(data["image_credit"], str):
        return False

    return True


def load_report(data_dir: str, date: str) -> Optional[Dict[str, Any]]:
    """
    Read one report.

    Returns:
        A dictionary with the keys 'date', 'topics' as Topic objects and
        'stats', or None when the report does not exist, is corrupt or
        cannot be read.
    """
    try:
        return _read_report(data_dir, date)
    except OSError:
        return None


def _read_report(data_dir: str, date: str) -> Optional[Dict[str, Any]]:
    """
    Read one report as load_report() does, raising a failure to read it.

    A missing or corrupt report, or a report.json that is not a regular
    file, is None, exactly as for load_report(). Only an error examining,
    opening or reading report.json is raised, for prune, which must not
    take a report it could not read for one that is not there.

    Raises:
        OSError: report.json could not be examined, opened or read.
    """
    try:
        path = os.path.join(report_dir(data_dir, date), REPORT_FILENAME)
    except ValueError:
        return None
    # os.path.isfile() would treat a stat() failure, such as EIO or a
    # permission error, as an absent file. Only absence is treated as None
    # here.
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
    except (FileNotFoundError, NotADirectoryError):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    topics = payload.get("topics", [])
    stats = payload.get("stats", {})
    stored_date = payload.get("date", date)
    if (not isinstance(topics, list)
            or not all(isinstance(item, dict) for item in topics)
            or not isinstance(stats, dict)
            or not isinstance(stored_date, str)
            or stored_date != date):
        return None
    try:
        json.dumps({"date": stored_date, "topics": topics, "stats": stats},
                   ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        return None
    if not all(_is_valid_topic_payload(item) for item in topics):
        return None
    if len(topics) > MAX_REPORT_TOPICS:
        # The summary image draws at most this many cards, so a longer
        # report could never be shown consistently. The entire report is
        # rejected rather than truncated to fit.
        logger.warning("report %s holds %d topics, above the limit of %d",
                       date, len(topics), MAX_REPORT_TOPICS)
        return None
    try:
        loaded_topics = [Topic.from_dict(item) for item in topics]
    except (AttributeError, TypeError, ValueError):
        return None
    return {
        "date": stored_date,
        "topics": loaded_topics,
        "stats": stats,
    }


def _stored_utc_datetime(value: Any) -> Optional[datetime]:
    """ Return a stored ISO 8601 string as a UTC datetime, or None. """
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.utcoffset() != timedelta(0):
        return None
    return moment


def format_utc(moment: datetime) -> str:
    """
    Return an instant of a stored window as a report shows it.

    The zone is named rather than converted, so the text reads the same
    wherever the HTML is opened or the image is drawn, and it stops at
    seconds while the stored value keeps its full precision. Shared by
    the HTML and the summary image, so both show the same text.
    """
    moment = moment.astimezone(timezone.utc)
    return "{0:04d}-{1:02d}-{2:02d} {3:02d}:{4:02d}:{5:02d} UTC".format(
        moment.year, moment.month, moment.day, moment.hour, moment.minute,
        moment.second)


def stored_collection_window(stats: Dict[str, Any]
                             ) -> Optional[Tuple[datetime, datetime]]:
    """
    Return the collection window a report's statistics record, or None.

    'run' records collection_start and collection_end beside
    lookback_hours. They are trusted for display only when both are UTC
    datetimes and lie exactly lookback_hours apart. A report written
    before they existed, a demo report, or statistics edited into
    disagreement yield None, so the caller can show a valid length
    alone, never an instant inferred from the rest. The statistics
    themselves are left as they are.
    """
    if stats.get("model") == "demo":
        return None
    hours = stats.get("lookback_hours")
    if not isinstance(hours, int) or isinstance(hours, bool) or hours < 1:
        return None
    start = _stored_utc_datetime(stats.get("collection_start"))
    end = _stored_utc_datetime(stats.get("collection_end"))
    if start is None or end is None:
        return None
    try:
        if end - start != timedelta(hours=hours):
            return None
    except OverflowError:
        return None
    return start, end


def list_dates(data_dir: str) -> List[str]:
    """ Return every stored report date, newest first. """
    if not os.path.isdir(data_dir):
        return []
    dates = [
        name for name in os.listdir(data_dir)
        if is_valid_date(name)
        and os.path.isfile(os.path.join(data_dir, name, REPORT_FILENAME))
    ]
    return sorted(dates, reverse=True)


def _mount_points() -> List[bytes]:
    """
    Read mount points in the current Linux mount namespace.

    Keep paths as filesystem bytes and undo the kernel's path escapes
    exactly once. A missing, unreadable or malformed mount table is an
    error, not evidence that a directory has no mounts.
    """
    try:
        with open("/proc/self/mountinfo", "rb") as handle:
            data = handle.read()
    except OSError as error:
        raise OSError("cannot read /proc/self/mountinfo: {0}".format(
            error)) from error

    if not data or not data.endswith(b"\n"):
        raise OSError("invalid /proc/self/mountinfo: incomplete mount table")

    escapes = {b"040": b" ", b"011": b"\t", b"012": b"\n",
               b"134": b"\\"}
    points = []
    for number, line in enumerate(data[:-1].split(b"\n"), 1):
        fields = line.split(b" ")
        try:
            separator = fields.index(b"-", 6)
            # The kernel can emit an empty mount source.
            if (separator + 4 != len(fields)
                    or not all(fields[:separator + 2])
                    or not fields[separator + 3]
                    or not fields[0].isdigit()
                    or not fields[1].isdigit()
                    or not re.fullmatch(rb"[0-9]+:[0-9]+", fields[2])
                    or not fields[4].startswith(b"/")):
                raise ValueError("invalid mount record")
            for field in (fields[3], fields[4]):
                if (b"\x00" in field or b"\t" in field
                        or re.search(rb"\\(?!040|011|012|134)", field)):
                    raise ValueError("invalid mount path")
            point = re.sub(rb"\\(040|011|012|134)",
                           lambda match: escapes[match.group(1)], fields[4])
        except ValueError as error:
            raise OSError("invalid /proc/self/mountinfo at line {0}: {1}"
                          .format(number, error)) from error
        points.append(point)
    return points


def _has_mount_at_or_below(path: str) -> bool:
    """ Return True when path or any of its descendants is mounted. """
    directory = os.fsencode(path)
    prefix = directory + b"/"
    return any(point == directory or point.startswith(prefix)
               for point in _mount_points())


def _is_identified_report(root: str, name: str) -> bool:
    """
    Return True when root/name is a report prune may remove.

    root/name must be a real directory holding a regular report.json
    that reads as load_report() reads it. A mount at or below that
    directory excludes the entire report before its contents are read.
    lstat() checks the directory, its parent and report.json. Mountinfo
    also catches bind mounts and nested mounts. A name that has
    disappeared or a corrupt report is not a candidate. A failure to
    examine the report or determine its mount state is raised with the
    date, since the archive cannot then be judged safely.

    Raises:
        OSError: The report, its parent or report.json could not be
            examined or read, or mountinfo could not be read or parsed.
    """
    path = os.path.join(root, name)
    try:
        entry = os.lstat(path)
        if not stat.S_ISDIR(entry.st_mode):
            return False
        # Tell a mount point apart as os.path.ismount() does, by its
        # device and inode against its parent, the archive. ismount()
        # reads a failure to examine either as "not a mount point".
        parent = os.lstat(root)
        if entry.st_dev != parent.st_dev or entry.st_ino == parent.st_ino:
            return False
        if _has_mount_at_or_below(path):
            return False
        report = os.lstat(os.path.join(path, REPORT_FILENAME))
        if not stat.S_ISREG(report.st_mode):
            return False
        return _read_report(root, name) is not None
    except FileNotFoundError:
        return False
    except OSError as error:
        raise OSError("cannot examine the report for {0}: {1}".format(
            name, error)) from error


def prunable_dates(data_dir: str, today: date,
                   keep_days: int) -> List[str]:
    """
    Return the dates of the stored reports older than keep_days, oldest
    first.

    A report dated d is returned when (today - d).days >= keep_days, so
    the keep_days most recent calendar days, today included, and any
    later date are kept, whatever the gaps between stored dates. Only
    what _is_identified_report() accepts is returned: staging and
    backup directories, links, files, reports with mounts at or below
    their date directory, and anything that does not read as a report
    are never candidates. Nothing is changed.

    Args:
        data_dir: The archive. Its real directory is what is examined.
        today: The host's local date, fixed by the caller for the run.
        keep_days: Calendar days kept, one or more. A value beyond the
            date range simply keeps every report.

    Raises:
        OSError: The archive or an entry could not be examined, or the
            mount state of a possible report could not be determined.
    """
    root = os.path.realpath(data_dir)
    with os.scandir(root) as entries:
        names = sorted(entry.name for entry in entries)
    dates = []
    for name in names:
        if not is_valid_date(name):
            continue
        age = (today - datetime.strptime(name, "%Y-%m-%d").date()).days
        if age >= keep_days and _is_identified_report(root, name):
            dates.append(name)
    return dates


def remove_report(data_dir: str, date: str) -> None:
    """
    Remove the whole directory of one stored report.

    The date and mount state are examined again just before removal.
    A report with a mount at or below it is refused as a whole, as is
    one that no longer reads as a report. shutil.rmtree() removes a
    link inside the directory as a link, without following it. The
    archive's mount layout must stay unchanged during the command.
    A failure partway through can leave the directory partly removed.
    Nothing is restored or retried.

    Raises:
        RuntimeError: The date no longer names a removable report.
        OSError: The directory or its mount state could not be
            examined, or the directory could not be removed.
    """
    root = os.path.realpath(data_dir)
    if not is_valid_date(date) or not _is_identified_report(root, date):
        raise RuntimeError(
            "{0} no longer names a stored report in {1}. "
            "It was not removed.".format(date, root))
    shutil.rmtree(os.path.join(root, date))


def _clean_root(data_dir: str) -> str:
    """
    Return the real path of the archive to clean, refusing the
    filesystem root, including bind mounts, and unresolved paths.

    Check the original path through stat() before using its real path,
    so that missing or non-directory components cannot be skipped.

    Raises:
        RuntimeError: The archive names the filesystem root or contains NUL.
        OSError: The original path cannot be resolved to a directory, or
            either filesystem identity cannot be read.
    """
    try:
        root = os.path.realpath(data_dir)
        if root != "/":
            archive = os.stat(data_dir)
            if not stat.S_ISDIR(archive.st_mode):
                raise NotADirectoryError(
                    errno.ENOTDIR, os.strerror(errno.ENOTDIR), data_dir)
            filesystem_root = os.stat("/")
            if (archive.st_dev != filesystem_root.st_dev
                    or archive.st_ino != filesystem_root.st_ino):
                return root
    except ValueError as error:
        raise RuntimeError("cannot resolve the archive {0}: {1}".format(
            data_dir, error)) from error
    raise RuntimeError(
        "{0} resolves to the filesystem root, which is never "
        "cleaned".format(data_dir))


def _is_invalid_date_directory(root: str, name: str) -> bool:
    """
    Return True when root/name is a directory clean may remove.

    The name must fail is_valid_date() and start with neither the
    staging nor the backup prefix. lstat() must show a real directory
    on the archive's device with an inode other than the archive's,
    and mountinfo must show no mount at or below it. Its contents,
    report.json included, are never read. A name that has disappeared
    is not a candidate.

    Raises:
        OSError: The directory or the archive could not be examined, or
            mountinfo could not be read or parsed.
    """
    if is_valid_date(name) or name.startswith((STAGING_PREFIX,
                                               BACKUP_PREFIX)):
        return False
    path = os.path.join(root, name)
    try:
        entry = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as error:
        raise OSError("cannot examine the directory {0}: {1}".format(
            name, error)) from error
    if not stat.S_ISDIR(entry.st_mode):
        return False
    try:
        parent = os.lstat(root)
        if entry.st_dev != parent.st_dev or entry.st_ino == parent.st_ino:
            return False
        return not _has_mount_at_or_below(path)
    except OSError as error:
        raise OSError("cannot examine the directory {0}: {1}".format(
            name, error)) from error


def prunable_invalid_dates(data_dir: str) -> List[str]:
    """
    Return the names of the directories with invalid date names directly
    under the archive, in sorted order.

    A name qualifies when it is not a valid ASCII YYYY-MM-DD calendar
    date, does not start with the staging or backup prefix, and names a
    real directory that is neither a mount point nor holds a mount at
    or below it. Valid dates, including future ones, files, links and
    reserved directories are never returned, and report.json is not
    read. A name that disappears while it is examined is left out.
    Nothing is changed.

    Args:
        data_dir: The archive. Its real directory is what is examined.

    Raises:
        RuntimeError: The archive resolves to the filesystem root.
        OSError: The archive or an entry could not be examined, or the
            mount state of an entry could not be determined.
    """
    root = _clean_root(data_dir)
    with os.scandir(root) as entries:
        names = sorted(entry.name for entry in entries)
    return [name for name in names if _is_invalid_date_directory(root, name)]


def remove_invalid_date_directory(data_dir: str, name: str) -> None:
    """
    Remove one whole directory with an invalid date name.

    name must be a single directory name, neither empty nor '.' or
    '..', with no '/' or NUL in it. It is used as given, never
    normalized. Its eligibility and mount state are examined again,
    as prunable_invalid_dates() examines them, just before removal.
    shutil.rmtree() removes a link inside the directory as a link,
    without following it. A failure partway through can leave the
    directory partly removed. Nothing is restored or retried.

    Raises:
        RuntimeError: The archive resolves to the filesystem root, name
            is not a single directory name, or it no longer names a
            removable directory.
        OSError: The directory or its mount state could not be
            examined, or the directory could not be removed.
    """
    root = _clean_root(data_dir)
    if (name in ("", os.curdir, os.pardir) or os.sep in name
            or "\x00" in name):
        raise RuntimeError(
            "{0} is not a single directory name in {1}. "
            "Nothing was removed.".format(name, root))
    if not _is_invalid_date_directory(root, name):
        raise RuntimeError(
            "{0} no longer names an invalid date directory in {1}. It was not "
            "removed.".format(name, root))
    shutil.rmtree(os.path.join(root, name))


def summary_image_path(data_dir: str, date: str) -> Optional[str]:
    """
    Return the composite image path, or None when it is not served.

    The image is a report-local asset like any other: it must be a file
    directly inside the report directory, and a symlink that leads
    outside that directory is refused the same way a missing file is.
    """
    try:
        directory = report_dir(data_dir, date)
    except ValueError:
        return None
    return report_local_asset_path(directory, SUMMARY_FILENAME)
