import logging
import signal
import threading
from types import FrameType

from src.core.config.settings import HubSettings
from src.core.container.container import build_hub


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()

    def _request_stop(_signum: int, _frame: FrameType | None) -> None:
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
