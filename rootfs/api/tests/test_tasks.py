from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from api.models import Message, MessagePreference
from api.settings.celery import app as celery_app
from api.tasks import send_notification

User = get_user_model()


@override_settings(EMAIL_HOST='smtp.example.com')
class NotificationTaskTestCase(TestCase):
    def setUp(self):
        delay_patcher = patch('api.tasks.send_notification.delay')
        self.addCleanup(delay_patcher.stop)
        self.mock_delay = delay_patcher.start()

        self.user = User.objects.create_user(
            username='task-user',
            email='task@example.com',
            password='password123',
        )
        self.preference = MessagePreference.objects.create(
            user=self.user,
            email_alerts=True,
            push_alerts=True,
            webhook_url='https://example.com/webhook',
            notify_security=True,
            notify_system=True,
            notify_product=True,
            notify_alert=True,
            notify_service=True,
        )
        self.message = Message.objects.create(
            user=self.user,
            category='security',
            title='Security event',
            content='A security event occurred',
            full_content='A security event occurred in detail',
            severity='warning',
        )

    def test_message_creation_does_not_dispatch_before_commit(self):
        self.mock_delay.reset_mock()

        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            Message.objects.create(
                user=self.user,
                category='system',
                title='Pending event',
                content='A pending event occurred',
            )

            self.mock_delay.assert_not_called()

        self.assertEqual(len(callbacks), 1)

    def test_message_creation_dispatches_message_id_after_commit(self):
        self.mock_delay.reset_mock()

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            message = Message.objects.create(
                user=self.user,
                category='system',
                title='Committed event',
                content='A committed event occurred',
            )

            self.mock_delay.assert_not_called()

        self.assertEqual(len(callbacks), 1)
        self.mock_delay.assert_called_once_with(message.id)
        queued_message_id = self.mock_delay.call_args.args[0]
        self.assertIsInstance(queued_message_id, int)
        self.assertNotIsInstance(queued_message_id, Message)

    @patch('api.tasks.send_email_notification')
    @patch('api.tasks.send_webhook_notification')
    def test_send_notification_uses_enabled_channels(self, mock_webhook, mock_email):
        with self.assertNumQueries(2):
            send_notification.run(self.message.id)

        mock_email.assert_called_once()
        mock_webhook.assert_called_once_with(
            mock_email.call_args[0][0], 'https://example.com/webhook'
        )

    @patch('api.tasks.send_email_notification')
    @patch('api.tasks.send_webhook_notification')
    def test_send_notification_respects_category_preference(self, mock_webhook, mock_email):
        self.preference.notify_security = False
        self.preference.save(update_fields=['notify_security'])

        send_notification.run(self.message.id)

        mock_email.assert_not_called()
        mock_webhook.assert_not_called()

    @patch('api.tasks.send_email_notification')
    @patch('api.tasks.send_webhook_notification')
    def test_send_notification_uses_default_true_for_unknown_category(
        self, mock_webhook, mock_email
    ):
        self.message.category = 'unknown'
        self.message.save(update_fields=['category'])

        send_notification.run(self.message.id)

        mock_email.assert_called_once()
        mock_webhook.assert_called_once_with(
            mock_email.call_args[0][0], 'https://example.com/webhook'
        )

    @patch('api.tasks.send_email_notification')
    @patch('api.tasks.send_webhook_notification')
    @patch('api.tasks.logger')
    def test_send_notification_without_preference_sends_email_only(
        self, mock_logger, mock_webhook, mock_email
    ):
        self.preference.delete()

        send_notification.run(self.message.id)

        mock_email.assert_called_once()
        mock_webhook.assert_not_called()
        mock_logger.info.assert_called_once_with(
            'Send email notification for message %s without user preference',
            self.message.id,
        )

    @patch('api.tasks.send_email_notification')
    @patch('api.tasks.send_webhook_notification')
    @patch('api.tasks.logger')
    def test_send_notification_missing_message_logs_and_returns(
        self, mock_logger, mock_webhook, mock_email
    ):
        message_id = self.message.id
        self.message.delete()

        result = send_notification.run(message_id)

        self.assertIsNone(result)
        mock_email.assert_not_called()
        mock_webhook.assert_not_called()
        mock_logger.info.assert_called_once()
        self.assertEqual(mock_logger.info.call_args.args[1], message_id)

    @patch('api.tasks.send_webhook_notification', side_effect=RuntimeError('boom'))
    def test_send_notification_propagates_dispatch_error(self, _mock_webhook):
        with self.assertRaises(RuntimeError):
            send_notification.run(self.message.id)

    @patch('api.tasks.send_email_notification')
    @patch('api.tasks.send_webhook_notification')
    def test_send_notification_supports_alert_category_with_singular_field(
        self, mock_webhook, mock_email
    ):
        self.message.category = 'alert'
        self.message.save(update_fields=['category'])
        self.preference.notify_alert = False
        self.preference.save(update_fields=['notify_alert'])

        send_notification.run(self.message.id)

        mock_email.assert_not_called()
        mock_webhook.assert_not_called()


class CeleryConfigurationTestCase(SimpleTestCase):
    def test_celery_serializes_and_accepts_json_only(self):
        self.assertEqual(celery_app.conf.task_serializer, 'json')
        self.assertEqual(celery_app.conf.result_serializer, 'json')
        self.assertEqual(celery_app.conf.accept_content, frozenset(['application/json']))
        self.assertNotIn('application/x-python-serialize', celery_app.conf.accept_content)
