#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# ai_digest/render/compose_image.py: Daily summary image
#
#  Description:
#  This module draws the single PNG that summarizes a day of AI news and
#  papers. The layout follows the infographic style requested for the
#  project:
#
#      - header with the report date, a one line description of the
#        scope and a label in the upper right corner
#      - legend mapping every category of the day to its color
#      - grid of numbered cards, each with a headline, an illustration,
#        the topic bullet points and the URL of the primary source
#      - footer with the metadata of the run and a disclaimer
#
#  The image is composed directly with Pillow instead of screenshotting
#  an HTML page with a headless browser. That keeps the runtime
#  dependencies light, at the cost of a layout that has to be computed
#  here rather than by a CSS engine.
#
#  The image includes fixed Japanese labels and may include Japanese
#  topic text, so a CJK capable font is required. See
#  ai_digest.images.fallback for how the font is resolved.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Pillow
#
#  Version History:
#  v1.6 2026-12-03
#       Show an unknown period for invalid non-demo collection lengths.
#  v1.5 2026-12-02
#       Name the recorded UTC start and end of the collection window instead
#       of the hours before now when a report records them.
#  v1.4 2026-09-23
#       Show a safe demo period and data-source label, refusing a stored
#       decompression bomb, an unsafe image path, or a malformed citation.
#  v1.3 2026-08-24
#       Make fixed summary-image attribution backend-neutral so plain
#       reports are not described as AI-generated.
#  v1.2 2026-08-04
#       Choose the legend entries before drawing them, so that a row too narrow for every
#       category drops the trailing ones instead of the leading, most important ones.
#  v1.1 2026-08-03
#       Name the configured look back window in the header and the
#       footer instead of always announcing 24 hours.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import logging
import os
import re
import warnings
from datetime import datetime
from typing import List, Optional, Tuple
from urllib.parse import urlparse

from PIL import Image, ImageDraw

from ai_digest import Topic, category_color
from ai_digest.images.fallback import load_font, text_size, wrap_text
from ai_digest.storage import format_utc, report_local_asset_path

# Canvas geometry. The canvas is fixed so that every daily image has the
# same proportions and can be posted or archived without rescaling.
CANVAS_WIDTH = 1536
CANVAS_HEIGHT = 1024
MARGIN = 24
HEADER_HEIGHT = 118
FOOTER_HEIGHT = 96
CARD_GAP = 18
GRID_COLUMNS = 3

# Colors of the surrounding chrome.
BACKGROUND_COLOR = "#e8ecf1"
CARD_COLOR = "#ffffff"
BORDER_COLOR = "#c7d0da"
TEXT_COLOR = "#1a1a1a"
SUBTEXT_COLOR = "#4a5560"

LABEL_TEXT = "AI DIGEST"
HEADER_SUBTITLE = "過去 {0} 時間の AI 関連論文・ニュースを収集・整理"
HEADER_SUBTITLE_DEMO = "デモサンプルの AI 関連論文・ニュースを収集・整理"
# Subtitle and footer period of a report that records the UTC start and
# end of its window. They name the window itself, so a past report date
# is not described as the hours before the moment it was drawn. The
# subtitle leaves out the scope sentence to keep the legend its room.
HEADER_SUBTITLE_WINDOW = "収集期間: {0} 〜 {1}（{2} 時間）"
PERIOD_TEXT = "過去 {0} 時間"
PERIOD_TEXT_WINDOW = "{0} 時間"
PERIOD_TEXT_DEMO = "デモサンプル"
HEADER_SUBTITLE_UNKNOWN = "収集期間: 不明"
PERIOD_TEXT_UNKNOWN = "不明"
# Footer entries that carry no per-report value, unlike the データソース
# and 対象期間 entries _draw_footer() computes fresh every time.
FOOTER_STATIC_ITEMS = (
    ("整理方法", "公開情報の収集・整理"),
    ("目的", "研究・技術動向の把握"),
)
DISCLAIMER = (
    "留意事項: 本資料は公開情報を収集・整理した参考情報です。"
    "重要な判断に際しては、原典となる一次情報を確認してください。"
)

# Look back window announced when the caller does not say which one the
# collectors used. It matches LOOKBACK_HOURS in config.py. lookback_hours
# is None, rather than this default, for a demo report because a demo
# report has no collection window to display.
DEFAULT_LOOKBACK_HOURS = 24

# A non-demo report whose recorded length cannot be used for display.
UNKNOWN_LOOKBACK_HOURS = 0

# Data source label shown when no topic carries a usable source, which
# is not a state a live or demo report should ever actually reach, but
# is still a value _data_source_label() can return.
DATA_SOURCE_NONE = "公開情報"
DATA_SOURCE_ARXIV = "arXiv"
DATA_SOURCE_NEWS = "公開ニュース"
DATA_SOURCE_BOTH = "arXiv・公開ニュース"

# Height of the strip at the bottom of a card that carries the source
# URL, so that a reader can reach the original material from the image
# alone.
SOURCE_STRIP_HEIGHT = 26

# Categories the legend lists at most, and the space one entry needs
# beyond its label for the color swatch and the gap after it.
LEGEND_MAX_ENTRIES = 6
LEGEND_ENTRY_PADDING = 44

logger = logging.getLogger(__name__)


def _display_url(url: str) -> str:
    """
    Return the URL as shown on a card.

    The scheme and a leading 'www.' carry no information at this size
    and are dropped, and a trailing slash is removed. Truncation to the
    available width is left to the caller, which knows the font.
    """
    shortened = re.sub(r"^https?://(www\.)?", "", url.strip())
    return shortened.rstrip("/")


def _data_source_label(topics: List[Topic]) -> str:
    """
    Name what kind of source the report's topics actually cite.

    Derived from citation hostnames rather than fixed, so an arXiv-only
    or news-only report is not described as drawing from both: a
    hostname of arxiv.org, or a subdomain of it, counts as arXiv, and
    every other absolute http or https citation counts as public news.
    A stored source URL is only ever checked here as a string - a
    report predating stricter validation, or edited by hand, can still
    hold one urlparse() itself refuses, such as a malformed IPv6
    literal - and one is skipped like a blank hostname rather than
    letting the ValueError end the render.
    """
    has_arxiv = False
    has_news = False
    for topic in topics:
        for source in topic.sources:
            try:
                hostname = (urlparse(source.get("url", "")).hostname
                           or "").lower()
            except ValueError:
                continue
            if not hostname:
                continue
            if hostname == "arxiv.org" or hostname.endswith(".arxiv.org"):
                has_arxiv = True
            else:
                has_news = True
    if has_arxiv and has_news:
        return DATA_SOURCE_BOTH
    if has_arxiv:
        return DATA_SOURCE_ARXIV
    if has_news:
        return DATA_SOURCE_NEWS
    return DATA_SOURCE_NONE


def _legend_entries(draw: ImageDraw.ImageDraw, categories: List[str],
                    font, right: int,
                    left_limit: int) -> List[Tuple[str, int]]:
    """
    Return the legend entries that fit, each with its width.

    The row is right aligned, so which entries fit has to be decided
    before the first one is drawn. Laying them out from the right and
    stopping once the row is full drops the leading categories, and
    those belong to the most important topics of the day, so the
    trailing ones are removed instead.
    """
    shown = list(categories[:LEGEND_MAX_ENTRIES])
    widths = [text_size(draw, name, font)[0] + LEGEND_ENTRY_PADDING
              for name in shown]
    while shown and right - sum(widths) < left_limit:
        shown.pop()
        widths.pop()
    return list(zip(shown, widths))


