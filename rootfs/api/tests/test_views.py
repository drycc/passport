"""
Test cases for API views
"""
import hashlib
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlencode

from django.test import TestCase, RequestFactory, override_settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework import status
from oauth2_provider.models import AccessToken
from social_django.models import UserSocialAuth
from django.core.cache import cache

from api.views import (
    ReadinessCheckView, LivenessCheckView, ActivateAccount
)
from api.forms import RegistrationForm
from api.models import Application, Message, MessagePreference

User = get_user_model()


def _create_bearer_credentials(user, token, scope):
    AccessToken.objects.create(
        user=user,
        token=token,
        expires=timezone.now() + timedelta(hours=1),
        scope=scope,
    )
    return {'HTTP_AUTHORIZATION': f'Bearer {token}'}


class TestReadinessCheckView(TestCase):
    """Test readiness check view"""

    def test_readiness_check_get(self):
        request = RequestFactory().get('/readiness/')
        response = ReadinessCheckView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), 'OK')

    def test_readiness_check_head(self):
        request = RequestFactory().head('/readiness/')
        response = ReadinessCheckView.as_view()(request)
        self.assertEqual(response.status_code, 200)


class TestLivenessCheckView(TestCase):
    """Test liveness check view"""

    def test_liveness_check_get(self):
        request = RequestFactory().get('/liveness/')
        response = LivenessCheckView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), 'OK')

    def test_liveness_check_head(self):
        request = RequestFactory().head('/liveness/')
        response = LivenessCheckView.as_view()(request)
        self.assertEqual(response.status_code, 200)


class TestRegistrationView(TestCase):
    """Test registration view"""

    def setUp(self):
        self.factory = RequestFactory()

    def test_registration_form_valid(self):
        form_data = {
            'username': 'testuser',
            'email': 'test@example.com',
            'password1': 'testpassword123',
            'password2': 'testpassword123'
        }
        form = RegistrationForm(data=form_data)
        self.assertTrue(form.is_valid())

    @patch('api.views.web.settings.REGISTRATION_ENABLED', False)
    def test_registration_get_disabled(self):
        response = self.client.get(reverse('registration'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'The registration function of drycc passport is not enabled.',
            status_code=200,
        )

    @patch('api.views.web.settings.REGISTRATION_ENABLED', True)
    @patch('api.views.web.settings.EMAIL_HOST', '')
    def test_registration_post_creates_active_user_when_email_disabled(self):
        response = self.client.post(reverse('registration'), {
            'username': 'newuser',
            'email': 'new@example.com',
            'password1': 'testpassword123',
            'password2': 'testpassword123',
            'h-captcha-response': 'PASSED',
        })

        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username='newuser')
        self.assertTrue(user.is_active)

    @patch('api.views.web.settings.REGISTRATION_ENABLED', True)
    @patch('api.views.web.settings.EMAIL_HOST', 'smtp.example.com')
    @patch('api.views.web.send_activation_email')
    def test_registration_post_sends_activation_email_when_email_enabled(
        self, mock_send_activation_email
    ):
        response = self.client.post(reverse('registration'), {
            'username': 'inactiveuser',
            'email': 'inactive@example.com',
            'password1': 'testpassword123',
            'password2': 'testpassword123',
            'h-captcha-response': 'PASSED',
        })

        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username='inactiveuser')
        self.assertFalse(user.is_active)
        mock_send_activation_email.assert_called_once()

    @patch('api.views.web.settings.REGISTRATION_ENABLED', True)
    @patch('api.views.web.settings.EMAIL_HOST', 'smtp.example.com')
    def test_registration_post_keeps_activation_token_valid(self):
        """The activation token mailed during registration must still
        verify after the view returns.

        Regression: the view saved the user and mailed the token, then
        ModelFormMixin.form_valid saved the form a second time, re-salting
        the password on the same row and invalidating the emailed token.
        """
        from api.utils import activation_token_generator

        captured = {}

        def capture(request, user):
            captured['token'] = activation_token_generator.make_token(user)

        with patch('api.views.web.send_activation_email',
                   side_effect=capture):
            response = self.client.post(reverse('registration'), {
                'username': 'tokenuser',
                'email': 'token@example.com',
                'password1': 'testpassword123',
                'password2': 'testpassword123',
                'h-captcha-response': 'PASSED',
            })

        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username='tokenuser')
        self.assertFalse(user.is_active)
        self.assertTrue(
            activation_token_generator.check_token(user, captured['token']))


