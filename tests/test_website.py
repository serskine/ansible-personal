import importlib.util
import io
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, mock_open, patch
from urllib.parse import urlencode

CONFIG = {
    "hostname": "www.mepcoinvestments.ca",
    "recipient": "private@example.test",
    "sender": "sender@example.test",
    "smtp_host": "smtp.example.test",
    "smtp_port": 587,
    "smtp_username": "username",
    "smtp_password": "secret",
    "turnstile_site_key": "site-key",
    "turnstile_secret": "secret-key",
}
APP_PATH = Path(__file__).resolve().parents[1] / "roles" / "website" / "files" / "app.py"
spec = importlib.util.spec_from_file_location("website_app", APP_PATH)
app = importlib.util.module_from_spec(spec)
with patch("builtins.open", mock_open(read_data=json.dumps(CONFIG))):
    spec.loader.exec_module(app)


def request(path="/", method="GET", fields=None, body=None, content_type="application/x-www-form-urlencoded"):
    if body is None:
        body = urlencode(fields or {}).encode()
    environ = {
        "PATH_INFO": path,
        "REQUEST_METHOD": method,
        "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": content_type,
        "wsgi.input": io.BytesIO(body),
    }
    status = []
    result = b"".join(app.application(environ, lambda value, headers: status.append(value)))
    return status[0], result.decode()


class WebsiteTests(unittest.TestCase):
    def setUp(self):
        self.form = {
            "name": "Visitor",
            "email": "visitor@example.test",
            "message": "Hello",
            "cf-turnstile-response": "token",
        }

    def test_welcome_and_contact_do_not_expose_recipient(self):
        for path in ("/", "/contact"):
            status, body = request(path)
            self.assertEqual(status, "200 OK")
            self.assertNotIn(CONFIG["recipient"], body)
        self.assertIn('data-sitekey="site-key"', request("/contact")[1])

    @patch.object(app, "send_message")
    @patch.object(app, "verify_turnstile", return_value=True)
    def test_valid_contact(self, verify, send):
        status, body = request("/contact", "POST", self.form)
        self.assertEqual(status, "200 OK")
        self.assertIn("Your message was sent", body)
        verify.assert_called_once_with("token")
        send.assert_called_once_with("Visitor", "visitor@example.test", "Hello")
        self.assertNotIn(CONFIG["recipient"], body)

    @patch.object(app, "send_message")
    @patch.object(app, "verify_turnstile", return_value=False)
    def test_failed_verification_never_sends(self, verify, send):
        self.assertEqual(request("/contact", "POST", self.form)[0], "400 Bad Request")
        send.assert_not_called()

    @patch.object(app, "send_message", side_effect=OSError("relay unavailable"))
    @patch.object(app, "verify_turnstile", return_value=True)
    def test_delivery_failure_is_not_reported_as_success(self, verify, send):
        with self.assertLogs("personal_website", level="ERROR"):
            status, body = request("/contact", "POST", self.form)
        self.assertEqual(status, "503 Service Unavailable")
        self.assertNotIn("Your message was sent", body)

    @patch.object(app, "send_message")
    @patch.object(app, "verify_turnstile")
    def test_invalid_inputs_are_rejected_before_verification(self, verify, send):
        for fields in (
            {**self.form, "email": "bad\r\nBcc: other@example.test"},
            {**self.form, "message": "x" * 5001},
            {**self.form, "cf-turnstile-response": ""},
        ):
            self.assertEqual(request("/contact", "POST", fields)[0], "400 Bad Request")
        self.assertEqual(request("/contact", "POST", body=b"x" * (app.MAX_BODY + 1))[0], "413 Payload Too Large")
        self.assertEqual(request("/contact", "POST", content_type="application/json")[0], "415 Unsupported Media Type")
        verify.assert_not_called()
        send.assert_not_called()

    @patch.object(app, "urlopen")
    def test_turnstile_requires_success_and_expected_hostname(self, urlopen):
        for result, expected in (
            ({"success": True, "hostname": CONFIG["hostname"]}, True),
            ({"success": True, "hostname": "other.example"}, False),
            ({"success": False, "hostname": CONFIG["hostname"]}, False),
        ):
            urlopen.return_value.__enter__.return_value = io.BytesIO(json.dumps(result).encode())
            self.assertEqual(app.verify_turnstile("token"), expected)

    @patch.object(app.smtplib, "SMTP")
    def test_mail_uses_starttls_and_fixed_recipient(self, smtp_class):
        smtp = MagicMock()
        smtp_class.return_value.__enter__.return_value = smtp
        app.send_message("Visitor", "visitor@example.test", "Hello")
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("username", "secret")
        mail = smtp.send_message.call_args.args[0]
        self.assertEqual(str(mail["To"]), CONFIG["recipient"])
        self.assertEqual(str(mail["Reply-To"]), "visitor@example.test")


if __name__ == "__main__":
    unittest.main()
