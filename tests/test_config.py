#!/usr/bin/env python
# -*- coding: utf-8 -*-

########################################################################
# tests/test_config.py: Tests for config.py
#
#  Description:
#  This test suite covers the settings that decide which endpoint a run
#  addresses. The backend name is checked strictly on purpose: a typo
#  must not quietly select an API backend and make requests during what
#  was meant to be an offline run, and a superseded name is refused with the
#  value that replaced it, because a generic list of the accepted values
#  does not say which one a vendor name became.
#
#  The legacy variable cases close a hazard of their own. Names such as
#  ANTHROPIC_BASE_URL are what the vendor SDKs and other tools read on
#  their own, so a value exported for one of those used to decide where
#  a digest went. Presence is refused here, not the value, which is why
#  an exported but empty name is refused too.
#
#  The remaining cases cover the User-Agent, where an empty setting
#  reads as unset rather than sending an empty header the feed hosts are
#  free to refuse, and the model, which falls back on a known Claude
#  model under the Anthropic protocol and has nothing to fall back on
#  under the OpenAI one, because the models an endpoint offers are its
#  own.
#
#  The base URL cases cover validate_summarizer_base_url(): a missing,
#  empty or whitespace-only value is refused on the openai-compatible
#  protocol, because it used to fall through to the OpenAI SDK's own
#  default endpoint, while the anthropic-compatible and plain backends
#  keep accepting no base URL at all, which is not a defect for either.
#
#  The numeric setting cases cover every integer setting alike, table
#  driven: unset and blank both read as the default, an explicit value
#  that is not a whole number is a configuration error rather than a
#  silent fallback to the default, and the same holds for a value
#  outside the setting's range. SUMMARIZER_MAX_RETRIES accepts zero. The
#  other seven do not. MAX_TOPICS is also the one setting with a fixed
#  upper bound, since it names how many cards the fixed summary image
#  grid can draw: 1 through 6 are accepted and 7 is refused.
#
#  The collection window cases cover the bound 'run' puts on
#  LOOKBACK_HOURS, which depends on the current UTC time rather than on a
#  fixed number: the window must not reach back before the earliest
#  representable UTC datetime. The current time is fixed in each case,
#  and the expected bound at each fixed time is written out rather than
#  derived from the code under test. render keeps its positive-integer
#  check, and demo, list and the viewer do not read the setting at all.
#
#  The font cases cover the same distinction for AI_DIGEST_FONT_PATH:
#  unset or blank probes CJK_FONT_CANDIDATES for the first Pillow can
#  actually load, skipping one it cannot, while a nonblank value is an
#  explicit request that is used exactly or refused, never silently
#  replaced by a probed candidate. The Pillow load itself is mocked
#  throughout, so no case depends on a font installed on the host.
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
#      python -m unittest tests.test_config
#
#  Test Cases:
#    - Default to the Anthropic protocol when the backend is unset or empty.
#    - Accept the plain backend, normalizing case and surrounding space.
#    - Reject a misspelled backend rather than selecting an API one.
#    - Name the replacement of a superseded backend.
#    - Reject a backend value carrying a trailing comment.
#    - Keep require_api_key gone, validate_summarizer_auth() being the check.
#    - Default the User-Agent when it is unset or empty.
#    - Keep a configured User-Agent, stripped of surrounding space.
#    - Refuse every superseded variable by name, naming its replacement.
#    - Refuse a superseded name that is exported but empty.
#    - Load a configuration that uses the current names.
#    - Fall back on a Claude model under the Anthropic protocol.
#    - Have no default model under the OpenAI protocol.
#    - Let a configured model win on either protocol.
#    - Reject a missing, an empty and a whitespace-only base URL on the
#      OpenAI protocol.
#    - Accept an explicit base URL on the OpenAI protocol.
#    - Keep accepting a missing base URL on the Anthropic protocol and
#      on plain.
#    - Read a whitespace-only SUMMARIZER_API_KEY, SUMMARIZER_AUTH_TOKEN or
#      SUMMARIZER_BASE_URL as unset, without disturbing a nonblank value.
#    - Use the default for every numeric setting when it is unset or blank.
#    - Reject an explicit numeric setting that is not a whole number.
#    - Keep a valid explicit numeric setting.
#    - Accept a retry budget of zero, and reject a negative one.
#    - Reject zero and a negative value for the other numeric settings.
#    - Accept MAX_TOPICS at its lower and upper bound, 1 and 6, and reject 7.
#    - Accept PORT at its upper bound, 65535, and reject 65536.
#    - Bound LOOKBACK_HOURS for run and load_config() by the whole hours
#      between the current UTC time and the earliest representable UTC
#      datetime, accepting the bound and refusing one above it, or a huge
#      value, as a configuration error rather than OverflowError.
#    - Apply that bound to the effective value from the environment or
#      .env, skip it for a replaced field, keep render's positive-integer
#      check, and leave demo, list and the viewer unaffected.
#    - Judge font usability by existence and by Pillow loadability alike.
#    - Probe automatic font candidates in order, skipping an unusable one.
#    - Resolve an unset or blank font setting automatically, and refuse
#      an unusable explicit one without probing a candidate.
#    - Require every configured news feed to be an absolute HTTPS URL, and
#      keep load_config() itself from enforcing it, so a valid CLI
#      override still wins over an invalid lower-priority raw value.
#    - Refuse userinfo in SUMMARIZER_BASE_URL on both API backends, and an
#      invalid endpoint, with fixed messages that never quote the URL.
#    - Bound LOOKBACK_HOURS by the end of a past window, with the message
#      the loader gives.
#
#  Requirements:
#  - Python Version: 3.9 or later
#  - Pillow
#
#  Version History:
#  v2.0 2026-12-13
#       Cover the upper bound of the viewer port.
#  v1.9 2026-12-02
#       Cover the LOOKBACK_HOURS bound taken from the end of a past window.
#  v1.8 2026-11-15
#       Cover the collection window's UTC datetime bound and scoped loaders.
#  v1.7 2026-11-11
#       Verify credential-bearing feed and endpoint URLs are rejected
#       without exposing their values in errors.
#  v1.6 2026-11-01
#       Cover the five default arXiv categories and seven default feeds, and
#       their match with .env.example.
#  v1.5 2026-09-23
#       Cover trimming SUMMARIZER_BASE_URL's surrounding whitespace before
#       storing it, unlike a credential, which keeps it as given.
#  v1.4 2026-09-22
#       Cover whitespace-only summarizer settings resolving to unset, and
#       strict HTTPS validation of an explicit SUMMARIZER_BASE_URL.
#  v1.3 2026-09-12
#       Cover the MAX_TOPICS upper bound as well as numeric minima.
#  v1.2 2026-09-08
#       Cover HTTPS validation of configured news feeds.
#  v1.1 2026-09-06
#       Resolve font paths per execution scope. Explicit invalid values fail.
#  v1.0 2026-08-05
#       Initial release.
#
########################################################################

