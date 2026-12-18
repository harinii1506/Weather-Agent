from __future__ import annotations

import smtplib
import subprocess
import sys
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

from weather_email_agent.src.database.db_manager import Database
from weather_email_agent.src.scheduler.job_manager import JobManager
from weather_email_agent.src.services.agent_service import WeatherAgent
from weather_email_agent.src.services.ai_service import GroqAnalysisError
from weather_email_agent.src.services.email_service import EmailService
from weather_email_agent.src.cli import WeatherCLI
from weather_email_agent.src.services.report_service import ReportService
from weather_email_agent.src.utils.validators import localize_wall_time, validate_email


class FakeSMTP:
    def __init__(self, *args, **kwargs): self.sent = []
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def ehlo(self): pass
    def starttls(self): pass
    def login(self, sender, password): self.auth = (sender, password)
    def send_message(self, message): self.sent.append(message)


def test_email_multipart_and_smtp_accepted():
    factory = Mock(side_effect=FakeSMTP)
    service = EmailService(smtp_factory=factory)
    message = service.build_message("sender@example.com", "receiver@example.com", "Briefing", "Plain", "<b>HTML</b>")
    assert message.get_content_type() == "multipart/alternative"
    assert "HTML" in message.get_payload()[1].get_content()
    service.send("sender@example.com", "receiver@example.com", "not-a-real-secret", "Briefing", "Plain", "<p>HTML</p>")
    assert factory.called


def test_email_validation_and_smtp_error():
    with pytest.raises(ValueError): validate_email("invalid")
    broken = MagicMock()
    broken.return_value.__enter__.side_effect = smtplib.SMTPAuthenticationError(535, b"Denied")
    with pytest.raises(RuntimeError, match="SMTP did not accept"):
        EmailService(smtp_factory=broken).send("sender@example.com", "receiver@example.com", "secret", "x", "x", "x")


def test_database_records_delivery_and_never_has_password_column(tmp_path):
    database = Database(tmp_path / "agent.sqlite3")
    loc_id = database.save_location({"name": "Town", "latitude": 1.0, "longitude": 2.0, "timezone": "UTC"})
    assert database.get_location(loc_id)["name"] == "Town"
    database.save_email_config("a@example.com", "b@example.com")
    database.record_delivery("b@example.com", "Town", "accepted", "SMTP accepted")
    assert database.deliveries()[0]["status"] == "accepted"
    with database.connect() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(email_config)")}
    assert "password" not in columns and "app_password" not in columns


def test_timezone_wall_time_validation():
    localized = localize_wall_time(datetime(2027, 1, 2, 8, 30), "Asia/Kolkata")
    assert localized.utcoffset().total_seconds() == 19800
    with pytest.raises(ValueError): localize_wall_time(datetime(2027, 3, 14, 2, 30), "America/New_York")


def test_scheduler_one_time_daily_cancel_and_restart(tmp_path):
    database = Database(tmp_path / "scheduler.sqlite3")
    location_id = database.save_location({"name": "Town", "latitude": 1.0, "longitude": 2.0, "timezone": "UTC"})
    first = JobManager(database)
    first.start()
    due = datetime.now().replace(microsecond=0) + timedelta(days=2)
    one_time = first.schedule_once(location_id, "sender@example.com", "receiver@example.com", due, "UTC")
    daily = first.schedule_daily(location_id, "sender@example.com", "receiver@example.com", "08:30", "Asia/Kolkata")
    assert len(first.list_jobs()) == 2
    assert first.scheduler.get_job(one_time).trigger.__class__.__name__ == "DateTrigger"
    assert first.scheduler.get_job(daily).trigger.timezone.key == "Asia/Kolkata"
    first.shutdown()

    recovered = JobManager(database)
    recovered.start()
    assert {job.id for job in recovered.scheduler.get_jobs()} >= {one_time, daily}
    assert recovered.cancel(one_time)
    assert not recovered.cancel(one_time)
    assert all(item["job_id"] != one_time for item in recovered.list_jobs())
    recovered.shutdown()


def test_schedule_rejects_past_and_invalid_daily(tmp_path):
    database = Database(tmp_path / "scheduler.sqlite3")
    location_id = database.save_location({"name": "Town", "latitude": 1, "longitude": 2, "timezone": "UTC"})
    manager = JobManager(database)
    manager.start()
    with pytest.raises(ValueError): manager.schedule_once(location_id, "a@b.com", "c@d.com", datetime.now() - timedelta(days=1), "UTC")
    with pytest.raises(ValueError): manager.schedule_daily(location_id, "a@b.com", "c@d.com", "25:90", "UTC")
    manager.shutdown()


def test_cli_startup_check():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "run.py", "--check"], cwd=root, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "SQLite storage is ready" in result.stdout