class TestActivateAccount(TestCase):
    """Test account activation view"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123',
            is_active=False
        )
        self.factory = RequestFactory()

    def test_activate_account_invalid_token(self):
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        from django.contrib.messages.storage.fallback import FallbackStorage

        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        request = self.factory.get(f'/activate/{uid}/invalid-token/')
        setattr(request, 'session', 'session')
        messages = FallbackStorage(request)
        setattr(request, '_messages', messages)
        response = ActivateAccount.as_view()(request, uidb64=uid, token='invalid-token')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/user/activate/fail/')

    def test_activate_account_rejects_active_user_without_session(self):
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        from django.contrib.messages.storage.fallback import FallbackStorage
        from api.utils import activation_token_generator

        self.user.is_active = True
        self.user.save()
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = activation_token_generator.make_token(self.user)
        request = self.factory.get(f'/activate/{uid}/{token}/')
        request.session = self.client.session
        messages = FallbackStorage(request)
        setattr(request, '_messages', messages)

        response = ActivateAccount.as_view()(request, uidb64=uid, token=token)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/user/activate/fail/')
        self.assertNotIn('_auth_user_id', request.session)

    def test_activate_account_valid_token(self):
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        from django.contrib.messages.storage.fallback import FallbackStorage
        from api.utils import activation_token_generator

        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = activation_token_generator.make_token(self.user)
        request = self.factory.get(f'/activate/{uid}/{token}/')
        request.session = self.client.session
        messages = FallbackStorage(request)
        setattr(request, '_messages', messages)

        response = ActivateAccount.as_view()(request, uidb64=uid, token=token)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/user/activate/done/')
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)


class TestUserDetailView(APITestCase):
    """Test user detail viewset"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.client.force_login(user=self.user)

    def test_get_user_detail(self):
        url = '/user/info'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['username'], 'testuser')

    def test_get_user_detail_with_openid_token(self):
        self.client.logout()
        credentials = _create_bearer_credentials(
            self.user, 'detail-openid-get-token', 'openid'
        )

        response = self.client.get('/user/info', **credentials)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['username'], 'testuser')

    def test_get_user_detail_rejects_profile_only_token(self):
        self.client.logout()
        credentials = _create_bearer_credentials(
            self.user, 'detail-profile-get-token', 'profile'
        )

        response = self.client.get('/user/info', **credentials)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    @patch('api.views.api.settings.EMAIL_HOST', 'smtp.example.com')
    @patch('api.views.api.render_to_string', return_value='mail-body')
    def test_update_user_detail_sends_confirmation_email_and_caches_data(self, _mock_render):
        url = '/user/info'
        response = self.client.put(url, {'first_name': 'Updated'})

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, '')
        self.assertEqual(cache.get(f'user:serializer:{self.user.pk}'), {'first_name': 'Updated'})

    @patch('api.views.api.settings.EMAIL_HOST', '')
    def test_update_user_detail_saves_immediately_without_smtp(self):
        response = self.client.put('/user/info', {'first_name': 'Updated'})

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Updated')

    def test_update_user_detail_fails_validation(self):
        url = '/user/info'
        response = self.client.put(url, {'email': 'invalid-email'})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('email', response.data)

    def test_update_user_detail_with_openid_token(self):
        self.client.logout()
        credentials = _create_bearer_credentials(
            self.user, 'detail-openid-put-token', 'openid'
        )

        response = self.client.put(
            '/user/info', {'first_name': 'OAuth'}, **credentials
        )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'OAuth')

    def test_update_user_detail_rejects_profile_only_token(self):
        self.client.logout()
        credentials = _create_bearer_credentials(
            self.user, 'detail-profile-put-token', 'profile'
        )

        response = self.client.put(
            '/user/info', {'first_name': 'Rejected'}, **credentials
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, '')


