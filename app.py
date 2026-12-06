#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# app.py: Flask viewer of ai-digest
#
#  Description:
#  This module serves the reports produced by cli.py. It is read-only:
#  no route collects data or calls a summarization endpoint, so the web
#  process needs neither an endpoint credential nor outbound network
#  access, and a slow or failing batch cannot affect the site. Its
#  configuration is resolved independently of the batch's, through
#  config.py's load_viewer_config(), so a broken or missing batch
#  setting cannot stop this process from starting either.
#
#  Routes:
#      /                          list of the stored report dates
#      /reports/<date>            report of one day, rendered from JSON
#      /reports/<date>/image      composite summary PNG of that day
#      /reports/<date>/assets/<f> file from that report directory
#                                 for topic illustrations
#      /healthz                   liveness probe for process managers
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Usage:
#      flask --app app run --debug
#      gunicorn app:app --bind 0.0.0.0:${PORT}
#      python app.py
#
#  Options:
#  - None. The viewer takes no command line option. DATA_DIR and PORT
#    configure it, through the environment or .env. They are the only
#    settings config.py resolves for the viewer, so a batch-only
#    setting - malformed, missing or a superseded name - cannot stop
#    it from starting.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Flask 3.x
#
#  Version History:
#  v1.5 2026-12-02
#       Show the UTC collection window a report records, as the standalone
#       HTML does.
#  v1.4 2026-11-07
#       Omit a topic image that is not inside its report directory and serve
#       the summary image only from there, so such references are not shown.
#  v1.3 2026-09-23
#       Serve a report asset only when it resolves directly inside its
#       report directory, symlinks included, not merely past a path check.
#  v1.2 2026-09-06
#       Load only viewer settings instead of batch configuration.
#  v1.1 2026-08-02
#       Register the safe_url filter used by the source links.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import os

from flask import Flask, abort, render_template, send_from_directory

from ai_digest import category_color, safe_url
from ai_digest.render import STATIC_DIR, TEMPLATE_DIR
from ai_digest.render.build import collection_period, with_local_images
from ai_digest.storage import (is_valid_date, list_dates, load_report,
                               report_dir, report_local_asset_path,
                               summary_image_path)
from config import load_viewer_config

config = load_viewer_config()

app = Flask(__name__, template_folder=TEMPLATE_DIR, static_folder=STATIC_DIR)

# Templates render both here and in the batch renderer, so the color
# helper, the collection period, the link guard and the standalone
# switch have to be defined for both.
app.jinja_env.globals["category_color"] = category_color
app.jinja_env.globals["collection_period"] = collection_period
app.jinja_env.globals["standalone"] = False
app.jinja_env.filters["safe_url"] = safe_url


@app.route("/")
def index():
    """ Show every stored report date, newest first. """
    return render_template("index.html", dates=list_dates(config.data_dir))


@app.route("/reports/<date>")
def report(date: str):
    """ Show one daily report. """
    stored = load_report(config.data_dir, date)
    if stored is None:
        abort(404)
    topics = with_local_images(report_dir(config.data_dir, date),
                               stored["topics"])
    return render_template("report.html", date=stored["date"],
                           topics=topics, stats=stored["stats"])


@app.route("/reports/<date>/image")
def report_image(date: str):
    """ Serve the composite summary image of one day. """
    path = summary_image_path(config.data_dir, date)
    if path is None:
        abort(404)
    return send_from_directory(os.path.dirname(path),
                               os.path.basename(path))


@app.route("/reports/<date>/assets/<path:filename>")
def report_asset(date: str, filename: str):
    """
    Serve a file from that report directory. Templates use it for topic
    illustrations.

    report_local_asset_path() is what actually decides the file served:
    it re-resolves filename directly inside the report directory,
    symlinks included, so send_from_directory rejecting a lexical
    escape in the request path is not the only thing standing between a
    request and a file outside it. The date itself is validated before
    it is turned into a path.
    """
    if not is_valid_date(date):
        abort(404)
    directory = report_dir(config.data_dir, date)
    if not os.path.isdir(directory):
        abort(404)
    if report_local_asset_path(directory, filename) is None:
        abort(404)
    return send_from_directory(directory, filename)


@app.route("/healthz")
def healthz():
    """ Return a plain text liveness response. """
    return "ok", 200, {"Content-Type": "text/plain; charset=utf-8"}


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=config.port)
