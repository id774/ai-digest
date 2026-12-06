#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# ai_digest/analyzer/summarizer.py: Anthropic-compatible clustering and summary
#
#  Description:
#  This module asks a configured Anthropic-compatible Messages API
#  endpoint to read the collected entries, group the ones that cover the
#  same story, rank them by importance, label each group with a freely
#  chosen Japanese category and write a short Japanese summary for it.
#
#  The call uses the Anthropic tool use interface: a tool named
#  build_report declares the expected JSON schema and the model invokes
#  it, so the answer arrives as a dictionary instead of prose that would
#  have to be parsed heuristically. Categories are not restricted to an
#  enumeration on purpose, because the relevant themes change from day
#  to day. Colors are derived from the label later on.
#
#  Anthropic-compatible endpoints do not all behave the same way here.
#  Some ignore a named tool_choice, and some spend the whole output
#  budget on thinking before they ever call the tool. The thinking_mode
#  and tool_choice_mode arguments shape the request for those, and the
#  defaults keep the request Anthropic sees unchanged. An endpoint that
#  writes the report as JSON text instead of calling the tool is read
#  by text_json_fallback, which stays off until a raw response has
#  shown that it really does answer that way.
#
#  Author: id774 (More info: https://id774.net)
#  Source Code: https://github.com/id774/ai-digest
#  License: The GPL version 3, or LGPL version 3 (Dual License).
#  Contact: idnanashi@gmail.com
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - anthropic
#
#  Version History:
#  v1.9 2026-12-02
#       Name the UTC start and end of the collection window in the prompt,
#       so a past report date is not described as the hours before now.
#  v1.8 2026-11-07
#       Reject a text JSON fallback response that stopped at max_tokens,
#       as a tool call cut off by the token limit already is.
#  v1.7 2026-11-01
#       Choose API-backed candidates as 45 papers and 15 news within 60,
#       an incompatible change from taking the first 60 entries.
#  v1.6 2026-09-22
#       Validate to_topics() input by type instead of str() coercion,
#       require 2-4 usable bullets, and select sources by validity first.
#  v1.5 2026-09-12
#       Accept text JSON fallback only when the whole text block is the report.
#  v1.4 2026-08-05
#       Name SUMMARIZER_THINKING_MODE and SUMMARIZER_TEXT_JSON_FALLBACK in the messages that
#       ask for them, following the settings out of the vendor prefix they used to carry.
#  v1.3 2026-08-05
#       Bound one request with an explicit timeout instead of leaving it to the SDK default, so that
#       an endpoint which never answers cannot hold a nightly run open until the next one starts.
#  v1.2 2026-08-03
#       Name the configured look back window in the prompt instead of
#       always announcing 24 hours.
#  v1.1 2026-08-02
#       Let the caller configure thinking, tool choice, JSON fallback, retry cap
#       and output budget. Report the stop reason on a missing tool call.
#  v1.0 2026-07-25
#       Initial release.
#
########################################################################

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from ai_digest import Entry, Topic

# Entries handed to the model. Sending the whole collection would be
# wasteful, and the newest items are the relevant ones anyway.
MAX_INPUT_ENTRIES = 60

# Places of the candidate limit reserved for news, so that a day with
# many papers still shows the model some news. The rest is for papers.
NEWS_BASE_ENTRIES = 15


def select_candidates(entries: List[Entry]) -> List[Entry]:
    """
    Choose the candidates handed to an API-backed topic editor.

    At most MAX_INPUT_ENTRIES are taken: the basic allocation is
    MAX_INPUT_ENTRIES - NEWS_BASE_ENTRIES papers (45) and NEWS_BASE_ENTRIES
    news entries (15), each from the front of its own kind. Places one kind
    cannot fill go to the other. Papers come first in the result, news
    after, each kept in the order it arrived in.

    Args:
        entries: Deduplicated entries in order of preference.

    Returns:
        The one list to number in the prompt and to restore citations from.
    """
    papers = [e for e in entries if e.source_type == "paper"]
    news = [e for e in entries if e.source_type != "paper"]
    paper_count = min(len(papers),
                      MAX_INPUT_ENTRIES - min(len(news), NEWS_BASE_ENTRIES))
    news_count = min(len(news), MAX_INPUT_ENTRIES - paper_count)
    return papers[:paper_count] + news[:news_count]