class TestUserEmailView(APITestCase):
    """Test user email viewset"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.client.force_login(user=self.user)

    def test_get_user_email(self):
        response = self.client.get('/user/email')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], 'test@example.com')

    def test_get_user_email_with_openid_token(self):
        self.client.logout()
        credentials = _create_bearer_credentials(
            self.user, 'email-openid-get-token', 'openid'
        )

        response = self.client.get('/user/email', **credentials)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], 'test@example.com')

    def test_get_user_email_rejects_profile_only_token(self):
        self.client.logout()
        credentials = _create_bearer_credentials(
            self.user, 'email-profile-get-token', 'profile'
        )

        response = self.client.get('/user/email', **credentials)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class TestUserTokensView(APITestCase):
    """Test user tokens viewset"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.client.force_authenticate(user=self.user)
        self.token = AccessToken.objects.create(
            user=self.user,
            token='tokentest',
            application=None,
            expires='9999-01-01T00:00:00Z',
            scope='read write'
        )

    def test_list_user_tokens(self):
        url = reverse('user_tokens')
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['results']), 1)
        self.assertEqual(
            set(response.data['results'][0]),
            {'id', 'application', 'expires', 'scope', 'created', 'updated'},
        )

    def test_list_user_tokens_does_not_expose_raw_token(self):
        response = self.client.get(reverse('user_tokens'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn(self.token.token, response.content.decode())

    def test_delete_user_token(self):
        url = reverse('user_grants', args=[self.token.id])
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(AccessToken.objects.filter(id=self.token.id).exists())


class TestUserAccountPasswordView(APITestCase):
    """Test user account password view"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='oldpassword123'
        )
        self.client.force_authenticate(user=self.user)

    def test_update_password_valid(self):
        url = '/user/password'
        data = {
            'password': 'oldpassword123',
            'new_password': 'newpassword123'
        }
        response = self.client.put(url, data)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('newpassword123'))

    def test_update_password_rejects_wrong_current_password(self):
        response = self.client.put('/user/password', {
            'password': 'wrongpassword123',
            'new_password': 'newpassword123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['detail'], 'Current password does not match')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))

    def test_update_password_rejects_short_new_password(self):
        response = self.client.put('/user/password', {
            'password': 'oldpassword123',
            'new_password': 'short',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))

    def test_update_password_requires_new_password(self):
        response = self.client.put('/user/password', {
            'password': 'oldpassword123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['detail'], 'new_password is a required field')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))

    def test_update_password_requires_current_password(self):
        response = self.client.put('/user/password', {
            'new_password': 'newpassword123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['detail'], 'password is a required field')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))

    @patch('api.views.api.settings.LDAP_ENDPOINT', 'ldap://ldap.example.com')
    def test_update_password_rejects_ldap(self):
        response = self.client.put('/user/password', {
            'password': 'oldpassword123',
            'new_password': 'newpassword123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data['detail'], 'You cannot change user info when ldap is enabled.'
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))

    def test_update_password_rejects_unauthenticated(self):
        self.client.force_authenticate(user=None)

        response = self.client.put('/user/password', {
            'password': 'oldpassword123',
            'new_password': 'newpassword123',
        })

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))


class TestIdentityProviderView(APITestCase):

    @patch('api.views.api.settings.SOCIAL_AUTH_FEISHU_KEY', 'key')
    @patch('api.views.api.settings.SOCIAL_AUTH_FEISHU_SECRET', 'secret')
    @patch('api.views.api.settings.SOCIAL_AUTH_GOOGLE_KEY', '')
    @patch('api.views.api.settings.SOCIAL_AUTH_GOOGLE_SECRET', '')
    def test_only_configured_identity_providers_are_returned(self):
        response = self.client.get(reverse('user_identity_providers'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(response.data['count'], 1)
        provider_names = [item['name'] for item in response.data['results']]
        self.assertIn('feishu', provider_names)
        self.assertNotIn('google', provider_names)


class TestUserIdentityView(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='identity-user',
            email='identity@example.com',
            password='testpass123'
        )
        self.other_user = User.objects.create_user(
            username='other-user',
            email='other@example.com',
            password='testpass123'
        )
        self.identity = UserSocialAuth.objects.create(
            user=self.user,
            provider='feishu',
            uid='uid-1',
            extra_data={'email': 'identity@example.com'}
        )
        self.other_identity = UserSocialAuth.objects.create(
            user=self.other_user,
            provider='github',
            uid='uid-2',
            extra_data={'email': 'other@example.com'}
        )
        self.client.force_authenticate(user=self.user)

    def test_list_user_identities(self):
        response = self.client.get(reverse('user_identities-list'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['provider'], 'feishu')

    def test_delete_own_identity(self):
        response = self.client.delete(reverse('user_identities-detail', args=[self.identity.id]))

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(UserSocialAuth.objects.filter(id=self.identity.id).exists())

    def test_cannot_delete_other_user_identity(self):
        response = self.client.delete(
            reverse('user_identities-detail', args=[self.other_identity.id])
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class TestOAuthPendingAndCreateView(APITestCase):

    def setUp(self):
        self.client_handler = self.client.handler

    def _set_pending_oauth(self, email='new@example.com'):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': email,
            'uid': 'pending-uid',
            'extra_data': {'email': email},
        }
        session.save()

    def test_oauth_pending_without_session_data(self):
        response = self.client.get(reverse('user_oauth_pending'))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_oauth_pending_with_session_data(self):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'pending@example.com',
            'uid': 'pending-uid',
            'extra_data': {'email': 'pending@example.com'},
        }
        session.save()

        response = self.client.get(reverse('user_oauth_pending'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['provider'], 'feishu')
        self.assertEqual(response.data['email'], 'pending@example.com')

    def test_oauth_create_user_success(self):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'new@example.com',
            'uid': 'pending-uid',
            'extra_data': {'email': 'new@example.com'},
        }
        session.save()

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            User.objects.filter(username='oauth-user', email='new@example.com').exists()
        )
        self.assertTrue(
            UserSocialAuth.objects.filter(provider='feishu', uid='pending-uid').exists()
        )

    def test_oauth_create_user_rejects_reserved_username(self):
        self._set_pending_oauth()

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'drycc',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(username='drycc').exists())
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_oauth_create_user_rejects_malformed_email(self):
        self._set_pending_oauth(email='not-an-email')

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(username='oauth-user').exists())
        self.assertNotIn('_auth_user_id', self.client.session)

    @override_settings(AUTH_PASSWORD_VALIDATORS=[{
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 20},
    }])
    def test_oauth_create_user_enforces_configured_password_validators(self):
        self._set_pending_oauth()

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(username='oauth-user').exists())
        self.assertNotIn('_auth_user_id', self.client.session)

    @patch('api.views.api.UserSocialAuth.objects.create', side_effect=IntegrityError)
    def test_oauth_create_user_rolls_back_user_and_skips_login_on_identity_failure(
            self, _mock_create):
        self._set_pending_oauth()
        self.client.raise_request_exception = False

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertFalse(User.objects.filter(username='oauth-user').exists())
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_oauth_create_user_requires_pending(self):
        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_oauth_create_user_requires_username(self):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'new@example.com',
            'uid': 'pending-uid',
            'extra_data': {'email': 'new@example.com'},
        }
        session.save()

        response = self.client.post(reverse('user_oauth_create'), {
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_oauth_create_user_rejects_existing_email(self):
        User.objects.create_user(
            username='exists', email='new@example.com', password='password123'
        )
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'new@example.com',
            'uid': 'pending-uid',
            'extra_data': {'email': 'new@example.com'},
        }
        session.save()

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_oauth_create_user_rejects_existing_identity(self):
        existing_user = User.objects.create_user(
            username='exists', email='exists@example.com', password='password123'
        )
        UserSocialAuth.objects.create(
            user=existing_user,
            provider='feishu',
            uid='pending-uid',
            extra_data={'email': 'exists@example.com'}
        )
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'new@example.com',
            'uid': 'pending-uid',
            'extra_data': {'email': 'new@example.com'},
        }
        session.save()

        response = self.client.post(reverse('user_oauth_create'), {
            'username': 'oauth-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class TestUserMessageViews(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='message-user',
            email='message@example.com',
            password='testpass123'
        )
        self.other_user = User.objects.create_user(
            username='other-message-user',
            email='other-message@example.com',
            password='testpass123'
        )
        self.client.force_authenticate(user=self.user)
        self.message1 = Message.objects.create(
            user=self.user,
            category='system',
            title='System message',
            content='System content',
            severity='info'
        )
        self.message2 = Message.objects.create(
            user=self.user,
            category='security',
            title='Security message',
            content='Security content',
            severity='warning'
        )
        self.other_message = Message.objects.create(
            user=self.other_user,
            category='system',
            title='Other message',
            content='Other content',
            severity='info'
        )

    def test_list_messages(self):
        response = self.client.get(reverse('user_messages-list'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 2)
        self.assertIn('results', response.data)

    def test_filter_messages_by_category(self):
        response = self.client.get(reverse('user_messages-list'), {'category': 'security'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['category'], 'security')

    def test_list_messages_supports_limit_offset_pagination(self):
        response = self.client.get(reverse('user_messages-list'), {'limit': 1, 'offset': 0})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['results']), 1)
        self.assertEqual(response.data['count'], 2)

    def test_mark_all_messages_as_read(self):
        response = self.client.put(reverse('user_messages-mark-all-read'))

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Message.objects.filter(user=self.user, is_read=False).exists())

    def test_get_message_detail_marks_message_as_read(self):
        response = self.client.get(reverse('user_messages-detail', args=[self.message1.id]))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.message1.refresh_from_db()
        self.assertTrue(self.message1.is_read)

    def test_cannot_get_other_users_message(self):
        response = self.client.get(reverse('user_messages-detail', args=[self.other_message.id]))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_filter_messages_by_is_read_false(self):
        # message1 defaults to is_read=False; mark message2 as read
        self.message2.is_read = True
        self.message2.save()
        response = self.client.get(reverse('user_messages-list'), {'is_read': 'false'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.message1.id)
        self.assertFalse(response.data['results'][0]['is_read'])

    def test_filter_messages_by_is_read_true(self):
        # mark message1 as read while message2 remains unread
        self.message1.is_read = True
        self.message1.save()
        response = self.client.get(reverse('user_messages-list'), {'is_read': 'true'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.message1.id)
        self.assertTrue(response.data['results'][0]['is_read'])

    def test_filter_messages_by_category_and_is_read(self):
        # message1: category=system is_read=False；message2: category=security is_read=True
        self.message2.is_read = True
        self.message2.save()
        response = self.client.get(
            reverse('user_messages-list'),
            {'category': 'system', 'is_read': 'false'}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['category'], 'system')
        self.assertFalse(response.data['results'][0]['is_read'])

    def test_filter_messages_without_is_read_returns_all(self):
        # returns all messages when is_read is not provided
        self.message1.is_read = True
        self.message1.save()
        response = self.client.get(reverse('user_messages-list'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 2)

    def test_search_by_title(self):
        response = self.client.get(reverse('user_messages-list'), {'search': 'System'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.message1.id)

    def test_search_by_content(self):
        response = self.client.get(reverse('user_messages-list'), {'search': 'Security content'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.message2.id)

    def test_search_case_insensitive(self):
        response = self.client.get(reverse('user_messages-list'), {'search': 'SYSTEM MESSAGE'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.message1.id)

    def test_search_no_match_returns_empty(self):
        response = self.client.get(reverse('user_messages-list'), {'search': 'zzznomatch'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 0)

    def test_search_with_category_applies_and(self):
        # search matches title+content, but category filter should restrict results to system
        response = self.client.get(
            reverse('user_messages-list'),
            {'search': 'content', 'category': 'system'}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.message1.id)

    def test_search_empty_string_returns_all(self):
        response = self.client.get(reverse('user_messages-list'), {'search': ''})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 2)


class TestServiceMessageViews(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='service-message-user',
            email='service-message@example.com',
            password='testpass123',
        )
        self.application = Application.objects.create(
            name='service-message-test',
            client_type='confidential',
            client_id='service-message-client-id',
            client_secret='service-message-client-secret',
            authorization_grant_type='client-credentials',
            allowed_scopes='passport:message openid',
            user=self.user,
        )
        self.message_data = {
            'username': self.user.username,
            'category': 'alert',
            'title': 'Created from API',
            'content': 'API created content',
            'full_content': 'API created full content',
            'severity': 'warning',
            'is_read': False,
            'action_link': '/messages',
            'action_text': 'Open',
        }

    def _get_access_token(self, scope='passport:message'):
        response = self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'client_credentials',
                'client_id': self.application.client_id,
                'client_secret': 'service-message-client-secret',
                'scope': scope,
            }),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()['access_token']

    def _post_message(self, **credentials):
        return self.client.post(
            '/messages/', self.message_data, format='json', **credentials
        )

    def test_service_message_create_with_client_credentials_token(self):
        access_token = self._get_access_token()

        response = self._post_message(HTTP_AUTHORIZATION=f'Bearer {access_token}')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        message = Message.objects.get(title='Created from API')
        self.assertEqual(message.user, self.user)

    def test_service_message_create_rejects_wrong_scope(self):
        access_token = self._get_access_token(scope='openid')

        response = self._post_message(HTTP_AUTHORIZATION=f'Bearer {access_token}')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Message.objects.filter(title='Created from API').exists())

    def test_service_message_create_rejects_expired_token(self):
        access_token = self._get_access_token()
        token_checksum = hashlib.sha256(access_token.encode('utf-8')).hexdigest()
        AccessToken.objects.filter(token_checksum=token_checksum).update(
            expires=timezone.now() - timedelta(seconds=1)
        )

        response = self._post_message(HTTP_AUTHORIZATION=f'Bearer {access_token}')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Message.objects.filter(title='Created from API').exists())

    def test_service_message_create_rejects_session_credentials(self):
        self.client.force_login(user=self.user)

        response = self._post_message()

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Message.objects.filter(title='Created from API').exists())

    def test_service_message_create_rejects_session_authentication_with_bearer(self):
        access_token = self._get_access_token()
        self.client.force_login(user=self.user)

        response = self._post_message(HTTP_AUTHORIZATION=f'Bearer {access_token}')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Message.objects.filter(title='Created from API').exists())

    def test_service_message_list_returns_method_not_allowed(self):
        access_token = self._get_access_token()

        response = self.client.get(
            '/messages/', HTTP_AUTHORIZATION=f'Bearer {access_token}'
        )

        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_service_message_detail_route_is_absent(self):
        with self.assertRaises(NoReverseMatch):
            reverse('service_messages-detail', args=[1])


class TestUserMessagePreferenceView(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='preference-user',
            email='preference@example.com',
            password='testpass123'
        )
        self.client.force_authenticate(user=self.user)

    def test_get_creates_preference_if_missing(self):
        response = self.client.get(reverse('user_message_preferences'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(MessagePreference.objects.filter(user=self.user).exists())

    def test_put_updates_preference(self):
        response = self.client.put(reverse('user_message_preferences'), {
            'email_alerts': False,
            'notify_alert': False,
        })

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        preference = MessagePreference.objects.get(user=self.user)
        self.assertFalse(preference.email_alerts)
        self.assertFalse(preference.notify_alert)


class TestUserLoginIdentityLinking(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='login-user',
            email='login@example.com',
            password='password123'
        )

    def test_login_links_pending_identity(self):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'uid': 'uid-100',
            'extra_data': {'email': 'login@example.com'},
        }
        session.save()

        response = self.client.post(reverse('user_login') + '?identity_linking=1', {
            'username': 'login-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, 302)
        self.assertIn('status=linked', response.url)
        self.assertTrue(UserSocialAuth.objects.filter(
            user=self.user, provider='feishu', uid='uid-100'
        ).exists())

    def test_login_identity_linking_conflict_redirects(self):
        other_user = User.objects.create_user(
            username='other-login-user',
            email='other-login@example.com',
            password='password123'
        )
        UserSocialAuth.objects.create(
            user=other_user,
            provider='feishu',
            uid='uid-100',
            extra_data={'email': 'other-login@example.com'}
        )
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'uid': 'uid-100',
            'extra_data': {'email': 'login@example.com'},
        }
        session.save()

        response = self.client.post(reverse('user_login') + '?identity_linking=1', {
            'username': 'login-user',
            'password': 'password123',
        })

        self.assertEqual(response.status_code, 302)
        self.assertIn('status=conflict', response.url)

    @patch('api.views.web.settings.EMAIL_HOST', 'smtp.example.com')
    @patch('api.views.web.settings.REGISTRATION_ENABLED', True)
    def test_login_page_context_shows_identity_linking_error(self):
        response = self.client.post(reverse('user_login') + '?identity_linking=1', {
            'username': 'login-user',
            'password': 'wrong-password',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Identity linking login failed. Please try again.')

    @patch('api.views.web.settings.EMAIL_HOST', '')
    @patch('api.views.web.settings.REGISTRATION_ENABLED', False)
    def test_login_page_context_flags_follow_settings(self):
        response = self.client.get(reverse('user_login') + '?identity_linking=1')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Identity Linking')


class TestOAuthCallbackTemplateView(TestCase):

    def test_get_without_pending_renders_error_state(self):
        response = self.client.get(reverse('oauth_callback') + '?status=pending')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'OAuth flow error. Please try again.')

    @patch('api.views.api.OAuthCreateUserView._create_oauth_user')
    def test_post_password_mismatch_renders_error(self, _mock_create):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'pending@example.com',
        }
        session.save()

        response = self.client.post(reverse('oauth_callback'), {
            'username': 'oauth-user',
            'password': 'password123',
            'confirm_password': 'different123',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Password confirmation does not match')

    @patch('api.views.api.OAuthCreateUserView._create_oauth_user')
    def test_post_success_redirects_account_setting(self, mock_create):
        session = self.client.session
        session['oauth_pending'] = {
            'provider': 'feishu',
            'email': 'pending@example.com',
        }
        session.save()

        response = self.client.post(reverse('oauth_callback'), {
            'username': 'oauth-user',
            'password': 'password123',
            'confirm_password': 'password123',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/account-setting')
        mock_create.assert_called_once()


class TestUpdateAccountView(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='update-user',
            email='update@example.com',
            password='password123'
        )

    def test_activation_and_update_tokens_are_not_interchangeable(self):
        from api.utils import activation_token_generator, account_update_token_generator

        activation_token = activation_token_generator.make_token(self.user)
        update_token = account_update_token_generator.make_token(self.user)

        self.assertFalse(activation_token_generator.check_token(self.user, update_token))
        self.assertFalse(account_update_token_generator.check_token(self.user, activation_token))

    def test_update_account_applies_cached_serializer_data(self):
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        from api.utils import account_update_token_generator

        cache.set(f'user:serializer:{self.user.pk}', {'first_name': 'Cached'}, 1800)
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = account_update_token_generator.make_token(self.user)

        response = self.client.get(reverse('user_update_account', args=[uid, token]))

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Cached')
        self.assertIsNone(cache.get(f'user:serializer:{self.user.pk}'))

    def test_update_account_invalid_token_renders_fail(self):
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes

        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        response = self.client.get(reverse('user_update_account', args=[uid, 'invalid-token']))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'update fail', status_code=200)

    def test_update_account_without_cached_data_renders_fail(self):
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        from api.utils import account_update_token_generator

        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = account_update_token_generator.make_token(self.user)
        response = self.client.get(reverse('user_update_account', args=[uid, token]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'update fail', status_code=200)


class TestPasswordResetViews(TestCase):

    def test_password_reset_form_page_loads(self):
        response = self.client.get(reverse('user_password_reset'))
        self.assertEqual(response.status_code, 200)

    def test_password_reset_done_page_loads(self):
        response = self.client.get(reverse('user_password_reset_done'))
        self.assertEqual(response.status_code, 200)

    def test_password_reset_complete_page_loads(self):
        response = self.client.get(reverse('user_password_reset_complete'))
        self.assertEqual(response.status_code, 200)

    def test_password_reset_confirm_invalid_token_page_loads(self):
        response = self.client.get(
            reverse('user_password_reset_confirm', args=['invalid', 'invalid-token'])
        )
        self.assertEqual(response.status_code, 200)
