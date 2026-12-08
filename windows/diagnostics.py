"""Local, bounded diagnostics for room connections."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
import traceback
import uuid

SESSION = uuid.uuid4().hex[:12]
_lock = threading.Lock()
_logger = None


def log_directory():
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "BongoCatParty"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "BongoParty"
    return root / "logs"


def event(name, **details):
    global _logger
    try:
        with _lock:
            if _logger is None:
                directory = log_directory()
                directory.mkdir(parents=True, exist_ok=True)
                logger = logging.getLogger("bongoparty.room.diagnostics")
                logger.setLevel(logging.INFO)
                logger.propagate = False
                handler = RotatingFileHandler(directory / "room.log", maxBytes=1024 * 1024,
                                              backupCount=2, encoding="utf-8", delay=True)
                handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%dT%H:%M:%S%z"))
                logger.addHandler(handler)
                _logger = logger
        record = {"session": SESSION, "event": name, **details}
        _logger.info(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
    except (OSError, ValueError, TypeError):
        pass


def error_details(error):
    frames = traceback.extract_tb(error.__traceback__)
    result = {"error_type": type(error).__name__}
    known_messages = {
        "Соединение закрыто": "socket_eof",
        "Неверное состояние комнаты": "invalid_room_state",
        "Неверный счётчик": "invalid_counter",
        "Неверный код комнаты": "invalid_room_code",
        "В комнате нет свободных мест": "room_full",
        "Сервер не успевает принимать нажатия": "send_queue_full",
        "Сервер интернет-комнат не ответил": "broker_timeout",
    }
    if str(error) in known_messages:
        result["category"] = known_messages[str(error)]
    if isinstance(error, OSError):
        result["errno"] = error.errno
        result["winerror"] = getattr(error, "winerror", None)
    if frames:
        result["location"] = [f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in frames[-5:]]
    return result
