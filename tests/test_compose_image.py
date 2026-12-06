#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_compose_image.py: Tests for the legend of the daily image
#
#  Description:
#  This test suite covers the legend row of the composite daily image.
#  The legend keeps the categories of the leading topics, and it has to
#  fit a fixed width: the cases below pin the order it keeps, the
#  trailing entries it drops when the row is too narrow, and the cap on
#  how many entries it lists however wide the row is.
#
#  The tests draw on the bundled bitmap font rather than an installed
#  one, so that only relative widths matter and the result does not
#  depend on the fonts of the host.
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
#      python -m unittest tests.test_compose_image
#
#  Test Cases:
#    - Keep every category, in order, on a row wide enough for them.
#    - Drop the trailing categories on a row that is too narrow.
#    - Keep nothing on a row without room for a single entry.
#    - Yield no entry when there is no category.
#    - Cap the listed categories at LEGEND_MAX_ENTRIES.
#    - Use backend-neutral fixed wording in the daily image.
#    - Label データソース from what topics actually cite: arXiv only, news
#      only, both, or neither, and skip a malformed stored URL rather
#      than raising out of the label or hiding a usable source beside it.
#    - Refuse a decompression-bomb stored illustration without raising,
#      leaving the canvas untouched, and still paste an ordinary one.
#    - Accept lookback_hours=None, for a demo report, without raising.
#    - Fall back to the plain color panel, instead of opening the path,
#      for a stored image naming a traversal escape or an absolute path.
#    - Draw the UTC start and end of a recorded window in the header and
#      its length in the footer, never the hours before now, keep the
#      former texts without one, and fit both texts in the fixed layout.
#    - Name an unknown period for invalid non-demo lengths in both texts.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Pillow
#
#  Version History:
#  v1.4 2026-12-03
#       Cover unknown period labels for invalid collection lengths.
#  v1.3 2026-12-02
#       Cover the UTC collection window drawn in the header and the footer.
#  v1.2 2026-09-23
#       Cover a dynamic, malformed-URL-safe データソース label, a None
#       lookback, and refusing a decompression bomb or unsafe image path.
#  v1.1 2026-08-24
#       Pin the backend-neutral fixed text of the daily summary image.
#  v1.0 2026-08-05
#       Initial release.
#
########################################################################

import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from PIL import Image, ImageDraw, ImageFont

import config
from ai_digest import Topic
from ai_digest.render import compose_image


class LegendEntriesTest(unittest.TestCase):
    """ The legend keeps the categories of the leading topics. """

    def setUp(self):
        self.draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        # The bundled bitmap font keeps the test independent of the
        # fonts installed on the host. Only relative widths matter here.
        self.font = ImageFont.load_default()

    def entries(self, categories, available):
        return compose_image._legend_entries(self.draw, categories,
                                             self.font, available, 0)

    def widths(self, categories):
        return [width for _name, width in self.entries(categories, 100000)]

    def test_a_wide_enough_row_keeps_every_category_in_order(self):
        categories = ["基盤モデル", "推論効率", "評価"]

        kept = [name for name, _width in self.entries(categories, 100000)]

        self.assertEqual(categories, kept)

    def test_a_narrow_row_drops_the_trailing_categories(self):
        categories = ["基盤モデル", "推論効率", "評価", "安全性"]
        # Room for the first two entries and nothing more.
        available = sum(self.widths(categories)[:2])

        kept = [name for name, _width in self.entries(categories, available)]

        self.assertEqual(categories[:2], kept)

    def test_a_row_without_room_keeps_nothing(self):
        self.assertEqual([], self.entries(["基盤モデル"], 0))

    def test_no_category_yields_no_entry(self):
        self.assertEqual([], self.entries([], 100000))

    def test_the_listed_categories_are_capped(self):
        categories = ["分類{0}".format(index) for index in range(10)]

        kept = self.entries(categories, 100000)

        self.assertEqual(compose_image.LEGEND_MAX_ENTRIES, len(kept))


class SummaryTextTest(unittest.TestCase):
    """ The fixed summary text is correct for every backend. """

    def test_fixed_summary_text_is_backend_neutral(self):
        self.assertEqual(
            "過去 {0} 時間の AI 関連論文・ニュースを収集・整理",
            compose_image.HEADER_SUBTITLE,
        )
        self.assertIn(
            ("整理方法", "公開情報の収集・整理"),
            compose_image.FOOTER_STATIC_ITEMS,
        )
        self.assertEqual(
            "留意事項: 本資料は公開情報を収集・整理した参考情報です。"
            "重要な判断に際しては、原典となる一次情報を確認してください。",
            compose_image.DISCLAIMER,
        )