import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from unittest import mock

import config


class SummarizerBackendTest(unittest.TestCase):

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_defaults_to_the_anthropic_protocol_when_unset(self):
        loaded = self.load({})

        loaded.validate_summarizer_backend()
        self.assertEqual("anthropic-compatible", loaded.summarizer_backend)

    def test_defaults_to_the_anthropic_protocol_when_empty(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "  "})

        loaded.validate_summarizer_backend()
        self.assertEqual("anthropic-compatible", loaded.summarizer_backend)

    def test_accepts_plain(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "plain"})

        loaded.validate_summarizer_backend()
        self.assertEqual("plain", loaded.summarizer_backend)

    def test_normalizes_case_and_surrounding_space(self):
        loaded = self.load({"SUMMARIZER_BACKEND": " Plain "})

        loaded.validate_summarizer_backend()
        self.assertEqual("plain", loaded.summarizer_backend)

    def test_rejects_a_misspelled_backend(self):
        # The whole point of the check: a typo must not quietly select
        # an API backend and make requests during an offline run.
        loaded = self.load({"SUMMARIZER_BACKEND": "plian"})

        self.assertEqual("plian", loaded.summarizer_backend)
        with self.assertRaisesRegex(RuntimeError, "plian"):
            loaded.validate_summarizer_backend()

    def test_names_the_replacement_of_a_superseded_backend(self):
        # 'claude' and 'openai' named a vendor rather than a wire
        # protocol. The generic list does not say which of the three
        # new values each became, so the message says it.
        for old, new in (("claude", "anthropic-compatible"),
                         ("openai", "openai-compatible")):
            loaded = self.load({"SUMMARIZER_BACKEND": old})

            with self.assertRaisesRegex(RuntimeError, new):
                loaded.validate_summarizer_backend()

    def test_rejects_a_value_carrying_a_trailing_comment(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "plain # offline"})

        with self.assertRaisesRegex(RuntimeError, "It must be one of"):
            loaded.validate_summarizer_backend()

    def test_require_api_key_is_gone(self):
        # It was never called. validate_summarizer_auth() is the check.
        self.assertFalse(hasattr(config.Config, "require_api_key"))


class UserAgentTest(unittest.TestCase):

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_defaults_when_unset(self):
        self.assertEqual(config.DEFAULT_USER_AGENT,
                         self.load({}).user_agent)

    def test_defaults_when_empty(self):
        # 'USER_AGENT=' in .env used to send an empty header, which the
        # feed hosts are free to refuse.
        self.assertEqual(config.DEFAULT_USER_AGENT,
                         self.load({"USER_AGENT": "   "}).user_agent)

    def test_keeps_a_configured_identity(self):
        self.assertEqual("mine/2.0",
                         self.load({"USER_AGENT": " mine/2.0 "}).user_agent)


class LegacyVariableTest(unittest.TestCase):

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_refuses_every_superseded_name(self):
        for old, new in config.LEGACY_VARIABLES.items():
            with self.assertRaises(RuntimeError) as raised:
                self.load({old: "value"})

            self.assertIn(old, str(raised.exception))
            self.assertIn(new, str(raised.exception))

    def test_refuses_a_name_that_is_exported_but_empty(self):
        # The hazard this closes: ANTHROPIC_BASE_URL is what the
        # Anthropic SDK and other tools read on their own, so a value
        # exported for one of those used to decide where a digest went.
        # Presence is refused, not the value.
        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            self.load({"ANTHROPIC_BASE_URL": ""})

    def test_a_configuration_using_the_new_names_loads(self):
        loaded = self.load({
            "SUMMARIZER_API_KEY": "key",
            "SUMMARIZER_BASE_URL": "https://api.example.test",
        })

        self.assertEqual("key", loaded.summarizer_api_key)


