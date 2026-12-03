from django.test import TestCase
from oauth2_provider.models import RefreshToken

from api.tests.test_pkce_required import AuthorizationCodeFlowMixin


class RefreshReplayTests(AuthorizationCodeFlowMixin, TestCase):

    def test_normal_refresh_rotates_tokens_and_preserves_the_family(self):
        initial_payload = self._issue_authorization_code_tokens()

        first_response = self._refresh(initial_payload['refresh_token'])

        self.assertEqual(first_response.status_code, 200, first_response.content)
        first_payload = first_response.json()
        self.assertNotEqual(
            first_payload['refresh_token'], initial_payload['refresh_token'],
        )
        initial_token = self._refresh_token_record(initial_payload['refresh_token'])
        first_token = self._refresh_token_record(first_payload['refresh_token'])
        self.assertIsNotNone(initial_token.revoked)
        self.assertIsNone(first_token.revoked)
        self.assertIsNotNone(first_token.token_family)
        self.assertEqual(first_token.token_family, initial_token.token_family)
        self._assert_access_token_works(first_payload['access_token'])

        second_response = self._refresh(first_payload['refresh_token'])

        self.assertEqual(second_response.status_code, 200, second_response.content)
        second_token = self._refresh_token_record(second_response.json()['refresh_token'])
        self.assertEqual(second_token.token_family, initial_token.token_family)
        self.assertIsNone(second_token.revoked)

    def test_stale_replay_revokes_only_its_token_family(self):
        target_r0 = self._issue_authorization_code_tokens()
        target_r1_response = self._refresh(target_r0['refresh_token'])
        self.assertEqual(target_r1_response.status_code, 200, target_r1_response.content)
        target_r1 = target_r1_response.json()

        unrelated_r0 = self._issue_authorization_code_tokens()
        unrelated_r1_response = self._refresh(unrelated_r0['refresh_token'])
        self.assertEqual(
            unrelated_r1_response.status_code, 200, unrelated_r1_response.content,
        )
        unrelated_r1 = unrelated_r1_response.json()
        target_family = self._refresh_token_record(target_r0['refresh_token']).token_family
        unrelated_family = self._refresh_token_record(
            unrelated_r0['refresh_token'],
        ).token_family
        self.assertNotEqual(target_family, unrelated_family)

        replay_response = self._refresh(target_r0['refresh_token'])

        self.assertEqual(replay_response.status_code, 400, replay_response.content)
        self.assertEqual(replay_response.json()['error'], 'invalid_grant')
        target_tokens = RefreshToken.objects.filter(token_family=target_family)
        self.assertEqual(target_tokens.count(), 2)
        for token in target_tokens:
            self.assertIsNotNone(token.revoked)
            self.assertIsNone(token.access_token)

        revoked_successor_response = self._refresh(target_r1['refresh_token'])
        self.assertEqual(
            revoked_successor_response.status_code, 400, revoked_successor_response.content,
        )
        self.assertEqual(revoked_successor_response.json()['error'], 'invalid_grant')

        unrelated_r2_response = self._refresh(unrelated_r1['refresh_token'])
        self.assertEqual(
            unrelated_r2_response.status_code, 200, unrelated_r2_response.content,
        )
        unrelated_r2 = unrelated_r2_response.json()
        unrelated_r2_record = self._refresh_token_record(unrelated_r2['refresh_token'])
        self.assertEqual(unrelated_r2_record.token_family, unrelated_family)
        self.assertIsNone(unrelated_r2_record.revoked)
        self._assert_access_token_works(unrelated_r2['access_token'])

    def test_fresh_authorization_code_login_recovers_after_family_revocation(self):
        initial_payload = self._issue_authorization_code_tokens()
        rotated_response = self._refresh(initial_payload['refresh_token'])
        self.assertEqual(rotated_response.status_code, 200, rotated_response.content)
        rotated_payload = rotated_response.json()
        revoked_family = self._refresh_token_record(
            initial_payload['refresh_token'],
        ).token_family

        replay_response = self._refresh(initial_payload['refresh_token'])

        self.assertEqual(replay_response.status_code, 400, replay_response.content)
        rotated_token = self._refresh_token_record(rotated_payload['refresh_token'])
        self.assertIsNotNone(rotated_token.revoked)

        fresh_payload = self._issue_authorization_code_tokens()
        fresh_token = self._refresh_token_record(fresh_payload['refresh_token'])
        self.assertIsNone(fresh_token.revoked)
        self.assertIsNotNone(fresh_token.token_family)
        self.assertNotEqual(fresh_token.token_family, revoked_family)

        fresh_refresh_response = self._refresh(fresh_payload['refresh_token'])
        self.assertEqual(
            fresh_refresh_response.status_code, 200, fresh_refresh_response.content,
        )
        self._assert_access_token_works(fresh_refresh_response.json()['access_token'])