def test_menu_dispatches_each_operation_and_returns_to_menu(monkeypatch):
    import weather_email_agent.src.cli as cli_module

    app = WeatherCLI(database=Mock(), jobs=Mock())
    handlers = [Mock() for _ in range(12)]
    names = ["configure", "send_now", "schedule_once", "schedule_daily", "view_jobs", "cancel_job", "history", "test_open_meteo", "test_groq", "test_gmail", "preview", "settings_menu"]
    for name, handler in zip(names, handlers):
        setattr(app, name, handler)
    choices = iter([str(i) for i in range(1, 13)] + ["13"])
    monkeypatch.setattr(cli_module.console, "input", lambda _prompt: next(choices))

    app.run()

    for handler in handlers:
        handler.assert_called_once_with()


def test_menu_retries_empty_and_invalid_input(monkeypatch, capsys):
    import weather_email_agent.src.cli as cli_module

    app = WeatherCLI(database=Mock(), jobs=Mock())
    choices = iter(["", "not-a-choice", "13"])
    monkeypatch.setattr(cli_module.console, "input", lambda _prompt: next(choices))
    app.run()
    output = capsys.readouterr().out
    assert "Enter an option from 1 to 13" in output
    assert "Choose an option from 1 to 13" in output


def test_menu_eof_exits_once_and_unavailable_stdin_does_not_loop(monkeypatch, capsys):
    import weather_email_agent.src.cli as cli_module

    app = WeatherCLI(database=Mock(), jobs=Mock())
    read = Mock(side_effect=EOFError)
    monkeypatch.setattr(cli_module.console, "input", read)
    app.run()
    read.assert_called_once()
    assert "input is unavailable" in capsys.readouterr().out.lower()

    monkeypatch.setattr(cli_module.sys, "stdin", None)
    app.run()
    assert "input is unavailable" in capsys.readouterr().out.lower()


def test_ctrl_c_propagates_from_menu_to_main_cleanup(monkeypatch, capsys):
    import weather_email_agent.src.cli as cli_module
    import weather_email_agent.src.main as main_module

    app = WeatherCLI(database=Mock(), jobs=Mock())
    monkeypatch.setattr(cli_module.console, "input", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        app.run()

    lifecycle = Mock()
    lifecycle.jobs.start = Mock()
    lifecycle.run = Mock(side_effect=KeyboardInterrupt)
    lifecycle.jobs.shutdown = Mock()
    monkeypatch.setattr(main_module, "WeatherCLI", lambda: lifecycle)
    monkeypatch.setattr(sys, "argv", ["run.py"])
    main_module.main()
    lifecycle.jobs.start.assert_called_once_with()
    lifecycle.jobs.shutdown.assert_called_once_with()
    assert "Shutting down" in capsys.readouterr().out


def test_cli_accepts_exit_choice_through_windows_native_stdin_pipe():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "run.py"], cwd=root, input="13\n", capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "Select an option" in result.stdout
    assert "Shutting down" not in result.stdout


def test_mocked_end_to_end_report_delivery_and_history(tmp_path, location):
    database = Database(tmp_path / "e2e.sqlite3")
    weather = {"location": location, "current": {"temperature_2m": 18}, "hourly": [], "daily": {}}
    weather_client = Mock(fetch=Mock(return_value=weather))
    air_client = Mock(fetch=Mock(return_value={"available": False, "current": {}, "hourly": []}))
    report_client = Mock(create=Mock(return_value={"subject": "Weather", "text": "Briefing", "html": "<p>Briefing</p>"}))
    email_client = Mock()
    agent = WeatherAgent(database, weather_client, air_client, report_client, email_client)

    agent.send_report(location, "sender@example.com", "receiver@example.com", password="test-only-secret")

    weather_client.fetch.assert_called_once_with(location)
    air_client.fetch.assert_called_once_with(location)
    report_client.create.assert_called_once()
    email_client.send.assert_called_once_with("sender@example.com", "receiver@example.com", "test-only-secret", "Weather", "Briefing", "<p>Briefing</p>")
    assert database.deliveries()[0]["status"] == "accepted"

    email_client.send.side_effect = RuntimeError("delivery rejected")
    with pytest.raises(RuntimeError, match="delivery rejected"):
        agent.send_report(location, "sender@example.com", "receiver@example.com", password="test-only-secret")
    failed = database.deliveries()[0]
    assert failed["status"] == "failed"
    assert "test-only-secret" not in failed["details"]


def test_end_to_end_weather_groq_failure_fallback_and_mocked_email(tmp_path, weather_data):
    database = Database(tmp_path / "fallback-e2e.sqlite3")
    weather_service = Mock(fetch=Mock(return_value=weather_data))
    air_service = Mock(fetch=Mock(return_value=weather_data["air_quality"]))
    ai_service = Mock(model="mock-model", analyze=Mock(side_effect=GroqAnalysisError("schema validation failed")))
    smtp = FakeSMTP()
    email_service = EmailService(smtp_factory=Mock(return_value=smtp), retries=0)
    agent = WeatherAgent(database, weather_service, air_service, ReportService(ai_service), email_service)

    report = agent.send_report(weather_data["location"], "sender@example.com", "receiver@example.com", password="test-only-password")

    assert "NON-AI FALLBACK" in report["html"]
    assert "verified Open-Meteo data" in report["text"]
    assert len(smtp.sent) == 1
    assert smtp.sent[0]["To"] == "receiver@example.com"
    assert database.deliveries()[0]["status"] == "accepted"