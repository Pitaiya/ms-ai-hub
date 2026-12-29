"""Worker entrypoint running OutboundConsumer with signal-driven graceful shutdown."""

import logging
import signal
import threading
from types import FrameType

from src.core.config.settings import HubSettings
from src.core.container.container import build_hub


def main() -> None:
    """Configure logging, wire SIGTERM/SIGINT to a threading.Event, build the hub from env
    settings and run the outbound consumer until stopped, always closing the hub.

    Entry point for `python -m src.main` that supports graceful pod termination without
    exposing inbound ports.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()

    def _request_stop(_signum: int, _frame: FrameType | None) -> None:
        """Signal handler that sets the shared stop event when SIGTERM or SIGINT arrives.

        Lets run_forever finish its current iteration and exit cleanly.
        """
        stop.set()

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)

    hub = build_hub(HubSettings.from_env())
    try:
        hub.consumer.run_forever(stop)
    finally:
        hub.close()


if __name__ == "__main__":
    main()