class DataSourceLabelTest(unittest.TestCase):
    """
    データソース names what the report's topics actually cite, not a
    fixed string, so an arXiv-only or news-only report is not described
    as drawing from both.
    """

    def topic(self, urls):
        return Topic(category="c", title="t", bullets=["b"],
                    sources=[{"title": "s", "url": url} for url in urls])

    def test_arxiv_only(self):
        topics = [self.topic(["https://arxiv.org/abs/1"])]

        self.assertEqual(compose_image.DATA_SOURCE_ARXIV,
                         compose_image._data_source_label(topics))

    def test_an_arxiv_subdomain_still_counts_as_arxiv(self):
        topics = [self.topic(["https://export.arxiv.org/abs/1"])]

        self.assertEqual(compose_image.DATA_SOURCE_ARXIV,
                         compose_image._data_source_label(topics))

    def test_news_only(self):
        topics = [self.topic(["https://example.test/article"])]

        self.assertEqual(compose_image.DATA_SOURCE_NEWS,
                         compose_image._data_source_label(topics))

    def test_mixed_sources(self):
        topics = [self.topic(["https://arxiv.org/abs/1",
                              "https://example.test/article"])]

        self.assertEqual(compose_image.DATA_SOURCE_BOTH,
                         compose_image._data_source_label(topics))

    def test_no_usable_source(self):
        topics = [self.topic([])]

        self.assertEqual(compose_image.DATA_SOURCE_NONE,
                         compose_image._data_source_label(topics))

    def test_a_malformed_stored_url_is_skipped_without_raising(self):
        # A stored source URL is only checked as a string. A malformed IPv6
        # literal that urlparse() rejects must not cause an exception to
        # propagate out of a rebuild.
        topics = [self.topic(["https://[::1/x"])]

        self.assertEqual(compose_image.DATA_SOURCE_NONE,
                         compose_image._data_source_label(topics))

    def test_a_malformed_url_does_not_hide_a_usable_one(self):
        topics = [self.topic(["https://[::1/x", "https://arxiv.org/abs/1"])]

        self.assertEqual(compose_image.DATA_SOURCE_ARXIV,
                         compose_image._data_source_label(topics))


class PasteIllustrationTest(unittest.TestCase):
    """
    A stored topic illustration gets the same decompression bomb guard
    the resolver applies when it first scrapes an image, so a rebuild
    cannot be made to decode a hostile file just because it already
    passed the resolver's own byte cap once.
    """

    def test_refuses_a_decompression_bomb_without_raising(self):
        side = int((1.5 * Image.MAX_IMAGE_PIXELS) ** 0.5) + 10
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "big.png")
            Image.new("L", (side, side)).save(path, format="PNG")

            canvas = Image.new("RGB", (100, 100), "white")
            with self.assertLogs(compose_image.logger, "WARNING"):
                compose_image._paste_illustration(canvas, path,
                                                  (0, 0, 100, 100))

            # Refused, not pasted: the canvas is untouched.
            self.assertEqual((255, 255, 255), canvas.getpixel((50, 50)))

    def test_pastes_an_ordinary_image(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "ok.png")
            Image.new("RGB", (40, 40), (10, 20, 30)).save(path, format="PNG")

            canvas = Image.new("RGB", (100, 100), "white")
            compose_image._paste_illustration(canvas, path, (0, 0, 100, 100))

            self.assertEqual((10, 20, 30), canvas.getpixel((50, 50)))


class UnsafeStoredImageTest(unittest.TestCase):
    """
    A topic 'image' naming anything other than a file directly inside
    the report directory - loaded from a stored report.json, so
    untrusted by the time compose() sees it - degrades to the ordinary
    no-image fallback panel instead of being opened.
    """

    def draw_card(self, image):
        canvas = Image.new("RGB", (300, 220), "white")
        draw = ImageDraw.Draw(canvas)
        topic = Topic(category="c", title="t", bullets=["b"],
                     sources=[{"title": "s", "url": "https://example.test/"}],
                     image=image)
        with tempfile.TemporaryDirectory() as report_dir:
            compose_image._draw_card(canvas, draw, topic, 1,
                                     (0, 0, 300, 220), report_dir, None)
        return canvas

    def test_a_traversal_escape_falls_back_to_the_color_panel(self):
        with_escape = self.draw_card("../../etc/passwd")
        without_image = self.draw_card(None)

        self.assertEqual(list(without_image.getdata()),
                         list(with_escape.getdata()))

    def test_an_absolute_path_falls_back_to_the_color_panel(self):
        with_absolute = self.draw_card("/etc/passwd")
        without_image = self.draw_card(None)

        self.assertEqual(list(without_image.getdata()),
                         list(with_absolute.getdata()))


