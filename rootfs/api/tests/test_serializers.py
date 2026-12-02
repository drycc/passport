import socket
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from oauth2_provider.models import AccessToken

from api.models import Message, MessagePreference
from api.serializers import (
    ListSerializer, MessagePreferenceSerializer, MessageSerializer, UserTokensSerializer,
)

User = get_user_model()


class SerializerTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='serializer-user',
            email='serializer@example.com',
            password='password123',
        )
        self.message = Message.objects.create(
            user=self.user,
            category='system',
            title='Serializer message',
            content='Serializer content',
            full_content='Serializer full content',
            severity='info',
        )
        self.preference = MessagePreference.objects.create(
            user=self.user,
            email_alerts=True,
            push_alerts=False,
            webhook_url='',
            notify_security=True,
            notify_system=True,
            notify_product=True,
            notify_alert=True,
            notify_service=True,
        )

    def test_list_serializer_validate_section(self):
        result = ListSerializer.validate_section('1,2')
        self.assertEqual(len(result), 2)

    def test_message_serializer_contains_expected_fields(self):
        data = MessageSerializer(self.message).data
        self.assertEqual(data['category'], 'system')
        self.assertEqual(data['title'], 'Serializer message')
        self.assertIn('date', data)

    def test_message_preference_serializer_contains_singular_alert_field(self):
        data = MessagePreferenceSerializer(self.preference).data
        self.assertIn('notify_alert', data)
        self.assertTrue(data['notify_alert'])

    def test_message_preference_serializer_accepts_blank_webhook_with_notification_flags(self):
        data = {
            'email_alerts': False,
            'push_alerts': True,
            'webhook_url': '',
            'notify_security': False,
            'notify_system': False,
            'notify_product': False,
            'notify_alert': False,
            'notify_service': False,
        }
        serializer = MessagePreferenceSerializer(self.preference, data=data)

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data, data)

    @patch('socket.getaddrinfo')
    def test_message_preference_serializer_rejects_mixed_public_and_private_dns(
        self, mock_getaddrinfo
    ):
        mock_getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('10.0.0.1', 443)),
        ]
        serializer = MessagePreferenceSerializer(data={
            'webhook_url': 'https://public.example.com/webhook',
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn('webhook_url', serializer.errors)

    @patch('socket.getaddrinfo')
    def test_message_preference_serializer_rejects_webhook_userinfo(self, mock_getaddrinfo):
        serializer = MessagePreferenceSerializer(data={
            'webhook_url': 'https://user:secret@public.example.com/webhook',
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn('webhook_url', serializer.errors)
        mock_getaddrinfo.assert_not_called()

    @patch('socket.getaddrinfo')
    def test_message_preference_serializer_accepts_public_webhook(self, mock_getaddrinfo):
        mock_getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443)),
        ]
        url = 'https://public.example.com/webhook'
        serializer = MessagePreferenceSerializer(data={'webhook_url': url})

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data['webhook_url'], url)


class TestUserTokensSerializer(TestCase):
    def test_exposes_only_token_metadata(self):
        user = User.objects.create_user(
            username='token-serializer-user',
            email='token-serializer@example.com',
            password='password123',
        )
        token = AccessToken.objects.create(
            user=user,
            token='serializer-raw-token-secret',
            expires=timezone.now() + timedelta(hours=1),
            scope='openid',
        )

        data = UserTokensSerializer(token).data

        self.assertEqual(
            set(data),
            {'id', 'application', 'expires', 'scope', 'created', 'updated'},
        )
        self.assertNotIn(token.token, str(data))
