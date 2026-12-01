"""Small WSGI website with a protected contact form."""

import html
import json
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, urlopen

with open("/opt/personal-website/config.json", encoding="utf-8") as config_file:
    CONFIG = json.load(config_file)

LOG = logging.getLogger("personal_website")
MAX_BODY = 16384


def page(title, content):
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)}</title></head><body>"
        f"<main>{content}</main></body></html>"
    ).encode("utf-8")


def response(start_response, status, content):
    start_response(status, [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(content))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "no-referrer"),
    ])
    return [content]


def verify_turnstile(token):
    data = urlencode({"secret": CONFIG["turnstile_secret"], "response": token}).encode()
    request = Request(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
        data=data,
        method="POST",
    )
    with urlopen(request, timeout=10) as result:
        verification = json.load(result)
    if not isinstance(verification, dict):
        raise ValueError("Invalid Turnstile response")
    return verification.get("success") is True and verification.get("hostname") == CONFIG["hostname"]


def send_message(name, email, message):
    mail = EmailMessage()
    mail["Subject"] = "Website contact form"
    mail["From"] = CONFIG["sender"]
    mail["To"] = CONFIG["recipient"]
    mail["Reply-To"] = email
    mail.set_content(f"Name: {name}\nEmail: {email}\n\n{message}")
    with smtplib.SMTP(CONFIG["smtp_host"], CONFIG["smtp_port"], timeout=15) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        smtp.login(CONFIG["smtp_username"], CONFIG["smtp_password"])
        smtp.send_message(mail)


def application(environ, start_response):
    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "")
    if path == "/" and method == "GET":
        return response(start_response, "200 OK", page(
            "Welcome", "<h1>Welcome</h1><p>Welcome to our website.</p>"
            '<p><a href="/contact">Contact us</a></p>'
        ))
    if path == "/contact" and method == "GET":
        key = html.escape(CONFIG["turnstile_site_key"], quote=True)
        return response(start_response, "200 OK", page(
            "Contact", '<h1>Contact us</h1><form action="/contact" method="post">'
            '<p><label>Name <input name="name" maxlength="100" required></label></p>'
            '<p><label>Email <input type="email" name="email" maxlength="254" required></label></p>'
            '<p><label>Message <textarea name="message" maxlength="5000" required></textarea></label></p>'
            f'<div class="cf-turnstile" data-sitekey="{key}"></div>'
            '<p><button type="submit">Send message</button></p></form>'
            '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>'
        ))
    if path != "/contact":
        return response(start_response, "404 Not Found", page("Not found", "<h1>Not found</h1>"))
    if method != "POST":
        return response(start_response, "405 Method Not Allowed", page("Not allowed", "<h1>Not allowed</h1>"))

    try:
        length = int(environ.get("CONTENT_LENGTH", ""))
    except ValueError:
        length = -1
    if length < 0 or length > MAX_BODY:
        return response(start_response, "413 Payload Too Large", page("Invalid request", "<h1>Invalid request</h1>"))
    if environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
        return response(start_response, "415 Unsupported Media Type", page("Invalid request", "<h1>Invalid request</h1>"))
    try:
        fields = parse_qs(environ["wsgi.input"].read(length).decode("utf-8"), max_num_fields=10)
        name, email, message, token = (
            fields.get(field, [""])[0].strip()
            for field in ("name", "email", "message", "cf-turnstile-response")
        )
    except (UnicodeDecodeError, ValueError):
        return response(start_response, "400 Bad Request", page("Invalid request", "<h1>Invalid request</h1>"))
    if (not name or len(name) > 100 or not email or len(email) > 254
            or "\n" in email or "\r" in email or "@" not in email
            or not message or len(message) > 5000 or not token or len(token) > 2048):
        return response(start_response, "400 Bad Request", page("Invalid request", "<h1>Please check the form and try again.</h1>"))

    try:
        if not verify_turnstile(token):
            return response(start_response, "400 Bad Request", page("Verification failed", "<h1>Verification failed. Please try again.</h1>"))
        send_message(name, email, message)
    except (OSError, URLError, ValueError, smtplib.SMTPException) as error:
        LOG.error("Contact form delivery or verification failed: %s", type(error).__name__)
        return response(start_response, "503 Service Unavailable", page("Unavailable", "<h1>Unable to send your message. Please try again later.</h1>"))
    return response(start_response, "200 OK", page("Message sent", "<h1>Your message was sent.</h1>"))