class ResolvedModelTest(unittest.TestCase):

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_falls_back_on_a_claude_model_for_the_anthropic_protocol(self):
        loaded = self.load({})

        self.assertEqual(config.DEFAULT_ANTHROPIC_MODEL,
                         loaded.resolved_model)
        loaded.validate_summarizer_model()

    def test_has_no_default_for_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible"})

        self.assertEqual("", loaded.resolved_model)

    def test_a_configured_model_wins_on_either_protocol(self):
        for backend in ("anthropic-compatible", "openai-compatible"):
            loaded = self.load({"SUMMARIZER_BACKEND": backend,
                                "SUMMARIZER_MODEL": " preview/Kimi-K2.6 "})

            self.assertEqual("preview/Kimi-K2.6", loaded.resolved_model)


class SummarizerBaseUrlTest(unittest.TestCase):
    """
    validate_summarizer_base_url() must keep the openai-compatible
    backend from reaching the SDK with no endpoint target of its own,
    without touching the anthropic-compatible or plain backends, where
    an unset base URL is not a defect.
    """

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_rejects_a_missing_base_url_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible"})

        self.assertIsNone(loaded.summarizer_base_url)
        with self.assertRaisesRegex(
                RuntimeError,
                "SUMMARIZER_BASE_URL.*SUMMARIZER_BACKEND=openai-compatible"):
            loaded.validate_summarizer_base_url()

    def test_rejects_an_empty_base_url_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible",
                            "SUMMARIZER_BASE_URL": ""})

        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            loaded.validate_summarizer_base_url()

    def test_rejects_a_whitespace_only_base_url_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible"})
        loaded = replace(loaded, summarizer_base_url="   ")

        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            loaded.validate_summarizer_base_url()

    def test_accepts_an_explicit_base_url_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible",
                            "SUMMARIZER_BASE_URL":
                                "https://api.example.test/v1"})

        loaded.validate_summarizer_base_url()

    def test_a_missing_base_url_still_passes_on_the_anthropic_protocol(self):
        loaded = self.load({})

        self.assertIsNone(loaded.summarizer_base_url)
        loaded.validate_summarizer_base_url()

    def test_rejects_url_userinfo_on_both_api_protocols_without_quoting_it(
            self):
        for backend in ("anthropic-compatible", "openai-compatible"):
            for url in ("https://user:secret@example.test/v1",
                        "https://user@example.test/v1",
                        "https://@example.test/v1"):
                with self.subTest(backend=backend, url=url):
                    loaded = self.load({"SUMMARIZER_BACKEND": backend,
                                        "SUMMARIZER_BASE_URL": url})

                    with self.assertRaises(RuntimeError) as caught:
                        loaded.validate_summarizer_base_url()

                    message = str(caught.exception)
                    self.assertEqual(
                        "SUMMARIZER_BASE_URL must not contain credentials "
                        "(userinfo).", message)
                    self.assertNotIn("user", message.replace("userinfo", ""))
                    self.assertNotIn("secret", message)
                    self.assertNotIn(url, message)
        plain = self.load({"SUMMARIZER_BASE_URL": "https://example.test/v1"})
        plain.validate_summarizer_base_url()
        self.load({}).validate_summarizer_base_url()

    def test_invalid_endpoint_error_does_not_quote_url(self):
        for url in ("http://user:secret@example.test/v1", "https://[invalid"):
            with self.subTest(url=url):
                loaded = self.load({"SUMMARIZER_BASE_URL": url})

                with self.assertRaises(RuntimeError) as caught:
                    loaded.validate_summarizer_base_url()

                message = str(caught.exception)
                self.assertEqual(
                    "SUMMARIZER_BASE_URL must be an absolute HTTPS URL.",
                    message)
                self.assertNotIn("secret", message)
                self.assertNotIn(url, message)
        at_in_path = self.load({
            "SUMMARIZER_BASE_URL": "https://example.test/v1/a@b?k=x@y"})
        at_in_path.validate_summarizer_base_url()

    def test_a_missing_base_url_still_passes_on_plain(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "plain"})

        loaded.validate_summarizer_base_url()

    def test_rejects_an_http_base_url_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible",
                            "SUMMARIZER_BASE_URL": "http://api.example.test/v1"})

        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            loaded.validate_summarizer_base_url()

    def test_rejects_a_hostless_base_url_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible",
                            "SUMMARIZER_BASE_URL": "https:///v1"})

        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            loaded.validate_summarizer_base_url()

    def test_rejects_an_invalid_port_on_the_openai_protocol(self):
        loaded = self.load({
            "SUMMARIZER_BACKEND": "openai-compatible",
            "SUMMARIZER_BASE_URL": "https://api.example.test:99999/v1"})

        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            loaded.validate_summarizer_base_url()

    def test_rejects_an_http_base_url_on_the_anthropic_protocol(self):
        loaded = self.load({
            "SUMMARIZER_BASE_URL": "http://api.example.test"})

        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_BASE_URL"):
            loaded.validate_summarizer_base_url()

    def test_accepts_an_explicit_https_base_url_on_the_anthropic_protocol(
            self):
        loaded = self.load({
            "SUMMARIZER_BASE_URL": "https://api.example.test"})

        loaded.validate_summarizer_base_url()

    def test_surrounding_whitespace_is_trimmed_before_it_is_stored(self):
        # The trimmed value is what validate_summarizer_base_url()
        # checks and what _build_client() later hands the SDK, so both
        # see the same canonical value, not just the check.
        loaded = self.load({
            "SUMMARIZER_BASE_URL": "  https://api.example.test/v1  "})

        self.assertEqual(
            "https://api.example.test/v1", loaded.summarizer_base_url)
        loaded.validate_summarizer_base_url()


