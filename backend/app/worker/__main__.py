"""``python -m app.worker`` – start one worker process (one job at a time, Abschnitt 12.8)."""

from app.bootstrap import build_backend
from app.logging_setup import configure_logging
from app.settings import load_settings
from app.worker.handlers import HANDLERS
from app.worker.loop import Worker


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    backend = build_backend(settings, validate_tools=settings.tool_registry is not None)
    worker = Worker(backend, HANDLERS)
    worker.install_signal_handlers()
    try:
        worker.startup_cleanup()
        worker.start_background_threads()
        worker.run_forever()
    finally:
        backend.close()


if __name__ == "__main__":
    main()
