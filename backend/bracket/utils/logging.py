import logging
import re

from bracket.config import environment

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def log_value(value: object) -> str:
    """Keep request values on one line even for handlers without SanitizedLogFormatter."""
    text = str(value).replace("\r\n", " ").replace("\n", " ")
    return _CONTROL_CHARS.sub(" ", text)


class SanitizedLogFormatter(logging.Formatter):
    """Sanitize message text to a single clean line while preserving multiline tracebacks."""

    def formatMessage(self, record: logging.LogRecord) -> str:
        record.message = log_value(record.message)
        return super().formatMessage(record)


def create_logger(level: int) -> logging.Logger:
    log_formatter = SanitizedLogFormatter(
        fmt="[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s"
    )

    logger = logging.getLogger("bracket")  # pylint: disable=redefined-outer-name
    logger.setLevel(level)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(log_formatter)
    logger.addHandler(console_handler)

    return logger


logger = create_logger(environment.get_log_level())
logger.info("Current env: %s", environment.value)