def _period_texts(lookback_hours: Optional[int],
                  window: Optional[Tuple[datetime, datetime]]
                  ) -> Tuple[str, str]:
    """
    Return the header subtitle and the footer period of one report.

    A demo report, lookback_hours None, names the sample. An invalid
    non-None length names an unknown period. A report that records its
    window names the UTC start and end, and the length. One that
    records only a valid length keeps the text it always had.
    """
    if lookback_hours is None:
        return HEADER_SUBTITLE_DEMO, PERIOD_TEXT_DEMO
    if (not isinstance(lookback_hours, int)
            or isinstance(lookback_hours, bool) or lookback_hours < 1):
        return HEADER_SUBTITLE_UNKNOWN, PERIOD_TEXT_UNKNOWN
    if window is None:
        return (HEADER_SUBTITLE.format(lookback_hours),
                PERIOD_TEXT.format(lookback_hours))
    start, end = window
    return (HEADER_SUBTITLE_WINDOW.format(format_utc(start), format_utc(end),
                                          lookback_hours),
            PERIOD_TEXT_WINDOW.format(lookback_hours))


def _draw_header(draw: ImageDraw.ImageDraw, date: str,
                 topics: List[Topic], font_path: Optional[str],
                 subtitle: str) -> None:
    """
    Draw the title, the subtitle and the category legend.

    subtitle is the first text _period_texts() returns, so the header
    and the footer describe the period from the same values.
    """
    title_font = load_font(font_path, 40)
    subtitle_font = load_font(font_path, 18)
    legend_font = load_font(font_path, 17)
    label_font = load_font(font_path, 22)

    year, month, day = date.split("-")
    title = "{0}年{1}月{2}日 AI ダイジェスト".format(year, month, day)
    draw.text((MARGIN, MARGIN - 4), title, font=title_font, fill=TEXT_COLOR)
    draw.text((MARGIN, MARGIN + 48), subtitle, font=subtitle_font,
              fill=SUBTEXT_COLOR)
    subtitle_end = MARGIN + text_size(draw, subtitle, subtitle_font)[0]

    # Label badge in the upper right corner.
    label_width, label_height = text_size(draw, LABEL_TEXT, label_font)
    badge_right = CANVAS_WIDTH - MARGIN
    badge_left = badge_right - label_width - 28
    draw.rectangle([(badge_left, MARGIN - 6),
                    (badge_right, MARGIN + label_height + 12)],
                   fill="#12181f")
    draw.text((badge_left + 14, MARGIN + 1), LABEL_TEXT, font=label_font,
              fill="#ffffff")

    # Legend listing every distinct category, right aligned below the
    # badge so that it never collides with the title.
    categories: List[str] = []
    for topic in topics:
        if topic.category not in categories:
            categories.append(topic.category)

    # Entries are drawn right to left and stop before the subtitle, so
    # a day with many categories drops the least important ones instead
    # of overprinting the text on its left.
    cursor = badge_right
    for category, width in reversed(_legend_entries(
            draw, categories, legend_font, badge_right, subtitle_end + 24)):
        cursor -= width
        draw.rectangle([(cursor, MARGIN + 54), (cursor + 16, MARGIN + 70)],
                       fill=category_color(category))
        draw.text((cursor + 24, MARGIN + 52), category, font=legend_font,
                  fill=SUBTEXT_COLOR)


