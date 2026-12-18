import logging

from weather_email_agent.src.config import settings


def get_logger(name: str = "weather_agent") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        settings.log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(settings.log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger