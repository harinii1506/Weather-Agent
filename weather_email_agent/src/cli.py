from __future__ import annotations

import getpass
import sys
from datetime import datetime
from typing import Any

from dotenv import set_key
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from weather_email_agent.src.config import ROOT, settings
from weather_email_agent.src.database.db_manager import Database, db
from weather_email_agent.src.scheduler.job_manager import JobManager
from weather_email_agent.src.services.ai_service import AIService
from weather_email_agent.src.services.agent_service import WeatherAgent
from weather_email_agent.src.services.air_quality_service import AirQualityService, aqi_category
from weather_email_agent.src.services.email_service import EmailService
from weather_email_agent.src.services.location_service import LocationService
from weather_email_agent.src.services.weather_service import WeatherService
from weather_email_agent.src.utils.security import get_gmail_password, save_gmail_password
from weather_email_agent.src.utils.validators import validate_email
from weather_email_agent.src.utils.weather_codes import compass_direction

console = Console()


class InputUnavailable(RuntimeError):
    """Raised when terminal input has reached EOF or is no longer available."""


class WeatherCLI:
    def __init__(self, database: Database | None = None, jobs: JobManager | None = None):
        self.database = database or db
        self.jobs = jobs or JobManager(self.database)
        self.locations = LocationService()
        self.agent = WeatherAgent(self.database)

    @staticmethod
    def _read_input(prompt: str) -> str:
        """Read through Rich's console and turn closed stdin into a controlled exit."""
        if sys.stdin is None or getattr(sys.stdin, "closed", False):
            raise InputUnavailable("Standard input is unavailable.")
        try:
            return console.input(prompt)
        except (EOFError, OSError) as exc:
            raise InputUnavailable("Standard input is unavailable or has reached EOF.") from exc

    @staticmethod
    def _read_secret(prompt: str) -> str:
        if sys.stdin is None or getattr(sys.stdin, "closed", False):
            raise InputUnavailable("Standard input is unavailable.")
        try:
            return getpass.getpass(prompt)
        except (EOFError, OSError) as exc:
            raise InputUnavailable("Standard input is unavailable or has reached EOF.") from exc

    def _location(self, prompt: bool = True) -> tuple[int, dict[str, Any]]:
        if prompt:
            console.print("\n[bold]Choose location input[/bold]  [1] Place name  [2] Exact coordinates")
            choice = self._read_input("Selection: ").strip()
            if choice == "1":
                query = self._read_input("City / place: ").strip()
                if not query:
                    raise ValueError("Enter a city or place name.")
                matches = self.locations.search(query)
                if not matches:
                    raise ValueError("No matching locations were returned.")
                table = Table("#", "Place", "Region", "Country", "Coordinates", "Timezone", box=box.SIMPLE)
                for idx, item in enumerate(matches, 1):
                    table.add_row(str(idx), item["name"], item.get("admin1", ""), item.get("country", ""), f"{item['latitude']:.5f}, {item['longitude']:.5f}", item["timezone"])
                console.print(table)
                index = int(self._read_input("Confirm result number: ")) - 1
                if not 0 <= index < len(matches):
                    raise ValueError("Invalid location selection.")
                location = matches[index]
            elif choice == "2":
                location = self.locations.manual_coordinates(float(self._read_input("Latitude: ")), float(self._read_input("Longitude: ")))
            else:
                raise ValueError("Choose 1 or 2.")
            location_id = self.database.save_location(location)
            self.database.set_config("current_location_id", str(location_id))
            return location_id, location
        location_id = int(self.database.get_config("current_location_id", "0") or "0")
        if not location_id:
            raise RuntimeError("Configure a location first.")
        return location_id, self.database.get_location(location_id)

    def configure(self) -> None:
        location_id, location = self._location()
        console.print(f"[green]Saved:[/green] {location['name']} ({location['latitude']}, {location['longitude']}) · {location['timezone']}")
        sender = validate_email(self._read_input("Sender Gmail address: "))
        recipient = validate_email(self._read_input("Receiver email address: "))
        password = self._read_secret("Gmail App Password (hidden): ").replace(" ", "")
        if not password:
            raise ValueError("Gmail App Password cannot be empty.")
        save_gmail_password(sender, password)
        self.database.save_email_config(sender, recipient)
        console.print("[green]Location and email settings saved. Gmail password stored in Windows Credential Manager.[/green]")

    def _email_config(self) -> dict[str, str]:
        config = self.database.get_email_config()
        if not config:
            raise RuntimeError("Configure sender and recipient first.")
        return config

    def send_now(self) -> None:
        _, location = self._location(False)
        config = self._email_config()
        console.print(Panel(f"Send a fresh weather briefing to {config['recipient']} for {location['name']}?", title="Confirm Delivery"))
        if self._read_input("Type SEND to confirm: ").strip() != "SEND":
            console.print("Cancelled.")
            return
        self.agent.send_report(location, config["sender"], config["recipient"])
        console.print("[green]SMTP accepted the message.[/green]")

    def schedule_once(self) -> None:
        location_id, location = self._location(False)
        config = self._email_config()
        value = datetime.fromisoformat(self._read_input(f"Date and time in {location['timezone']} (YYYY-MM-DD HH:MM): "))
        console.print(f"Schedule fresh report for {value} {location['timezone']} to {config['recipient']}? Type SCHEDULE to confirm.")
        if self._read_input("> ").strip() != "SCHEDULE": return
        job_id = self.jobs.schedule_once(location_id, config["sender"], config["recipient"], value, location["timezone"])
        console.print(f"[green]Scheduled:[/green] {job_id}")

    def schedule_daily(self) -> None:
        location_id, location = self._location(False)
        config = self._email_config()
        run_time = self._read_input(f"Daily time (HH:MM, {location['timezone']}): ").strip()
        console.print(f"Schedule a daily fresh report at {run_time} {location['timezone']} to {config['recipient']}? Type SCHEDULE to confirm.")
        if self._read_input("> ").strip() != "SCHEDULE": return
        job_id = self.jobs.schedule_daily(location_id, config["sender"], config["recipient"], run_time, location["timezone"])
        console.print(f"[green]Daily schedule created:[/green] {job_id}")

    def view_jobs(self) -> None:
        jobs = self.jobs.list_jobs()
        table = Table("Job ID", "Type", "Recipient", "Location", "Timezone", "Next execution", "Last status", box=box.SIMPLE)
        for job in jobs:
            location = self.database.get_location(job["location_id"])
            table.add_row(job["job_id"], job["schedule_type"], job["recipient"], location["name"], job["timezone"], job.get("next_execution") or "Unavailable", job.get("last_status") or "Not run")
        console.print(table if jobs else "No active scheduled emails.")

    def cancel_job(self) -> None:
        self.view_jobs()
        job_id = self._read_input("Job ID to cancel: ").strip()
        console.print("Cancelled." if self.jobs.cancel(job_id) else "Job not found or already completed.")

    def history(self) -> None:
        rows = self.database.deliveries()
        table = Table("Attempted", "Status", "Recipient", "Location", "Details", box=box.SIMPLE)
        for row in rows:
            table.add_row(row["attempted_at"], row["status"], row["recipient"], row["location"], row["details"])
        console.print(table if rows else "No delivery history.")

    def test_open_meteo(self) -> None:
        _, location = self._location(False)
        weather = WeatherService().fetch(location)
        AirQualityService().fetch(location)
        console.print("[green]Open-Meteo forecast and air-quality endpoints responded successfully.[/green]")
        console.print(f"{weather['current'].get('weather_description')} · {weather['current'].get('temperature_2m')} °C")

    def test_groq(self) -> None:
        console.print(f"Model: {settings.groq_model}")
        result = AIService().test_connection()
        console.print(f"[green]Groq responded: {result}[/green]")

    def test_gmail(self) -> None:
        config = self._email_config()
        password = get_gmail_password(config["sender"])
        if not password:
            raise RuntimeError("No Gmail App Password is saved.")
        EmailService().test_connection(config["sender"], password)
        console.print("[green]Gmail SMTP authentication succeeded.[/green]")

    def preview(self) -> None:
        _, location = self._location(False)
        weather = self.agent.collect(location)
        current, daily = weather["current"], weather["daily"]
        air = weather["air_quality"].get("current", {})
        console.print(Panel(f"{location['name']} ({location['latitude']:.4f}, {location['longitude']:.4f}) · {location['timezone']}\nObserved: {weather['observed_at']}", title="Current Weather"))
        table = Table("Field", "Value", box=box.SIMPLE)
        table.add_row("Condition", str(current.get("weather_description", "Unavailable")))
        table.add_row("Temperature", f"{current.get('temperature_2m', 'Unavailable')} °C; feels {current.get('apparent_temperature', 'Unavailable')} °C")
        table.add_row("Humidity / Rain", f"{current.get('relative_humidity_2m', 'Unavailable')}% / {current.get('precipitation', 'Unavailable')} mm")
        table.add_row("Wind", f"{current.get('wind_speed_10m', 'Unavailable')} km/h {compass_direction(current.get('wind_direction_10m'))}; gusts {current.get('wind_gusts_10m', 'Unavailable')} km/h")
        visibility_km = f"{float(current['visibility']) / 1000:.1f} km" if current.get("visibility") is not None else "Unavailable"
        table.add_row("Pressure / Visibility", f"{current.get('surface_pressure', 'Unavailable')} hPa / {visibility_km}")
        table.add_row("Air quality", f"US AQI {air.get('us_aqi', 'Unavailable')} ({aqi_category(air.get('us_aqi'))}), PM2.5 {air.get('pm2_5', 'Unavailable')}, PM10 {air.get('pm10', 'Unavailable')}" if weather["air_quality"].get("available") else "Unavailable")
        table.add_row("Today", f"{daily.get('weather_description')} · {daily.get('temperature_2m_max')} / {daily.get('temperature_2m_min')} °C · rain max {daily.get('precipitation_probability_max')}%")
        console.print(table)
        hourly = Table("Time", "Condition", "Temp °C", "Rain %", "Rain mm", "Wind km/h", "Visibility km", box=box.SIMPLE)
        for row in weather["hourly"]:
            hourly.add_row(row["time"], row["weather_description"], str(row.get("temperature_2m", "Unavailable")), str(row.get("precipitation_probability", "Unavailable")), str(row.get("precipitation", "Unavailable")), str(row.get("wind_speed_10m", "Unavailable")), f"{float(row['visibility'])/1000:.1f}" if row.get("visibility") is not None else "Unavailable")
        console.print(hourly)

    def settings_menu(self) -> None:
        console.print(f"Database: {self.database.path}\nGroq model: {settings.groq_model}\nGroq API key: {'configured' if settings.groq_api_key else 'not configured'}")
        if self._read_input("Update Groq API key in local .env? (y/N): ").strip().lower() == "y":
            key = self._read_secret("Groq API key (hidden): ").strip()
            if not key: raise ValueError("API key cannot be empty.")
            env_path = ROOT / ".env"
            env_path.touch(exist_ok=True)
            set_key(str(env_path), "GROQ_API_KEY", key)
            console.print("Saved in .env. Restart the agent to load the updated key.")
        if self._read_input("Change Groq model in local .env? (y/N): ").strip().lower() == "y":
            model = self._read_input("Model identifier: ").strip()
            if not model: raise ValueError("Model identifier cannot be empty.")
            env_path = ROOT / ".env"
            env_path.touch(exist_ok=True)
            set_key(str(env_path), "GROQ_MODEL", model)
            console.print("Model setting saved. Use 'Test Groq Connection' to validate the model against the account.")

    def run(self) -> None:
        actions = {"1": self.configure, "2": self.send_now, "3": self.schedule_once, "4": self.schedule_daily, "5": self.view_jobs, "6": self.cancel_job, "7": self.history, "8": self.test_open_meteo, "9": self.test_groq, "10": self.test_gmail, "11": self.preview, "12": self.settings_menu}
        while True:
            console.print(Panel("[bold cyan]AI WEATHER INTELLIGENCE AGENT[/bold cyan]\n\n1. Configure Location and Email\n2. Send Weather Report Now\n3. Schedule One-Time Email\n4. Schedule Daily Email\n5. View Scheduled Emails\n6. Cancel Scheduled Email\n7. View Email Delivery History\n8. Test Open-Meteo Connection\n9. Test Groq Connection\n10. Test Gmail Connection\n11. View Current Weather in Terminal\n12. Settings\n13. Exit", box=box.DOUBLE))
            try:
                choice = self._read_input("Select an option: ").strip()
            except InputUnavailable:
                console.print("[yellow]Terminal input is unavailable; exiting the menu.[/yellow]")
                return
            if not choice:
                console.print("[yellow]Enter an option from 1 to 13.[/yellow]")
                continue
            if choice == "13": return
            action = actions.get(choice)
            if not action:
                console.print("[yellow]Choose an option from 1 to 13.[/yellow]")
                continue
            try:
                action()
            except InputUnavailable:
                console.print("[yellow]Terminal input is unavailable; exiting the menu.[/yellow]")
                return
            except Exception as exc:
                console.print(f"[red]{type(exc).__name__}: {exc}[/red]")