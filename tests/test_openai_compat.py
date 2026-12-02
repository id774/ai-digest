#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_openai_compat.py: Tests for ai_digest/analyzer/openai_compat.py
#
#  Description:
#  This test suite covers the OpenAI compatible summarizer backend. It
#  pins that the function tool is the Anthropic schema reused rather
#  than a second copy that could drift from it, that the request
#  requires a tool call without naming a function choice, and that the
#  collected window reaches the prompt.
#
#  The reading of an answer is where most of the cases sit. A call by
#  another name, a missing call, arguments that are not JSON and
#  arguments that are not an object are each refused with a message that
#  says which, and an answer cut off by the token limit is reported as
#  truncated rather than as malformed, because only one of the two is
#  answered by raising the limit.
#
#  The client cases cover the construction of the SDK client, including
#  the error raised when the openai package is absent: it names the
#  install command and the current backend name, since that package is
#  deliberately left out of requirements.txt. A missing, empty or
#  whitespace-only base URL is refused here too, before the SDK client
#  is ever constructed, so that this boundary does not depend on
#  cli.py's own preflight check to keep the SDK from picking its own
#  default endpoint.
#
#  No request is made. The openai package is replaced in sys.modules, so
#  the suite needs neither the dependency nor a network.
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
#      python -m unittest tests.test_openai_compat
#
#  Test Cases:
#    - Carry the collected window into the prompt.
#    - Build the function tool out of the Anthropic input schema.
#    - Read the arguments of a build_report call.
#    - Reject a tool call made by another name.
#    - Reject an answer that carries no tool call.
#    - Report an answer cut off by the token limit as truncated.
#    - Reject arguments that are not valid JSON.
#    - Reject arguments that are not an object.
#    - Reject an answer that carries no choice.
#    - Call nothing when there is no entry to summarize.
#    - Require the sole tool in the request without naming a function choice.
#    - Build topics through the validation shared with the Anthropic path.
#    - Drop a topic citing a source index that does not exist.
#    - Pass the base URL and the retry budget to the SDK.
#    - Omit the retry budget when it is not given.
#    - Name the install command when the openai package is missing.
#    - Name the current backend when the openai package is missing.
#    - Reject a missing, an empty and a whitespace-only base URL.
#    - Build no SDK client when the base URL is missing.
#    - Name the UTC start and end of a recorded window in the prompt.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Standard library only (the openai package is stubbed, never imported)
#
#  Version History:
#  v1.3 2026-12-02
#       Cover the UTC start and end of the collection window in the prompt.
#  v1.2 2026-11-01
#       Cover the shared paper and news candidate selection in the prompt
#       and in citation restoration.
#  v1.1 2026-09-12
#       Require the sole OpenAI-compatible report tool without naming a
#       function choice.
#  v1.0 2026-08-05
#       Initial release.
#
########################################################################

import json
import sys
import types
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from ai_digest import Entry
from ai_digest.analyzer import openai_compat


def _entry(title="Title"):
    return Entry(source_type="news", title=title,
                 url="https://example.test/a", summary="Summary.",
                 published="2026-08-02T00:00:00+00:00", origin="Feed")


def _response(arguments='{"topics": []}', name="build_report",
              finish_reason="tool_calls", with_call=True):
    call = SimpleNamespace(
        function=SimpleNamespace(name=name, arguments=arguments))
    message = SimpleNamespace(tool_calls=[call] if with_call else [])
    return SimpleNamespace(
        id="resp-1",
        model="preview/Kimi-K2.6",
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20),
        choices=[SimpleNamespace(finish_reason=finish_reason,
                                 message=message)],
    )