# Characters of an abstract kept per entry in the prompt.
SUMMARY_CHARS = 700

# Default upper bound on the response size. Six topics with four
# bullets each fit comfortably below this limit. MAX_OUTPUT_TOKENS in
# the environment overrides it, because a model that thinks before
# answering draws on the same budget and may need more of it.
MAX_OUTPUT_TOKENS = 8000

# Default SDK HTTP timeout in seconds per summarization attempt, not a
# whole-attempt wall-clock deadline. A response that keeps receiving
# chunks may exceed this duration. SUMMARIZER_TIMEOUT in the environment
# overrides it, and the default matches config.py.
DEFAULT_TIMEOUT = 180

# Look back window named in the prompt when the caller does not say
# which one the collectors used. It matches LOOKBACK_HOURS in config.py.
DEFAULT_LOOKBACK_HOURS = 24

SYSTEM_PROMPT = (
    "あなたは AI 技術と機械学習研究の動向を追う専門アナリストです。"
    "通常の回答文や思考過程を出力せず、必ず build_report ツールを"
    "呼び出してください。"
    "与えられた論文とニュースの一覧を読み、同じ話題を扱う項目をまとめ、"
    "重要度の高い順に日次ダイジェストのトピックを構成してください。"
    "出力はすべて日本語とし、英語の原文は日本語に翻訳して要約します。"
    "カテゴリ名は固定の一覧から選ぶのではなく、その日の内容に応じて"
    "適切な短い日本語のラベルを自由に付けてください。"
    "推測や誇張を避け、原文に書かれている事実のみを記述してください。"
)

# Tool schema forcing a structured answer. 'category' is a free string
# so that the model can label each topic as it sees fit.
BUILD_REPORT_TOOL = {
    "name": "build_report",
    "description": (
        "日次ダイジェストのトピック一覧を、重要度の高い順に登録する。"
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "topics": {
                "type": "array",
                "description": "重要度の高い順に並べたトピックの一覧。",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "description": (
                                "トピックを表す短い日本語のカテゴリ名。"
                                "例: 基盤モデル、推論効率、評価・ベンチマーク。"
                            ),
                        },
                        "title": {
                            "type": "string",
                            "description": "日本語の見出し。40 文字以内。",
                        },
                        "bullets": {
                            "type": "array",
                            "description": (
                                "日本語の箇条書き。2 件から 4 件。"
                                "各項目は 60 文字以内の一文。"
                            ),
                            "items": {"type": "string"},
                        },
                        "source_indexes": {
                            "type": "array",
                            "description": (
                                "このトピックの根拠となる入力項目の番号。"
                                "重要な順に最大 3 件。"
                            ),
                            "items": {"type": "integer"},
                        },
                    },
                    "required": [
                        "category", "title", "bullets", "source_indexes",
                    ],
                },
            }
        },
        "required": ["topics"],
    },
}

logger = logging.getLogger(__name__)


def _utc_text(moment: datetime) -> str:
    """ Return a UTC datetime as the prompt names it, to the second. """
    moment = moment.astimezone(timezone.utc)
    return "{0:04d}-{1:02d}-{2:02d} {3:02d}:{4:02d}:{5:02d} UTC".format(
        moment.year, moment.month, moment.day, moment.hour, moment.minute,
        moment.second)


def build_prompt(entries: List[Entry], max_topics: int,
                 lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
                 window: Optional[Tuple[datetime, datetime]] = None) -> str:
    """
    Render the user prompt listing every candidate entry.

    Entries are numbered so that the model can reference them in
    source_indexes instead of repeating titles and URLs, which keeps
    the response short and the citations exact. The window is named as
    it was configured, since a prompt announcing 24 hours while the
    collector kept a week describes material the model cannot see.

    Args:
        window: UTC start and end of the collection window. When given,
            they are named together with lookback_hours, so a past
            report date is not described as the hours before now.
    """
    if window is None:
        scope = "過去 {0} 時間".format(lookback_hours)
    else:
        scope = "{0} から {1} まで（{2} 時間）".format(
            _utc_text(window[0]), _utc_text(window[1]), lookback_hours)
    lines = [
        "以下は{0}に公開された AI 関連の論文とニュースの"
        "一覧です。".format(scope),
        "内容が重複する項目はひとつのトピックにまとめ、"
        "重要度の高い順に最大 {0} 件のトピックを作成してください。".format(
            max_topics
        ),
        "各トピックには、根拠とした項目の番号を重要な順に付けてください。",
        "",
    ]
    for index, entry in enumerate(entries):
        kind = "論文" if entry.source_type == "paper" else "ニュース"
        lines.append("[{0}] ({1}) {2}".format(index, kind, entry.title))
        if entry.origin:
            lines.append("    出典: {0}".format(entry.origin))
        if entry.summary:
            lines.append("    概要: {0}".format(entry.summary[:SUMMARY_CHARS]))
        lines.append("")
    return "\n".join(lines)


