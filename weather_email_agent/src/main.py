from __future__ import annotations

import argparse

from rich.console import Console

from weather_email_agent.src.cli import WeatherCLI


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Weather Intelligence and Email Automation Agent")
    parser.add_argument("--check", action="store_true", help="Initialize storage and validate CLI startup, then exit")
    args = parser.parse_args()
    app = WeatherCLI()
    if args.check:
        Console().print("Weather Email Agent initialized; SQLite storage is ready.")
        return
    try:
        app.jobs.start()
        app.run()
    except KeyboardInterrupt:
        Console().print("\nShutting down...")
    finally:
        app.jobs.shutdown()


if __name__ == "__main__":
    main()