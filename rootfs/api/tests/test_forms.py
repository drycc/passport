from unittest.mock import patch

import requests
from django.test import TestCase, override_settings

from api.forms import RegistrationForm


@override_settings(H_CAPTCHA_KEY='test-key', H_CAPTCHA_SECRET='test-secret')
class RegistrationFormCaptchaTests(TestCase):

    def setUp(self):
        self.form_data = {
            'username': 'captcha-user',
            'email': 'captcha@example.com',
            'password1': 'testpassword123',
            'password2': 'testpassword123',
            'h-captcha-response': 'test-token',
        }

    def assert_captcha_request(self, mock_post):
        mock_post.assert_called_once_with(
            'https://hcaptcha.com/siteverify',
            data={
                'secret': 'test-secret',
                'response': 'test-token',
            },
            timeout=(3, 5),
        )

    def assert_captcha_invalid(self, form):
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors.as_data()['h_captcha_token'][0].code,
            'captcha_invalid',
        )

    @patch('api.forms.requests.post')
    def test_captcha_success(self, mock_post):
        mock_post.return_value.json.return_value = {'success': True}
        form = RegistrationForm(data=self.form_data)

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['h_captcha_token'], 'test-token')
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_rejected_captcha_token(self, mock_post):
        mock_post.return_value.json.return_value = {'success': False}
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_timeout_is_controlled_validation_error(self, mock_post):
        mock_post.side_effect = requests.Timeout('request timed out')
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_connection_error_is_controlled_validation_error(self, mock_post):
        mock_post.side_effect = requests.ConnectionError('connection failed')
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_non_json_response_is_controlled_validation_error(self, mock_post):
        mock_post.return_value.json.side_effect = ValueError('response is not JSON')
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_missing_success_key_is_controlled_validation_error(self, mock_post):
        mock_post.return_value.json.return_value = {}
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_json_list_is_controlled_validation_error(self, mock_post):
        mock_post.return_value.json.return_value = []
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_json_null_is_controlled_validation_error(self, mock_post):
        mock_post.return_value.json.return_value = None
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)

    @patch('api.forms.requests.post')
    def test_captcha_non_boolean_success_values_are_rejected(self, mock_post):
        for success in ('true', 1):
            with self.subTest(success=success):
                mock_post.return_value.json.return_value = {'success': success}
                form = RegistrationForm(data=self.form_data)

                self.assert_captcha_invalid(form)

    @patch('api.forms.requests.post')
    def test_captcha_http_error_is_controlled_validation_error(self, mock_post):
        mock_post.return_value.json.return_value = {'success': True}
        mock_post.return_value.raise_for_status.side_effect = requests.HTTPError(
            'service unavailable',
        )
        form = RegistrationForm(data=self.form_data)

        self.assert_captcha_invalid(form)
        self.assert_captcha_request(mock_post)