def _block_types(message: Any) -> List[str]:
    """ List the content block types of a response, in order. """
    return [
        getattr(block, "type", "unknown")
        for block in getattr(message, "content", [])
    ]


def _text_json_report(message: Any) -> Optional[Dict[str, Any]]:
    """
    Read a report written as JSON text instead of as a tool call.

    Returns None unless the whole text block, once stripped, is the
    report: either bare JSON, or a single Markdown code fence around it
    with nothing outside the fence. Surrounding prose, on either side of
    the JSON or after the closing fence, is never unwrapped, so an
    endpoint that explains itself around the object is not mistaken for
    a report. Only a whole opening line of ``` or ```json and a closing
    ``` on the text's last non-blank line qualify as that fence.
    """
    for block in getattr(message, "content", []):
        if getattr(block, "type", "") != "text":
            continue
        text = (getattr(block, "text", "") or "").strip()
        if not text:
            continue
        if text.startswith("```"):
            lines = text.splitlines()
            if lines[0].strip() not in ("```", "```json"):
                continue
            closing = None
            for index in range(len(lines) - 1, 0, -1):
                if lines[index].strip():
                    closing = index
                    break
            if closing is None or lines[closing].strip() != "```":
                continue
            text = "\n".join(lines[1:closing]).strip()
        try:
            payload = json.loads(text)
        except ValueError:
            continue
        if isinstance(payload, dict) and isinstance(payload.get("topics"),
                                                    list):
            return payload
    return None


def _extract_tool_input(message: Any,
                        text_json_fallback: bool = False) -> Dict[str, Any]:
    """
    Return the build_report arguments contained in an API response.

    Only a block named build_report is accepted, so that a model which
    calls something else does not have its arguments read as a report.

    A RuntimeError is raised otherwise, and the message says which of
    the failures happened, because each needs a different answer. A
    model that used up max_tokens while thinking has to be told not to
    think. One that stopped in the middle of the arguments wrote a
    report too long for the budget. One that ended its turn with text
    ignored the tool altogether.
    """
    stop_reason = getattr(message, "stop_reason", None)
    for block in getattr(message, "content", []):
        if (getattr(block, "type", "") == "tool_use"
                and getattr(block, "name", "") == "build_report"):
            # Arguments cut off mid-write parse into a partial report,
            # or into nothing at all. Neither is worth publishing.
            if stop_reason == "max_tokens":
                raise RuntimeError(
                    "Model hit max_tokens while writing the build_report "
                    "arguments, so the report is truncated. Lower MAX_TOPICS "
                    "or raise MAX_OUTPUT_TOKENS."
                )
            tool_input = getattr(block, "input", {})
            if isinstance(tool_input, str):
                try:
                    tool_input = json.loads(tool_input)
                except ValueError as error:
                    raise RuntimeError(
                        "Model returned build_report arguments that are "
                        "not valid JSON: {0}.".format(error)
                    )
            return tool_input

    # A text block cut off by max_tokens can still parse as an object,
    # so an incomplete response is never read as the report.
    if text_json_fallback and stop_reason != "max_tokens":
        payload = _text_json_report(message)
        if payload is not None:
            logger.warning("No tool call was found. The report was read from a text "
                           "block because "
                           "SUMMARIZER_TEXT_JSON_FALLBACK=enabled.")
            return payload

    types = _block_types(message)
    if stop_reason == "max_tokens" and "thinking" in types:
        raise RuntimeError(
            "Model exhausted max_tokens in thinking before returning the "
            "build_report tool call. Set SUMMARIZER_THINKING_MODE=disabled."
        )
    raise RuntimeError(
        "Model returned no build_report tool call. The stop_reason is {0}, and "
        "content_types is {1}.".format(stop_reason, ",".join(types) or "none")
    )