class BlankSummarizerSettingTest(unittest.TestCase):
    """
    SUMMARIZER_API_KEY, SUMMARIZER_AUTH_TOKEN and SUMMARIZER_BASE_URL
    must read a whitespace-only value as unset, the same as an empty
    one: the space passes Python's own truthiness check, which used to
    read a stray space in .env as a configured credential or endpoint.
    """

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_whitespace_only_api_key_is_unset(self):
        loaded = self.load({"SUMMARIZER_API_KEY": "   ",
                            "SUMMARIZER_AUTH_TOKEN": "token"})

        self.assertIsNone(loaded.summarizer_api_key)

    def test_whitespace_only_auth_token_is_unset(self):
        loaded = self.load({"SUMMARIZER_AUTH_TOKEN": "   ",
                            "SUMMARIZER_API_KEY": "key"})

        self.assertIsNone(loaded.summarizer_auth_token)

    def test_whitespace_only_base_url_is_unset(self):
        loaded = self.load({"SUMMARIZER_BASE_URL": "   "})

        self.assertIsNone(loaded.summarizer_base_url)

    def test_whitespace_only_base_url_still_rejected_on_the_openai_protocol(self):
        loaded = self.load({"SUMMARIZER_BACKEND": "openai-compatible",
                            "SUMMARIZER_BASE_URL": "   "})

        self.assertIsNone(loaded.summarizer_base_url)
        with self.assertRaisesRegex(
                RuntimeError,
                "SUMMARIZER_BASE_URL.*SUMMARIZER_BACKEND=openai-compatible"):
            loaded.validate_summarizer_base_url()

    def test_whitespace_only_credential_does_not_satisfy_summarizer_auth(self):
        loaded = self.load({"SUMMARIZER_API_KEY": "   "})

        with self.assertRaisesRegex(
                RuntimeError,
                "SUMMARIZER_API_KEY or SUMMARIZER_AUTH_TOKEN is required"):
            loaded.validate_summarizer_auth()

    def test_nonblank_credential_content_is_kept(self):
        loaded = self.load({"SUMMARIZER_API_KEY": " key-with-space "})

        self.assertEqual(" key-with-space ", loaded.summarizer_api_key)

    def test_base_url_surrounding_whitespace_is_trimmed_unlike_a_credential(
            self):
        loaded = self.load({
            "SUMMARIZER_API_KEY": " key-with-space ",
            "SUMMARIZER_BASE_URL": "  https://api.example.test/v1  "})

        self.assertEqual(" key-with-space ", loaded.summarizer_api_key)
        self.assertEqual(
            "https://api.example.test/v1", loaded.summarizer_base_url)


# (env var name, Config field, default, minimum, maximum, a valid sample
# strictly inside the setting's range) for every integer setting.
# MAX_TOPICS has a fixed upper bound, since it names how many cards the
# fixed summary image grid can draw. Its sample is 5, not default + 1
# (7), which is outside that range. PORT is bounded by the largest TCP
# port, 65535. Every other setting has no fixed maximum. The sample of
# every setting except MAX_TOPICS is simply default + 1. The bound
# 'run' puts on LOOKBACK_HOURS depends on the current time, so it is not
# listed here: LookbackWindowTest covers it at fixed times instead.
NUMERIC_SETTINGS = (
    ("SUMMARIZER_MAX_RETRIES", "summarizer_max_retries", 2, 0, None, 3),
    ("MAX_OUTPUT_TOKENS", "max_output_tokens", 8000, 1, None, 8001),
    ("SUMMARIZER_TIMEOUT", "summarizer_timeout", 180, 1, None, 181),
    ("ARXIV_MAX_RESULTS", "arxiv_max_results", 60, 1, None, 61),
    ("LOOKBACK_HOURS", "lookback_hours", 24, 1, None, 25),
    ("MAX_TOPICS", "max_topics", 6, 1, 6, 5),
    ("HTTP_TIMEOUT", "http_timeout", 60, 1, None, 61),
    ("PORT", "port", 3000, 1, 65535, 3001),
)


