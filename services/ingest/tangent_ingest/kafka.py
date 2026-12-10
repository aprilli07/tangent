import os

from confluent_kafka import Producer

from .models import ContentNode


class ContentProducer:
    """Idempotent producer keyed by source:external_id, so re-running a connector is safe."""

    def __init__(self, bootstrap: str | None = None):
        self._producer = Producer({
            "bootstrap.servers": bootstrap or os.getenv("KAFKA_BOOTSTRAP", "localhost:19092"),
            "enable.idempotence": True,
            "acks": "all",
        })
        self.failed = 0

    def _on_delivery(self, err, _msg) -> None:
        if err is not None:
            self.failed += 1

    def send(self, node: ContentNode) -> None:
        self._producer.produce(node.topic, key=node.key, value=node.model_dump_json(), on_delivery=self._on_delivery)
        self._producer.poll(0)

    def flush(self) -> None:
        self._producer.flush(10)

    def flush_all(self, timeout: float = 60) -> int:
        """Block until every message is acknowledged. Returns how many were not (unsent + failed)."""
        remaining = self._producer.flush(timeout)
        failed, self.failed = self.failed, 0
        return remaining + failed