def to_topics(payload: Any, entries: List[Entry],
              max_topics: int) -> List[Topic]:
    """
    Convert the raw tool arguments into Topic objects.

    This is public because ai_digest.demo feeds a stored payload through
    it, so that the demo report is validated exactly like a live one.

    The answer is untrusted input, checked by type rather than repaired:
    a field of the wrong type drops the topic it belongs to, or the
    whole answer when payload itself is not an object, instead of being
    coerced into the type expected. A usable bullet is a nonblank
    string and a usable source index is an int, excluding bool, inside
    the entry range. An API-backed topic needs 2 to 4 usable bullets
    and at least one usable source, so that a partial hallucination
    cannot produce a citation free or near empty block.
    """
    if not isinstance(payload, dict):
        return []
    raw_topics = payload.get("topics", [])
    if not isinstance(raw_topics, list):
        return []

    topics: List[Topic] = []
    for raw_topic in raw_topics[:max_topics]:
        if not isinstance(raw_topic, dict):
            logger.warning("dropping malformed topic: not an object")
            continue

        raw_title = raw_topic.get("title")
        if not isinstance(raw_title, str):
            logger.warning("dropping malformed topic: non-string title")
            continue
        title = " ".join(raw_title.split())
        if not title:
            logger.warning("dropping malformed topic: blank title")
            continue

        raw_category = raw_topic.get("category", "その他")
        if not isinstance(raw_category, str):
            logger.warning("dropping malformed topic %r: non-string "
                           "category", title)
            continue
        category = raw_category.strip() or "その他"

        raw_bullets = raw_topic.get("bullets")
        if not isinstance(raw_bullets, list):
            logger.warning("dropping malformed topic %r: non-list bullets",
                           title)
            continue
        bullets = [
            " ".join(bullet.split())
            for bullet in raw_bullets
            if isinstance(bullet, str) and bullet.strip()
        ][:4]
        if len(bullets) < 2:
            logger.warning(
                "dropping malformed topic %r: too few usable bullets",
                title)
            continue

        raw_indexes = raw_topic.get("source_indexes")
        if not isinstance(raw_indexes, list):
            logger.warning("dropping malformed topic %r: non-list "
                           "source_indexes", title)
            continue
        sources = []
        for index in raw_indexes:
            if (isinstance(index, int) and not isinstance(index, bool)
                    and 0 <= index < len(entries)):
                entry = entries[index]
                sources.append({"title": entry.title, "url": entry.url})
                if len(sources) == 3:
                    break
        if not sources:
            logger.warning("dropping malformed topic %r: no usable source",
                           title)
            continue

        topics.append(Topic(
            category=category,
            title=title,
            bullets=bullets,
            sources=sources,
        ))
    return topics


def _build_client(api_key: Optional[str], auth_token: Optional[str],
                  base_url: Optional[str],
                  max_retries: Optional[int] = None,
                  timeout: Optional[int] = None) -> Any:
    """
    Build a client for Anthropic or an Anthropic-compatible API.

    max_retries is passed through when given. Setting it to 0 allows a
    single request attempt per run, as needed when comparing two endpoint
    settings. Otherwise, the SDK retries some errors on its own, so two
    runs may require more than one request each.

    timeout is passed to the SDK as the HTTP timeout setting for each
    attempt. It does not enforce a wall-clock limit over a complete
    attempt, and retry delays add to the total elapsed time.
    """
    import anthropic

    if api_key and auth_token:
        raise RuntimeError("Configure either an API key or a Bearer token, not both.")
    if not api_key and not auth_token:
        raise RuntimeError("Anthropic authentication is not configured.")

    options: Dict[str, Any] = {}
    if max_retries is not None:
        options["max_retries"] = max_retries
    if timeout is not None:
        options["timeout"] = timeout
    if api_key:
        options["api_key"] = api_key
    else:
        options["auth_token"] = auth_token or ""
    if base_url:
        options["base_url"] = base_url
    return anthropic.Anthropic(**options)