class NumericSettingTest(unittest.TestCase):
    """
    Every integer setting reads unset and blank alike as its default,
    and refuses an explicit value that is not a whole number or that
    falls outside its range, instead of silently keeping the default.
    """

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_uses_the_default_when_unset(self):
        for name, field, default, _minimum, _maximum, _valid in NUMERIC_SETTINGS:
            with self.subTest(name=name):
                self.assertEqual(default, getattr(self.load({}), field))

    def test_uses_the_default_when_blank(self):
        for name, field, default, _minimum, _maximum, _valid in NUMERIC_SETTINGS:
            with self.subTest(name=name):
                loaded = self.load({name: "   "})
                self.assertEqual(default, getattr(loaded, field))

    def test_rejects_a_non_integer_value(self):
        for name, _field, _default, _minimum, _maximum, _valid in NUMERIC_SETTINGS:
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, name):
                    self.load({name: "not-a-number"})

    def test_keeps_a_valid_explicit_value(self):
        for name, field, _default, _minimum, _maximum, valid in NUMERIC_SETTINGS:
            with self.subTest(name=name):
                loaded = self.load({name: str(valid)})
                self.assertEqual(valid, getattr(loaded, field))

    def test_retries_accepts_zero(self):
        loaded = self.load({"SUMMARIZER_MAX_RETRIES": "0"})

        self.assertEqual(0, loaded.summarizer_max_retries)

    def test_retries_rejects_a_negative_value(self):
        with self.assertRaisesRegex(RuntimeError, "SUMMARIZER_MAX_RETRIES"):
            self.load({"SUMMARIZER_MAX_RETRIES": "-1"})

    def test_the_other_settings_reject_zero(self):
        for name, _field, _default, minimum, _maximum, _valid in NUMERIC_SETTINGS:
            if minimum == 0:
                continue
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, name):
                    self.load({name: "0"})

    def test_the_other_settings_reject_a_negative_value(self):
        for name, _field, _default, minimum, _maximum, _valid in NUMERIC_SETTINGS:
            if minimum == 0:
                continue
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, name):
                    self.load({name: "-1"})

    def test_settings_with_no_maximum_accept_a_large_value(self):
        for name, field, _default, _minimum, maximum, _valid in NUMERIC_SETTINGS:
            if maximum is not None:
                continue
            with self.subTest(name=name):
                loaded = self.load({name: "1000000"})
                self.assertEqual(1000000, getattr(loaded, field))

    def test_settings_with_a_maximum_accept_it(self):
        for name, field, _default, _minimum, maximum, _valid in NUMERIC_SETTINGS:
            if maximum is None:
                continue
            with self.subTest(name=name):
                loaded = self.load({name: str(maximum)})
                self.assertEqual(maximum, getattr(loaded, field))

    def test_settings_with_a_maximum_reject_one_above_it(self):
        for name, _field, _default, _minimum, maximum, _valid in NUMERIC_SETTINGS:
            if maximum is None:
                continue
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, name):
                    self.load({name: str(maximum + 1)})

    def test_max_topics_accepts_the_lower_bound(self):
        loaded = self.load({"MAX_TOPICS": "1"})

        self.assertEqual(1, loaded.max_topics)

    def test_max_topics_rejects_seven(self):
        with self.assertRaisesRegex(RuntimeError, "MAX_TOPICS"):
            self.load({"MAX_TOPICS": "7"})


# Fixed current times for the collection window bound, each with the
# number of whole hours between it and datetime.min in UTC, written out
# here rather than derived from the code under test.
MIDNIGHT_UTC = datetime(2026, 11, 15, tzinfo=timezone.utc)
MIDNIGHT_MAX_HOURS = 17758416
ONE_AM_UTC = datetime(2026, 11, 15, 1, tzinfo=timezone.utc)
ONE_AM_MAX_HOURS = 17758417