class DemoPeriodRenderTest(unittest.TestCase):
    """
    compose() accepts lookback_hours=None for a demo report, showing a
    sample period rather than formatting None into the hour count.
    """

    def topic(self):
        return Topic(category="c", title="t", bullets=["b1", "b2"],
                    sources=[{"title": "s", "url": "https://arxiv.org/abs/1"}])

    def test_a_none_lookback_does_not_raise(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = compose_image.compose(
                "2026-08-04", [self.topic()], directory, lookback_hours=None)

            self.assertTrue(os.path.isfile(output_path))


WINDOW = (datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
          datetime(2026, 12, 2, 15, tzinfo=timezone.utc))


def _cjk_font():
    """ Return an installed font that draws Japanese, or None. """
    candidates = [path for path in config.CJK_FONT_CANDIDATES
                  if os.path.isfile(path)]
    for root, _dirs, names in os.walk("/usr/share/fonts"):
        for name in sorted(names):
            lowered = name.lower()
            if (lowered.endswith((".ttc", ".otf", ".ttf"))
                    and any(mark in lowered for mark in
                            ("cjk", "wqy", "jp", "gothic"))):
                candidates.append(os.path.join(root, name))
    for path in candidates:
        if config.is_usable_font_path(path):
            return path
    return None


class CollectionWindowImageTest(unittest.TestCase):
    """
    A report that records its UTC window names it in the header and its
    length in the footer, without the hours before now, and both texts
    fit the space the fixed layout gives them.
    """

    def topics(self, count=6):
        return [Topic(category="分類{0}".format(index),
                      title="見出し{0}".format(index),
                      bullets=["一つ目。", "二つ目。"],
                      sources=[{"title": "s",
                                "url": "https://arxiv.org/abs/1"}])
                for index in range(count)]

    def drawn(self, **kwargs):
        """ Return every string compose() draws, and the output path. """
        texts = []
        original = ImageDraw.ImageDraw.text

        def record(draw, position, text, *args, **options):
            texts.append(text)
            return original(draw, position, text, *args, **options)

        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(ImageDraw.ImageDraw, "text", record):
            path = compose_image.compose("2026-12-02", self.topics(),
                                         directory, _cjk_font(), **kwargs)
            with Image.open(path) as image:
                size = image.size
        return texts, size

    def test_the_texts_of_each_kind_of_report(self):
        self.assertEqual(
            ("収集期間: 2026-12-01 15:00:00 UTC 〜 2026-12-02 15:00:00 UTC"
             "（24 時間）", "24 時間"),
            compose_image._period_texts(24, WINDOW))
        self.assertEqual(
            ("過去 24 時間の AI 関連論文・ニュースを収集・整理",
             "過去 24 時間"),
            compose_image._period_texts(24, None))
        self.assertEqual(
            (compose_image.HEADER_SUBTITLE_DEMO,
             compose_image.PERIOD_TEXT_DEMO),
            compose_image._period_texts(None, WINDOW))

    def test_the_window_is_drawn_instead_of_the_hours_before_now(self):
        texts, size = self.drawn(lookback_hours=24, window=WINDOW)

        self.assertEqual((compose_image.CANVAS_WIDTH,
                          compose_image.CANVAS_HEIGHT), size)
        self.assertIn(compose_image._period_texts(24, WINDOW)[0], texts)
        self.assertIn("24 時間", texts)
        self.assertFalse(any("過去" in text for text in texts))

    def test_without_a_window_the_former_texts_are_drawn(self):
        texts, _size = self.drawn(lookback_hours=72)

        self.assertIn("過去 72 時間の AI 関連論文・ニュースを収集・整理", texts)
        self.assertIn("過去 72 時間", texts)

    def test_invalid_lengths_name_an_unknown_period(self):
        for hours in (0, -24, True, False, 24.0, 24.5, "24", [24],
                      {"hours": 24}):
            for window in (None, WINDOW):
                with self.subTest(hours=hours, window=window):
                    self.assertEqual(("収集期間: 不明", "不明"),
                                     compose_image._period_texts(hours, window))
        texts, size = self.drawn(lookback_hours=0)
        self.assertEqual((compose_image.CANVAS_WIDTH,
                          compose_image.CANVAS_HEIGHT), size)
        self.assertIn("収集期間: 不明", texts)
        self.assertIn("不明", texts)
        self.assertFalse(any("過去" in text or "デモサンプル" in text
                             for text in texts))

    def test_the_texts_fit_their_place_in_the_layout(self):
        font_path = _cjk_font()
        if font_path is None:
            self.skipTest("no font that draws Japanese is installed")
        draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        subtitle, period = compose_image._period_texts(24, WINDOW)
        subtitle_width = compose_image.text_size(
            draw, subtitle, compose_image.load_font(font_path, 18))[0]
        badge_width = compose_image.text_size(
            draw, compose_image.LABEL_TEXT,
            compose_image.load_font(font_path, 22))[0] + 28
        # The legend shares the subtitle's row up to the badge column.
        legend_room = (compose_image.CANVAS_WIDTH - compose_image.MARGIN
                       - (compose_image.MARGIN + subtitle_width + 24))
        self.assertGreater(legend_room, 3 * badge_width)
        column = ((compose_image.CANVAS_WIDTH - 2 * compose_image.MARGIN)
                  // (2 + len(compose_image.FOOTER_STATIC_ITEMS)))
        period_width = compose_image.text_size(
            draw, period, compose_image.load_font(font_path, 18))[0]
        self.assertLess(period_width + 20, column)


if __name__ == "__main__":
    unittest.main()
