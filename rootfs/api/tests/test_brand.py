"""Brand template and asset integration tests."""
from pathlib import Path
from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from django.urls import reverse


class TestBrandTemplates(TestCase):
    def test_login_layout_uses_brand_assets(self):
        response = self.client.get(reverse('user_login'))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('name="theme-color" content="#171717"', content)
        self.assertIn('icons/favicon.svg', content)
        self.assertIn('site-brand', content)
        self.assertIn('icons/logo.svg', content)

    def test_authorize_layout_uses_brand_assets(self):
        class EmptyForm:
            errors = ''
            non_field_errors = ''

            def __iter__(self):
                return iter(())

        request = RequestFactory().get('/oauth/authorize/')
        request.user = SimpleNamespace(username='tester', is_authenticated=True)
        content = render_to_string(
            'oauth2_provider/authorize.html',
            {'application': {'name': 'Test App'}, 'form': EmptyForm()},
            request=request,
        )
        self.assertIn('name="theme-color" content="#171717"', content)
        self.assertIn('icons/favicon.svg', content)
        self.assertIn('site-brand', content)
        self.assertIn('icons/logo.svg', content)

    def test_dark_stylesheet_contains_brand_tokens_and_motion_safeguards(self):
        css = (Path(__file__).resolve().parents[1] / 'static/css/main.css').read_text()
        self.assertIn('#171717', css)
        self.assertIn('#2563eb', css)
        self.assertIn('#60a5fa', css)
        self.assertIn('prefers-reduced-motion', css)
        self.assertNotIn('#409eff', css)
