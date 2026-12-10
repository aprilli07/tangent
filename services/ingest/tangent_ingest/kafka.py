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

    def send(self, node: ContentNode) -> None:
        self._producer.produce(node.topic, key=node.key, value=node.model_dump_json())
        self._producer.poll(0)

    def flush(self) -> None:
        self._producer.flush(10)