class PromptWindowTest(unittest.TestCase):

    def test_passes_the_window_through(self):
        client = mock.Mock()
        client.chat.completions.create.return_value = _response()
        with mock.patch.object(openai_compat, "_build_client",
                               return_value=client):
            openai_compat.summarize([_entry()], api_key="k", model="m",
                                    max_topics=6, lookback_hours=72)

        request = client.chat.completions.create.call_args.kwargs
        self.assertIn("過去 72 時間", request["messages"][1]["content"])

    def test_passes_the_recorded_window_through(self):
        client = mock.Mock()
        client.chat.completions.create.return_value = _response()
        window = (datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
                  datetime(2026, 12, 2, 15, tzinfo=timezone.utc))
        with mock.patch.object(openai_compat, "_build_client",
                               return_value=client):
            openai_compat.summarize([_entry()], api_key="k", model="m",
                                    max_topics=6, lookback_hours=24,
                                    window=window)

        content = client.chat.completions.create.call_args.kwargs[
            "messages"][1]["content"]
        self.assertIn("以下は2026-12-01 15:00:00 UTC から "
                      "2026-12-02 15:00:00 UTC まで（24 時間）に公開された",
                      content)
        self.assertNotIn("過去", content)


class FunctionToolTest(unittest.TestCase):

    def test_reuses_the_anthropic_schema(self):
        tool = openai_compat.build_function_tool()

        self.assertEqual("function", tool["type"])
        self.assertEqual("build_report", tool["function"]["name"])
        self.assertEqual(openai_compat.BUILD_REPORT_TOOL["input_schema"],
                         tool["function"]["parameters"])


class ExtractArgumentsTest(unittest.TestCase):

    def test_reads_the_arguments(self):
        payload = openai_compat._extract_arguments(
            _response('{"topics": [{"title": "a"}]}'))

        self.assertEqual([{"title": "a"}], payload["topics"])

    def test_rejects_a_call_by_another_name(self):
        with self.assertRaisesRegex(RuntimeError, "no build_report"):
            openai_compat._extract_arguments(_response(name="something_else"))

    def test_rejects_a_missing_call(self):
        with self.assertRaisesRegex(RuntimeError, "no build_report"):
            openai_compat._extract_arguments(
                _response(with_call=False, finish_reason="stop"))

    def test_reports_a_truncated_answer_as_truncated(self):
        with self.assertRaisesRegex(RuntimeError, "token limit"):
            openai_compat._extract_arguments(
                _response('{"topics": [', finish_reason="length"))

    def test_rejects_unparsable_arguments(self):
        with self.assertRaisesRegex(RuntimeError, "not valid JSON"):
            openai_compat._extract_arguments(_response("{not json"))

    def test_rejects_arguments_that_are_not_an_object(self):
        with self.assertRaisesRegex(RuntimeError, "not an object"):
            openai_compat._extract_arguments(_response("[1, 2]"))

    def test_rejects_an_empty_choice_list(self):
        with self.assertRaisesRegex(RuntimeError, "no choice"):
            openai_compat._extract_arguments(SimpleNamespace(choices=[]))


class CandidateSelectionTest(unittest.TestCase):

    def test_prompt_and_citations_use_the_same_list(self):
        def make(kind, count):
            return [Entry(source_type=kind, title="%s %d" % (kind, i),
                          url="https://example.test/%s/%d" % (kind, i),
                          summary="S.", published="2026-08-02T00:00:00+00:00",
                          origin="O") for i in range(count)]

        entries = make("paper", 100) + make("news", 100)
        arguments = json.dumps({"topics": [{
            "category": "c", "title": "t", "bullets": ["a", "b"],
            "source_indexes": [45, 0, 60]}]})
        client = mock.Mock()
        client.chat.completions.create.return_value = _response(arguments)
        with mock.patch.object(openai_compat, "_build_client",
                               return_value=client):
            topics = openai_compat.summarize(
                entries, api_key="k", model="m", max_topics=6)

        prompt = client.chat.completions.create.call_args.kwargs[
            "messages"][1]["content"]
        numbered = [line for line in prompt.splitlines()
                    if line.startswith("[")]
        self.assertEqual(60, len(numbered))
        self.assertEqual("[44] (論文) paper 44", numbered[44])
        self.assertEqual("[45] (ニュース) news 0", numbered[45])
        self.assertEqual("[59] (ニュース) news 14", numbered[59])
        self.assertEqual(
            [{"title": "news 0", "url": "https://example.test/news/0"},
             {"title": "paper 0", "url": "https://example.test/paper/0"}],
            topics[0].sources)