class LookbackWindowTest(unittest.TestCase):
    """
    'run' and load_config() bound LOOKBACK_HOURS by the window the
    collectors can subtract from the current UTC time, so a value they
    could not compute is refused at load time instead of raising
    OverflowError once collection has started.
    """

    def load(self, environment, dotenv=None, loader=None, now=MIDNIGHT_UTC):
        """ Load with a fixed current time, no real .env and a fake font. """
        loader = loader or config.load_run_config
        with mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(config, "_dotenv_values",
                                  return_value=dict(dotenv or {})), \
                mock.patch.object(config, "_utc_now", return_value=now,
                                  create=True), \
                mock.patch.object(config, "detect_font_path",
                                  return_value=None):
            return loader()

    def batch_loaders(self):
        return (("load_run_config", config.load_run_config),
                ("load_config", config.load_config))

    def test_the_bound_is_the_whole_hours_since_the_earliest_datetime(self):
        for now, expected in ((MIDNIGHT_UTC, MIDNIGHT_MAX_HOURS),
                              (ONE_AM_UTC, ONE_AM_MAX_HOURS)):
            with self.subTest(now=now):
                with mock.patch.object(config, "_utc_now", return_value=now,
                                       create=True):
                    self.assertEqual(expected, config.max_lookback_hours())

    def test_accepts_a_window_up_to_the_bound(self):
        for name, loader in self.batch_loaders():
            for hours in (1, 24, 72, MIDNIGHT_MAX_HOURS):
                with self.subTest(loader=name, hours=hours):
                    loaded = self.load({"LOOKBACK_HOURS": str(hours)},
                                       loader=loader)
                    self.assertEqual(hours, loaded.lookback_hours)

    def test_unset_and_blank_still_use_the_default(self):
        for name, loader in self.batch_loaders():
            for environment in ({}, {"LOOKBACK_HOURS": "  "}):
                with self.subTest(loader=name, environment=environment):
                    loaded = self.load(environment, loader=loader)
                    self.assertEqual(24, loaded.lookback_hours)

    def test_still_rejects_zero_a_negative_and_a_non_integer(self):
        for name, loader in self.batch_loaders():
            for raw in ("0", "-1", "1.5", "abc"):
                with self.subTest(loader=name, raw=raw):
                    with self.assertRaisesRegex(RuntimeError,
                                                "LOOKBACK_HOURS"):
                        self.load({"LOOKBACK_HOURS": raw}, loader=loader)

    def test_rejects_a_window_beyond_the_datetime_range(self):
        for name, loader in self.batch_loaders():
            for raw in (str(MIDNIGHT_MAX_HOURS + 1), "100000000",
                        str(10 ** 100)):
                with self.subTest(loader=name, raw=raw):
                    with self.assertRaisesRegex(
                            RuntimeError,
                            "LOOKBACK_HOURS.*representable UTC datetime"):
                        self.load({"LOOKBACK_HOURS": raw}, loader=loader)

    def test_the_bound_follows_the_current_time(self):
        for name, loader in self.batch_loaders():
            with self.subTest(loader=name):
                loaded = self.load(
                    {"LOOKBACK_HOURS": str(ONE_AM_MAX_HOURS)},
                    loader=loader, now=ONE_AM_UTC)
                self.assertEqual(ONE_AM_MAX_HOURS, loaded.lookback_hours)
                with self.assertRaisesRegex(RuntimeError, "LOOKBACK_HOURS"):
                    self.load({"LOOKBACK_HOURS": str(ONE_AM_MAX_HOURS + 1)},
                              loader=loader, now=ONE_AM_UTC)

    def test_the_bound_can_follow_the_end_of_a_past_window(self):
        end = datetime(1, 1, 3, 15, tzinfo=timezone.utc)
        self.assertEqual(63, config.max_lookback_hours(end))
        config.Config(lookback_hours=63).validate_lookback_window(end)
        with self.assertRaisesRegex(
                RuntimeError,
                "LOOKBACK_HOURS is above 63. It must be 63 or less, because "
                "the window must not extend before the earliest "
                "representable UTC datetime"):
            config.Config(lookback_hours=64).validate_lookback_window(end)

    def test_applies_the_bound_to_a_value_from_dotenv(self):
        for name, loader in self.batch_loaders():
            with self.subTest(loader=name):
                loaded = self.load(
                    {}, dotenv={"LOOKBACK_HOURS": str(MIDNIGHT_MAX_HOURS)},
                    loader=loader)
                self.assertEqual(MIDNIGHT_MAX_HOURS, loaded.lookback_hours)
                with self.assertRaisesRegex(RuntimeError, "LOOKBACK_HOURS"):
                    self.load({}, dotenv={"LOOKBACK_HOURS": "100000000"},
                              loader=loader)

    def test_judges_the_effective_value_of_environment_over_dotenv(self):
        for name, loader in self.batch_loaders():
            with self.subTest(loader=name):
                loaded = self.load({"LOOKBACK_HOURS": "72"},
                                   dotenv={"LOOKBACK_HOURS": "100000000"},
                                   loader=loader)
                self.assertEqual(72, loaded.lookback_hours)
                with self.assertRaisesRegex(RuntimeError, "LOOKBACK_HOURS"):
                    self.load({"LOOKBACK_HOURS": "100000000"},
                              dotenv={"LOOKBACK_HOURS": "72"}, loader=loader)

    def test_a_replaced_window_is_not_read(self):
        loaded = self.load(
            {"LOOKBACK_HOURS": "100000000"},
            loader=lambda: config.load_run_config(("lookback_hours",)))

        self.assertEqual(24, loaded.lookback_hours)

    def test_render_keeps_its_positive_integer_check(self):
        loaded = self.load({"LOOKBACK_HOURS": "100000000"},
                           loader=config.load_render_config)

        self.assertEqual(100000000, loaded.lookback_hours)
        with self.assertRaisesRegex(RuntimeError, "LOOKBACK_HOURS"):
            self.load({"LOOKBACK_HOURS": "0"},
                      loader=config.load_render_config)

    def test_demo_list_and_viewer_ignore_the_window(self):
        for loader in (config.load_demo_config, config.load_list_config,
                       config.load_viewer_config):
            with self.subTest(loader=loader.__name__):
                loaded = self.load({"LOOKBACK_HOURS": "100000000"},
                                   loader=loader)
                self.assertEqual(24, loaded.lookback_hours)