def _draw_footer(draw: ImageDraw.ImageDraw, font_path: Optional[str],
                 period: str, source_label: str) -> None:
    """
    Draw the metadata strip and the disclaimer.

    period is the second text _period_texts() returns, which names the
    sample for a demo report instead of asserting a number of hours.
    source_label is derived from what the report's topics actually
    cite, so an arXiv-only or news-only report is not described as
    drawing from both.
    """
    label_font = load_font(font_path, 16)
    value_font = load_font(font_path, 18)
    note_font = load_font(font_path, 14)

    items = (
        ("データソース", source_label),
        ("対象期間", period),
    ) + FOOTER_STATIC_ITEMS

    top = CANVAS_HEIGHT - FOOTER_HEIGHT
    draw.rectangle([(MARGIN, top), (CANVAS_WIDTH - MARGIN, top + 58)],
                   fill=CARD_COLOR, outline=BORDER_COLOR)

    column_width = (CANVAS_WIDTH - 2 * MARGIN) // len(items)
    for index, (label, value) in enumerate(items):
        left = MARGIN + index * column_width + 20
        draw.text((left, top + 8), label, font=label_font, fill=SUBTEXT_COLOR)
        draw.text((left, top + 30), value, font=value_font, fill=TEXT_COLOR)
        if index > 0:
            divider = MARGIN + index * column_width
            draw.line([(divider, top + 8), (divider, top + 50)],
                      fill=BORDER_COLOR)

    draw.text((MARGIN, top + 68), DISCLAIMER, font=note_font,
              fill=SUBTEXT_COLOR)