class SummarizeTest(unittest.TestCase):

    def build(self, response, **kwargs):
        client = mock.Mock()
        client.chat.completions.create.return_value = response
        with mock.patch.object(openai_compat, "_build_client",
                               return_value=client):
            topics = openai_compat.summarize(
                [_entry()], api_key="key", model="m", max_topics=6, **kwargs)
        return topics, client.chat.completions.create

    def test_no_entry_calls_nothing(self):
        with mock.patch.object(openai_compat, "_build_client") as builder:
            self.assertEqual([], openai_compat.summarize(
                [], api_key="key", model="m", max_topics=6))
        builder.assert_not_called()

    def test_requires_the_only_tool(self):
        _topics, create = self.build(_response())

        request = create.call_args.kwargs
        self.assertEqual("required", request["tool_choice"])
        self.assertEqual(1, len(request["tools"]))
        self.assertEqual("build_report",
                         request["tools"][0]["function"]["name"])

    def test_builds_topics_through_the_shared_validation(self):
        arguments = ('{"topics": [{"category": "c", "title": "t", '
                     '"bullets": ["b1", "b2"], "source_indexes": [0]}]}')
        topics, _create = self.build(_response(arguments))

        self.assertEqual(1, len(topics))
        self.assertEqual("t", topics[0].title)
        self.assertEqual("https://example.test/a", topics[0].sources[0]["url"])

    def test_drops_a_topic_without_a_usable_source(self):
        # to_topics() is shared with the Anthropic path, so a
        # hallucinated index is dropped here too.
        arguments = ('{"topics": [{"category": "c", "title": "t", '
                     '"bullets": ["b"], "source_indexes": [99]}]}')
        topics, _create = self.build(_response(arguments))

        self.assertEqual([], topics)


class ClientTest(unittest.TestCase):

    def build(self, **kwargs):
        constructor = mock.Mock(return_value=object())
        module = types.SimpleNamespace(OpenAI=constructor)
        with mock.patch.dict(sys.modules, {"openai": module}):
            openai_compat._build_client(**kwargs)
        return constructor

    def test_passes_the_base_url_and_retries(self):
        constructor = self.build(api_key="key",
                                 base_url="https://api.example.test/v1",
                                 max_retries=0)

        constructor.assert_called_once_with(
            api_key="key", base_url="https://api.example.test/v1",
            max_retries=0)

    def test_omits_retries_when_not_given(self):
        constructor = self.build(api_key="key",
                                 base_url="https://api.example.test/v1",
                                 max_retries=None)

        constructor.assert_called_once_with(
            api_key="key", base_url="https://api.example.test/v1")

    def test_missing_package_names_the_install_command(self):
        real_import = __import__

        def fail(name, *args, **kwargs):
            if name == "openai":
                raise ImportError("no openai")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "pip install openai"):
                openai_compat._build_client("key", None, None)

    def test_missing_package_names_the_current_backend(self):
        real_import = __import__

        def fail(name, *args, **kwargs):
            if name == "openai":
                raise ImportError("no openai")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError,
                                        "SUMMARIZER_BACKEND=openai-compatible"):
                openai_compat._build_client("key", None, None)

    def test_rejects_a_missing_base_url(self):
        with mock.patch.dict(sys.modules,
                             {"openai": types.SimpleNamespace(
                                 OpenAI=mock.Mock())}):
            with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
                openai_compat._build_client("key", None, None)

    def test_rejects_an_empty_base_url(self):
        with mock.patch.dict(sys.modules,
                             {"openai": types.SimpleNamespace(
                                 OpenAI=mock.Mock())}):
            with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
                openai_compat._build_client("key", "", None)

    def test_rejects_a_whitespace_only_base_url(self):
        with mock.patch.dict(sys.modules,
                             {"openai": types.SimpleNamespace(
                                 OpenAI=mock.Mock())}):
            with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
                openai_compat._build_client("key", "   ", None)

    def test_does_not_construct_a_client_on_a_missing_base_url(self):
        constructor = mock.Mock()
        module = types.SimpleNamespace(OpenAI=constructor)
        with mock.patch.dict(sys.modules, {"openai": module}):
            with self.assertRaises(RuntimeError):
                openai_compat._build_client("key", None, None)

        constructor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