class FontUsabilityTest(unittest.TestCase):
    """
    is_usable_font_path() is the one place that decides whether a font
    file is usable, for an automatic candidate, an explicit setting and
    the CLI option alike. The Pillow load itself is mocked, so no case
    here depends on a font actually installed on the host.
    """

    def test_a_missing_path_is_unusable(self):
        self.assertFalse(config.is_usable_font_path("/no/such/font.ttf"))

    def test_a_directory_is_unusable(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertFalse(config.is_usable_font_path(directory))

    def test_an_existing_file_pillow_can_load_is_usable(self):
        with tempfile.NamedTemporaryFile(suffix=".ttf") as handle:
            with mock.patch.object(config.ImageFont, "truetype") as truetype:
                self.assertTrue(config.is_usable_font_path(handle.name))
            truetype.assert_called_once()

    def test_an_existing_file_pillow_cannot_load_is_unusable(self):
        with tempfile.NamedTemporaryFile(suffix=".ttf") as handle:
            with mock.patch.object(config.ImageFont, "truetype",
                                   side_effect=OSError("not a font")):
                self.assertFalse(config.is_usable_font_path(handle.name))


class AutomaticFontDetectionTest(unittest.TestCase):
    """ detect_font_path() probes CJK_FONT_CANDIDATES for automatic mode. """

    def test_selects_the_first_usable_candidate(self):
        with mock.patch.object(config, "CJK_FONT_CANDIDATES",
                              ("a", "b", "c")):
            with mock.patch.object(config, "is_usable_font_path",
                                   side_effect=lambda path: path == "b"):
                self.assertEqual("b", config.detect_font_path())

    def test_probes_candidates_in_the_existing_order(self):
        probed = []

        def record(path):
            probed.append(path)
            return False

        with mock.patch.object(config, "CJK_FONT_CANDIDATES",
                              ("a", "b", "c")):
            with mock.patch.object(config, "is_usable_font_path",
                                   side_effect=record):
                config.detect_font_path()

        self.assertEqual(["a", "b", "c"], probed)

    def test_none_when_no_candidate_is_usable(self):
        with mock.patch.object(config, "CJK_FONT_CANDIDATES", ("a", "b")):
            with mock.patch.object(config, "is_usable_font_path",
                                   return_value=False):
                self.assertIsNone(config.detect_font_path())


class ExplicitFontPathTest(unittest.TestCase):
    """
    resolve_font_path() is what an environment or .env value goes
    through: automatic detection when unset or blank, and a strict,
    non-repaired check of the exact path otherwise.
    """

    def test_none_uses_automatic_detection(self):
        with mock.patch.object(config, "detect_font_path",
                               return_value="/auto/font.ttf") as detect:
            self.assertEqual("/auto/font.ttf", config.resolve_font_path(None))

        detect.assert_called_once()

    def test_blank_and_whitespace_only_use_automatic_detection(self):
        with mock.patch.object(config, "detect_font_path",
                               return_value="/auto/font.ttf") as detect:
            self.assertEqual("/auto/font.ttf", config.resolve_font_path(""))
            self.assertEqual("/auto/font.ttf",
                            config.resolve_font_path("   "))

        self.assertEqual(2, detect.call_count)

    def test_a_valid_explicit_path_is_used_exactly(self):
        with mock.patch.object(config, "is_usable_font_path",
                               return_value=True):
            self.assertEqual("/explicit/font.ttf",
                            config.resolve_font_path("/explicit/font.ttf"))

    def test_an_invalid_explicit_path_is_refused_without_probing(self):
        with mock.patch.object(config, "is_usable_font_path",
                               return_value=False):
            with mock.patch.object(config, "detect_font_path") as detect:
                with self.assertRaisesRegex(RuntimeError,
                                            "AI_DIGEST_FONT_PATH"):
                    config.resolve_font_path("/bad/font.ttf")

        detect.assert_not_called()


class FontPathConfigurationTest(unittest.TestCase):
    """ AI_DIGEST_FONT_PATH resolved end to end through load_config(). """

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_unset_font_path_uses_automatic_detection(self):
        with mock.patch.object(config, "detect_font_path",
                               return_value="/auto/font.ttf") as detect:
            loaded = self.load({})

        self.assertEqual("/auto/font.ttf", loaded.font_path)
        detect.assert_called_once()

    def test_valid_explicit_font_path_is_used_exactly(self):
        with mock.patch.object(config, "is_usable_font_path",
                               return_value=True):
            loaded = self.load({"AI_DIGEST_FONT_PATH": "/explicit/font.ttf"})

        self.assertEqual("/explicit/font.ttf", loaded.font_path)

    def test_invalid_explicit_font_path_fails_the_load(self):
        with mock.patch.object(config, "is_usable_font_path",
                               return_value=False):
            with self.assertRaisesRegex(RuntimeError, "AI_DIGEST_FONT_PATH"):
                self.load({"AI_DIGEST_FONT_PATH": "/bad/font.ttf"})


class NewsFeedUrlsTest(unittest.TestCase):
    """
    validated_news_feed_urls() and Config.validate_news_feed_urls() must
    require every configured feed to be an absolute HTTPS URL, without
    load_config() itself rejecting a non-HTTPS value: that is what lets a
    valid --news-feed-urls override win over an invalid lower-priority
    environment or .env value for one invocation.
    """

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_the_default_list_passes(self):
        config.validated_news_feed_urls(config.split_csv(
            config.DEFAULT_NEWS_FEED_URLS))

    def test_a_plain_https_url_passes(self):
        self.assertEqual(
            ["https://example.test/feed"],
            config.validated_news_feed_urls(["https://example.test/feed"]))

    def test_a_port_and_query_https_url_passes(self):
        url = "https://example.test:8443/feed?format=atom"
        self.assertEqual([url], config.validated_news_feed_urls([url]))

    def test_an_http_url_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "NEWS_FEED_URLS"):
            config.validated_news_feed_urls(["http://example.test/feed"])

    def test_a_relative_url_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "NEWS_FEED_URLS"):
            config.validated_news_feed_urls(["example.test/feed"])

    def test_a_hostless_https_url_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "NEWS_FEED_URLS"):
            config.validated_news_feed_urls(["https:///feed"])

    SECRET = "hunter2-not-real"

    def credential_urls(self):
        return [
            "https://reader:{0}@feeds.example.org/rss".format(self.SECRET),
            "https://{0}@feeds.example.org/rss".format(self.SECRET),
            "https://@feeds.example.org/rss",
            "http://reader:{0}@feeds.example.org/rss".format(self.SECRET),
        ]

    def test_a_credential_url_is_rejected_without_quoting_it(self):
        for url in self.credential_urls():
            with self.subTest(url=url):
                with self.assertRaises(RuntimeError) as caught:
                    config.validated_news_feed_urls(
                        ["https://ok.example.test/feed", url])
                message = str(caught.exception)
                self.assertIn("NEWS_FEED_URLS item 2", message)
                self.assertNotIn(self.SECRET, message)
                self.assertNotIn("reader", message)
                self.assertNotIn("feeds.example.org", message)

    def test_an_environment_value_is_rejected_before_collecting(self):
        loaded = self.load({
            "NEWS_FEED_URLS": "https://ok.example.test/feed," +
            self.credential_urls()[0]})

        with self.assertRaises(RuntimeError) as caught:
            loaded.validate_news_feed_urls()
        self.assertNotIn(self.SECRET, str(caught.exception))

    def test_a_dotenv_value_is_rejected_before_collecting(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(config, "_dotenv_values", return_value={
                    "NEWS_FEED_URLS": self.credential_urls()[1]}):
            loaded = config.load_config()

        with self.assertRaises(RuntimeError) as caught:
            loaded.validate_news_feed_urls()
        self.assertNotIn(self.SECRET, str(caught.exception))

    def test_a_command_line_value_is_rejected_without_the_secret(self):
        import argparse

        import cli
        with self.assertRaises(argparse.ArgumentTypeError) as caught:
            cli.news_feed_urls_option(self.credential_urls()[0])
        self.assertNotIn(self.SECRET, str(caught.exception))

    def test_run_fails_before_collecting_and_logs_no_secret(self):
        import cli
        from ai_digest import CollectionResult
        configured = config.Config(
            summarizer_backend="plain",
            news_feed_urls=[self.credential_urls()[0]])

        with mock.patch.object(cli, "collect_entries",
                               return_value=CollectionResult()) as collect, \
                self.assertLogs(cli.logger, "ERROR") as logs:
            status = cli.command_run(cli.parse_args(["run"]), configured)

        self.assertEqual(1, status)
        collect.assert_not_called()
        self.assertNotIn(self.SECRET, " ".join(logs.output))

    def test_a_credential_free_url_with_an_at_sign_in_the_path_passes(self):
        url = "https://example.test/feed/@news"
        self.assertEqual([url], config.validated_news_feed_urls([url]))

    def test_a_mixed_list_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "NEWS_FEED_URLS"):
            config.validated_news_feed_urls(
                ["https://example.test/good", "http://example.test/bad"])

    def test_an_empty_list_passes(self):
        self.assertEqual([], config.validated_news_feed_urls([]))

    def test_a_blank_setting_resolves_to_an_empty_list_and_passes(self):
        loaded = self.load({"NEWS_FEED_URLS": ""})

        self.assertEqual([], loaded.news_feed_urls)
        loaded.validate_news_feed_urls()

    def test_config_validate_news_feed_urls_rejects_a_non_https_url(self):
        loaded = self.load({"NEWS_FEED_URLS": "http://example.test/feed"})

        with self.assertRaisesRegex(RuntimeError, "NEWS_FEED_URLS"):
            loaded.validate_news_feed_urls()

    def test_the_load_itself_does_not_reject_a_non_https_url(self):
        # Loading must not enforce this so that a valid CLI override can
        # still win over an invalid lower-priority raw value. Only the
        # explicit call is where an invalid effective value fails.
        loaded = self.load({"NEWS_FEED_URLS": "http://example.test/feed"})

        self.assertEqual(["http://example.test/feed"],
                         loaded.news_feed_urls)


