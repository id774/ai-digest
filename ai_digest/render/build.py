#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# ai_digest/render/build.py: Static HTML rendering
#
#  Description:
#  This module renders a stored report into a standalone HTML file using
#  the same Jinja2 templates as the Flask viewer. The file is written
#  next to the report data as index.html, so that a day can be published
#  by copying its directory to any static web server, or opened directly
#  from the file system when no server is running.
#
#  The Flask application does not depend on this module's batch rendering.
#  It renders the same templates on demand and imports only with_local_images
#  from here, which validates local image references before display. Batch
#  rendering exists only to make the archive self contained.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Jinja2 (installed together with Flask)
#
#  Version History:
#  v1.4 2026-12-03
#       Require the stylesheet before publishing standalone report HTML.
#  v1.3 2026-12-02
#       Show the recorded UTC start and end of the collection window, which
#       the viewer shares through collection_period().
#  v1.2 2026-11-07
#       Show a topic image only when it is a file inside its report directory,
#       an incompatible change to which stored image paths are displayed.
#  v1.1 2026-08-02
#       Register the safe_url filter used by the source links.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import errno
import logging
import os
import shutil
import stat
from dataclasses import replace
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ai_digest import Topic, category_color, safe_url
from ai_digest.render import STATIC_DIR, TEMPLATE_DIR
from ai_digest.storage import (format_utc, report_local_asset_path,
                               stored_collection_window)

logger = logging.getLogger(__name__)


def collection_period(stats: Dict[str, Any]) -> Optional[str]:
    """
    Return the collection window a report records, as display text.

    None when stored_collection_window() does not vouch for the start
    and the end, in which case nothing beyond the statistics is shown.
    Registered as a template global here and by the viewer, so both
    describe the period with the same words.
    """
    window = stored_collection_window(stats)
    if window is None:
        return None
    start, end = window
    return "{0} から {1} まで（{2} 時間）".format(
        format_utc(start), format_utc(end), stats["lookback_hours"])


def create_environment() -> Environment:
    """
    Return the Jinja2 environment shared by every renderer.

    Autoescaping is enabled because topic titles and bullets come from
    a language model reading arbitrary web pages. Escaping alone does
    not make a source link safe to click, so the safe_url filter is
    registered here and applied to every href the templates emit.
    """
    environment = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(["html"]),
    )
    environment.globals["category_color"] = category_color
    environment.globals["collection_period"] = collection_period
    environment.filters["safe_url"] = safe_url
    return environment


def with_local_images(directory: str, topics: List[Topic]) -> List[Topic]:
    """
    Return the topics with every image that is not report-local removed.

    A stored topic image comes from report.json and is not trusted: it
    is kept only when report_local_asset_path() resolves it to a file
    directly inside the report directory. Any other topic is returned
    with no image, so the page omits that picture and keeps the rest.
    The given topics, and the stored report, are left unchanged.

    Args:
        directory: Directory of the report the topics belong to.
        topics: Topics as loaded from the stored report.
    """
    return [
        topic if not topic.image
        or report_local_asset_path(directory, topic.image)
        else replace(topic, image=None)
        for topic in topics
    ]


def render_report(date: str, topics: List[Topic], stats: Dict[str, Any],
                  standalone: bool = True) -> str:
    """
    Render the HTML of one report.

    Args:
        date: Report date in YYYY-MM-DD form.
        topics: Topics of the report, in display order.
        stats: Counters describing the run, shown in the footer.
        standalone: When True, asset URLs point at files sitting next to
            the HTML instead of the Flask routes.

    Returns:
        The rendered HTML document.
    """
    template = create_environment().get_template("report.html")
    return template.render(date=date, topics=topics, stats=stats,
                           standalone=standalone)


def write_report_html(report_dir: str, date: str, topics: List[Topic],
                      stats: Dict[str, Any]) -> str:
    """
    Write index.html and its required stylesheet into a report directory.

    Returns:
        The path of the written HTML file.

    Raises:
        OSError: An artifact could not be written or the required stylesheet
            is unavailable or is not a regular file.
    """
    stylesheet = os.path.join(STATIC_DIR, "style.css")
    if not stat.S_ISREG(os.stat(stylesheet).st_mode):
        raise OSError(errno.EINVAL, "stylesheet is not a regular file",
                      stylesheet)

    html = render_report(date, with_local_images(report_dir, topics), stats,
                         standalone=True)
    output_path = os.path.join(report_dir, "index.html")
    with open(output_path, "w", encoding="utf-8") as handle:
        handle.write(html)

    shutil.copyfile(stylesheet, os.path.join(report_dir, "style.css"))

    logger.info("rendered report HTML at %s", output_path)
    return output_path
