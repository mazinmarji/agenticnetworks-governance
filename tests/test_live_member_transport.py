"""Verify ID-based public fetches and fail-closed member selection."""

import io
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

from scripts import verify_live_members as verifier


class LiveMemberTransportTests(unittest.TestCase):
    def test_raw_id_request_encodes_path_and_ref_without_credentials(self):
        with patch.object(verifier.urllib.request, "urlopen", return_value=io.BytesIO(b"contract")) as get:
            self.assertEqual(verifier._fetch(123, "nested/my file.nyx", "release/v1"), "contract")
        request = get.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repositories/123/contents/nested/my%20file.nyx?ref=release%2Fv1")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("Accept"), "application/vnd.github.raw+json")
        self.assertIsNone(request.get_header("Authorization"))

    def test_contract_and_its_relative_policy_use_the_same_repository_id(self):
        source = {"repository_id": 123, "contract": "nested/service.nyx"}
        with patch.object(verifier, "_fetch", side_effect=["ref: org-policy.yaml#Policy\n", "{}"]) as fetch:
            with patch.object(verifier.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as check:
                self.assertEqual(verifier._verify_member("service.nyx", source, {"policies": {}}), ([], None))
        self.assertEqual([call.args for call in fetch.call_args_list], [(123, "nested/service.nyx"), (123, "nested/org-policy.yaml")])
        check.assert_called_once()

    def test_invalid_public_id_fails_without_fetch(self):
        for invalid in (None, "123", 0, True):
            with self.subTest(repository_id=invalid):
                with patch.object(verifier, "_fetch") as fetch:
                    failures, note = verifier._verify_member("service.nyx", {"repository_id": invalid, "contract": "service.nyx"}, {})
                self.assertIn("repository_id", failures[0])
                self.assertIsNone(note)
                fetch.assert_not_called()

    def test_private_member_is_deferred_without_fetch(self):
        source = {"repo": "owner/private", "contract": "service.nyx", "visibility": "private"}
        with patch.object(verifier, "_fetch") as fetch:
            failures, note = verifier._verify_member("service.nyx", source, {})
        self.assertFalse(failures)
        self.assertIn("deferred", note)
        fetch.assert_not_called()

    def test_missing_public_contract_fails_without_retrying_an_owner_url(self):
        error = urllib.error.HTTPError("https://api.github.com", 404, "missing", {}, None)
        with patch.object(verifier.urllib.request, "urlopen", side_effect=error) as get:
            failures, note = verifier._verify_member("service.nyx", {"repository_id": 123, "contract": "service.nyx"}, {})
        self.assertIn("HTTP 404", failures[0])
        self.assertIsNone(note)
        self.assertEqual(get.call_count, 1)