def _build_request(candidates: List[Entry], model: str, max_topics: int,
                   thinking_mode: str, tool_choice_mode: str,
                   max_output_tokens: int = MAX_OUTPUT_TOKENS,
                   lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
                   window: Optional[Tuple[datetime, datetime]] = None
                   ) -> Dict[str, Any]:
    """
    Assemble the keyword arguments of one messages.create() call.

    The request is built as a dictionary because two of its keys are
    conditional: extra_body is only sent when the thinking output has to
    be turned off, and tool_choice has two shapes.
    """
    request: Dict[str, Any] = {
        "model": model,
        "max_tokens": max_output_tokens,
        "system": SYSTEM_PROMPT,
        "tools": [BUILD_REPORT_TOOL],
        "messages": [{
            "role": "user",
            "content": build_prompt(candidates, max_topics, lookback_hours,
                                    window),
        }],
    }

    if tool_choice_mode == "auto":
        request["tool_choice"] = {
            "type": "auto",
            "disable_parallel_tool_use": True,
        }
    elif tool_choice_mode == "any":
        # No name is sent, which is unambiguous because build_report is
        # the only tool offered. An endpoint that drops a named
        # tool_choice may still honour this one.
        request["tool_choice"] = {"type": "any"}
    else:
        request["tool_choice"] = {
            "type": "tool",
            "name": "build_report",
        }

    # Undocumented by the Messages API, so it travels in extra_body.
    if thinking_mode == "disabled":
        request["extra_body"] = {
            "thinking": {
                "type": "disabled",
            },
        }
    return request


def summarize(entries: List[Entry], api_key: Optional[str], model: str,
              max_topics: int, base_url: Optional[str] = None,
              auth_token: Optional[str] = None,
              thinking_mode: str = "default",
              tool_choice_mode: str = "forced",
              text_json_fallback: bool = False,
              max_retries: Optional[int] = None,
              max_output_tokens: int = MAX_OUTPUT_TOKENS,
              timeout: int = DEFAULT_TIMEOUT,
              lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
              window: Optional[Tuple[datetime, datetime]] = None
              ) -> List[Topic]:
    """
    Summarize entries with an Anthropic-compatible Messages API.

    Args:
        entries: Deduplicated entries, newest and most relevant first.
        api_key: Anthropic API key.
        model: Model identifier, e.g. 'claude-sonnet-4-5'.
        max_topics: Maximum number of topics to keep.
        base_url: Optional Anthropic-compatible API base URL.
        auth_token: Optional Bearer token used instead of an API key.
        thinking_mode: 'default' sends no thinking parameter,
            'disabled' asks the endpoint to answer without thinking.
        tool_choice_mode: 'forced' names build_report, 'any' demands
            some tool without naming it, 'auto' lets the model choose
            and disables parallel tool use.
        text_json_fallback: Accept a report written as JSON text when
            no tool call was returned.
        max_retries: Maximum number of retries per request. None preserves
            the SDK default. 0 allows a single request attempt.
        max_output_tokens: Tokens the model may produce in one answer.
        timeout: SDK HTTP timeout setting for each attempt, not a hard
            wall-clock limit. Retries and their delays add elapsed time.
        lookback_hours: Length of the window the collectors applied,
            named in the prompt so that it matches the material sent.
        window: UTC start and end of that window, named in the prompt
            beside lookback_hours. None names only the hours.

    Returns:
        Topics in decreasing order of importance, without images yet.
        An empty input yields an empty list without calling the API.

    Raises:
        RuntimeError: The model returned a response without invoking build_report.
    """
    if not entries:
        return []

    candidates = select_candidates(entries)
    client = _build_client(api_key, auth_token, base_url, max_retries,
                           timeout)
    message = client.messages.create(**_build_request(
        candidates, model, max_topics, thinking_mode, tool_choice_mode,
        max_output_tokens, lookback_hours, window,
    ))

    # Report the shape of the answer, not the answer itself: the body
    # runs into thousands of tokens and would swamp the cron log.
    usage = getattr(message, "usage", None)
    logger.info(
        "api response: id=%s model=%s stop_reason=%s content_types=%s "
        "input_tokens=%s output_tokens=%s",
        getattr(message, "id", None),
        getattr(message, "model", None),
        getattr(message, "stop_reason", None),
        ",".join(_block_types(message)) or "none",
        getattr(usage, "input_tokens", None),
        getattr(usage, "output_tokens", None),
    )
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("raw API response:\n%s",
                     message.model_dump_json(indent=2))

    topics = to_topics(_extract_tool_input(message, text_json_fallback),
                       candidates, max_topics)
    logger.info("summarized %d entries into %d topics",
                len(candidates), len(topics))
    return topics