DEFAULT_CATEGORIES = ["cs.AI", "cs.LG", "cs.CL", "cs.CV", "cs.CR"]
DEFAULT_FEEDS = [
    "https://openai.com/news/rss.xml",
    "https://blog.google/technology/ai/rss/",
    "https://huggingface.co/blog/feed.xml",
    "https://research.google/blog/rss/",
    "https://machinelearning.apple.com/rss.xml",
    "https://www.microsoft.com/en-us/research/blog/feed/",
    "https://developer.nvidia.com/blog/feed",
]


class DefaultSourceTest(unittest.TestCase):
    """The default sources are fixed in value and order and stay overridable."""

    def load(self, environment):
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(config, "load_dotenv", None):
                return config.load_config()

    def test_default_categories_and_feeds(self):
        loaded = self.load({})

        self.assertEqual(DEFAULT_CATEGORIES, loaded.arxiv_categories)
        self.assertEqual(DEFAULT_FEEDS, loaded.news_feed_urls)
        self.assertEqual(60, loaded.arxiv_max_results)
        self.assertEqual(24, loaded.lookback_hours)

    def test_default_feeds_are_https(self):
        config.validated_news_feed_urls(DEFAULT_FEEDS)

    def test_explicit_settings_replace_the_defaults(self):
        loaded = self.load({"ARXIV_CATEGORIES": "cs.RO",
                            "NEWS_FEED_URLS": "https://example.test/feed"})

        self.assertEqual(["cs.RO"], loaded.arxiv_categories)
        self.assertEqual(["https://example.test/feed"],
                         loaded.news_feed_urls)

    def test_an_empty_feed_list_disables_news(self):
        self.assertEqual([], self.load({"NEWS_FEED_URLS": ""}).news_feed_urls)

    def test_env_example_matches_the_defaults(self):
        path = os.path.join(config.BASE_DIR, ".env.example")
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        values = dict(line.split("=", 1) for line in lines
                      if line.startswith(("ARXIV_CATEGORIES=",
                                          "NEWS_FEED_URLS=")))

        self.assertEqual(",".join(DEFAULT_CATEGORIES),
                         values["ARXIV_CATEGORIES"])
        self.assertEqual(",".join(DEFAULT_FEEDS), values["NEWS_FEED_URLS"])


if __name__ == "__main__":
    unittest.main()
