# send_email() retries once after a momentary SMTP failure and logs the error itself.
# Real case (12/15 KEL, about 0.2% of sends since October): "The SMTP server connection failed (details in log)",
# with no retry and no detail anywhere in the log

import smtplib

import pytest

import spotify_monitor as monitor


class FakeSMTP:
    # Each connection takes the next scripted outcome: None sends, an exception raised at its stage fails
    script = []
    connections = 0
    sent = 0

    def __init__(self, *args, **kwargs):
        FakeSMTP.connections += 1
        self.outcome = FakeSMTP.script.pop(0) if FakeSMTP.script else None
        if isinstance(self.outcome, tuple) and self.outcome[0] == "connect":
            raise self.outcome[1]

    def starttls(self, **kwargs):
        pass

    def login(self, username, password):
        if isinstance(self.outcome, tuple) and self.outcome[0] == "login":
            raise self.outcome[1]

    def sendmail(self, sender, receiver, message):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        FakeSMTP.sent += 1

    def quit(self):
        pass


@pytest.fixture
def smtp(monkeypatch):
    settings = dict(SMTP_HOST="smtp.example.test", SMTP_PORT=587, SMTP_USER="sender@example.test", SMTP_PASSWORD="secret-pass-value",
                    SENDER_EMAIL="sender@example.test", RECEIVER_EMAIL="owner@example.test", SMTP_SSL=True)
    for key, value in settings.items():
        monkeypatch.setattr(monitor, key, value)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    sleeps = []
    monkeypatch.setattr(monitor.time, "sleep", sleeps.append)
    FakeSMTP.script, FakeSMTP.connections, FakeSMTP.sent = [], 0, 0
    return sleeps


def send():
    return monitor.send_email("Subject", "Body", "<b>Body</b>", True)


# A momentary failure at any stage is retried once, on a new connection, after SMTP_RETRY_DELAY
@pytest.mark.parametrize("first", [
    smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
    smtplib.SMTPDataError(451, b"4.3.0 Mail server temporarily rejected message"),
    ("connect", TimeoutError("timed out")),
    ("connect", ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")),
    ("login", smtplib.SMTPServerDisconnected("Connection unexpectedly closed")),
])
def test_a_momentary_failure_is_retried_once(smtp, capsys, first):
    FakeSMTP.script = [first, None]
    assert send() == 0
    assert (FakeSMTP.connections, FakeSMTP.sent, smtp) == (2, 1, [monitor.SMTP_RETRY_DELAY])
    out = capsys.readouterr().out
    assert "retrying in 5 seconds" in out and "Email sent on the second try" in out
    assert "* Error:" not in out


# A second failure is reported, now with the error itself (it used to need --debug)
def test_two_failures_report_the_error_itself(smtp, capsys):
    FakeSMTP.script = [smtplib.SMTPServerDisconnected("Connection unexpectedly closed")] * 2
    assert send() == 1
    assert (FakeSMTP.connections, FakeSMTP.sent, len(smtp)) == (2, 0, 1)
    out = capsys.readouterr().out
    assert "* Error: The SMTP server connection failed" in out
    assert "Technical detail: SMTPServerDisconnected: Connection unexpectedly closed" in out


# Failures another try can't fix are reported at once, with no wait
@pytest.mark.parametrize("failure", [
    ("login", smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")),
    smtplib.SMTPDataError(550, b"5.7.1 Message rejected"),
    smtplib.SMTPRecipientsRefused({"owner@example.test": (550, b"5.1.1 No such user")}),
])
def test_a_permanent_failure_is_not_retried(smtp, capsys, failure):
    FakeSMTP.script = [failure, None]
    assert send() == 1
    assert (FakeSMTP.connections, FakeSMTP.sent, smtp) == (1, 0, [])
    assert "Technical detail:" in capsys.readouterr().out


# The logged detail never shows the password, even when the server echoes it
def test_the_logged_detail_redacts_the_password(smtp, capsys):
    FakeSMTP.script = [("login", smtplib.SMTPAuthenticationError(535, b"rejected secret-pass-value"))]
    assert send() == 1
    out = capsys.readouterr().out
    assert "secret-pass-value" not in out and "Technical detail:" in out


# A connection the caller opened and shares can't be reopened here, so it gets one try
def test_a_callers_connection_is_not_retried(smtp):
    connection = FakeSMTP()
    connection.outcome = smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
    assert monitor.send_email("Subject", "Body", "", True, smtp_object=connection) == 1
    assert smtp == []