def _paste_illustration(canvas: Image.Image, path: str, box) -> None:
    """
    Paste a topic illustration, cropped to fill the given box.

    The aspect ratio is preserved and the overflowing part is cut, which
    keeps the grid regular whatever the shape of the scraped image. A
    stored file gets the same decompression bomb guard the resolver
    applies when it first scrapes an image: Pillow only warns, rather
    than raising, below twice MAX_IMAGE_PIXELS, and simplefilter() here
    is undone by catch_warnings() on exit, so a rebuild's own decode
    never touches the process-wide warning filter other code relies on.
    A refusal here skips this one card's illustration and keeps the
    rest of the image, rather than failing the whole render.
    """
    left, top, right, bottom = box
    target_width = right - left
    target_height = bottom - top
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as source:
                image = source.convert("RGB")
            scale = max(target_width / image.width,
                        target_height / image.height)
            resized = image.resize(
                (max(1, int(image.width * scale)),
                 max(1, int(image.height * scale))),
                Image.LANCZOS,
            )
            offset_x = (resized.width - target_width) // 2
            offset_y = (resized.height - target_height) // 2
            cropped = resized.crop((offset_x, offset_y,
                                    offset_x + target_width,
                                    offset_y + target_height))
            canvas.paste(cropped, (left, top))
    except (OSError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as error:
        logger.warning("cannot paste illustration %s: %s", path, error)


def _draw_card(canvas: Image.Image, draw: ImageDraw.ImageDraw, topic: Topic,
               number: int, box, report_dir: str,
               font_path: Optional[str]) -> None:
    """ Draw one numbered topic card inside the given bounding box. """
    left, top, right, bottom = box
    color = category_color(topic.category)

    draw.rectangle([(left, top), (right, bottom)], fill=CARD_COLOR,
                   outline=BORDER_COLOR)

    number_font = load_font(font_path, 24)
    title_font = load_font(font_path, 21)
    bullet_font = load_font(font_path, 17)

    # Numbered badge in the category color.
    badge = (left + 14, top + 14, left + 50, top + 50)
    draw.rectangle(badge, fill=color)
    label = str(number)
    label_width, label_height = text_size(draw, label, number_font)
    draw.text((badge[0] + (36 - label_width) / 2,
               badge[1] + (36 - label_height) / 2 - 2),
              label, font=number_font, fill="#ffffff")

    # Headline, limited to two lines so that every card keeps the same
    # vertical rhythm.
    title_left = left + 62
    title_width = right - title_left - 14
    title_lines = wrap_text(draw, topic.title, title_font, title_width,
                            max_lines=2)
    for index, line in enumerate(title_lines):
        draw.text((title_left, top + 14 + index * 26), line, font=title_font,
                  fill=TEXT_COLOR)

    # Illustration occupying the middle band of the card.
    image_top = top + 68
    image_bottom = image_top + int((bottom - top) * 0.44)
    image_box = (left + 14, image_top, right - 14, image_bottom)
    image_path = (report_local_asset_path(report_dir, topic.image)
                 if topic.image else None)
    if image_path is not None:
        _paste_illustration(canvas, image_path, image_box)
    else:
        draw.rectangle(image_box, fill=color)

    # Bullet list filling the space left above the source strip.
    bullet_top = image_bottom + 14
    bullet_left = left + 24
    bullet_width = right - bullet_left - 18
    bullet_limit = bottom - SOURCE_STRIP_HEIGHT
    line_height = 24
    for bullet in topic.bullets:
        if bullet_top + line_height > bullet_limit:
            break
        lines = wrap_text(draw, bullet, bullet_font, bullet_width - 16,
                          max_lines=2)
        draw.ellipse([(bullet_left - 12, bullet_top + 7),
                      (bullet_left - 5, bullet_top + 14)], fill=color)
        for line in lines:
            if bullet_top + line_height > bullet_limit:
                break
            draw.text((bullet_left, bullet_top), line, font=bullet_font,
                      fill=TEXT_COLOR)
            bullet_top += line_height
        bullet_top += 4

    # Primary source URL, pinned to the bottom of the card.
    if topic.sources:
        source_font = load_font(font_path, 13)
        url = _display_url(topic.sources[0].get("url", ""))
        if url:
            lines = wrap_text(draw, url, source_font,
                              right - left - 28, max_lines=1)
            draw.text((left + 14, bottom - SOURCE_STRIP_HEIGHT + 4),
                      lines[0], font=source_font, fill=SUBTEXT_COLOR)


def compose(date: str, topics: List[Topic], report_dir: str,
            font_path: Optional[str] = None,
            lookback_hours: Optional[int] = DEFAULT_LOOKBACK_HOURS,
            window: Optional[Tuple[datetime, datetime]] = None) -> str:
    """
    Render the composite summary image of one report.

    Args:
        date: Report date in YYYY-MM-DD form.
        topics: Topics of the report, already ordered and illustrated.
        report_dir: Directory holding the topic images. The composite
            image is written there as summary.png.
        font_path: Path of a CJK capable font, or None.
        lookback_hours: Length of the collection window, announced in
            the header and the footer. None for a demo report, which
            collected nothing and so has no real window to announce.
            The header and the footer name the sample instead.
            UNKNOWN_LOOKBACK_HOURS names an unknown non-demo period.
        window: UTC start and end of the collection window, as
            stored_collection_window() returns them. When given, the
            header names them instead of the hours before now. None
            for a report that does not record them.

    Returns:
        The path of the written PNG file.
    """
    canvas = Image.new("RGB", (CANVAS_WIDTH, CANVAS_HEIGHT), BACKGROUND_COLOR)
    draw = ImageDraw.Draw(canvas)
    source_label = _data_source_label(topics)
    subtitle, period = _period_texts(lookback_hours, window)

    _draw_header(draw, date, topics, font_path, subtitle)

    grid_top = HEADER_HEIGHT
    grid_bottom = CANVAS_HEIGHT - FOOTER_HEIGHT - MARGIN
    rows = max(1, (min(len(topics), GRID_COLUMNS * 2) + GRID_COLUMNS - 1)
               // GRID_COLUMNS)
    card_width = (CANVAS_WIDTH - 2 * MARGIN
                  - CARD_GAP * (GRID_COLUMNS - 1)) // GRID_COLUMNS
    card_height = (grid_bottom - grid_top - CARD_GAP * (rows - 1)) // rows

    for index, topic in enumerate(topics[:GRID_COLUMNS * rows]):
        row, column = divmod(index, GRID_COLUMNS)
        left = MARGIN + column * (card_width + CARD_GAP)
        top = grid_top + row * (card_height + CARD_GAP)
        _draw_card(canvas, draw, topic, index + 1,
                   (left, top, left + card_width, top + card_height),
                   report_dir, font_path)

    _draw_footer(draw, font_path, period, source_label)

    output_path = os.path.join(report_dir, "summary.png")
    canvas.save(output_path, format="PNG")
    logger.info("composed summary image at %s", output_path)
    return output_path
