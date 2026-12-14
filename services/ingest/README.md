# Ingest: source connectors

Each source is one file in `tangent_ingest/sources/` that fetches records and turns each into a
`ContentNode` (`tangent_ingest/models.py`). The framework in `tangent_ingest/connector.py`
produces them to `raw.content.<source>` and handles the rest:

| | |
|---|---|
| Retries | 429, 5xx and network errors: exponential backoff with jitter, honouring `Retry-After`; 401/403 stop the run |
| Rate limits | requests start at most `--rps` per second, however many run at once |
| Checkpoints | `.state/<name>.json` advances only after Kafka acknowledges a page; Ctrl-C and re-run to resume |
| Metrics | requests, retries, produced, skipped by reason (with examples), throughput; per page and cumulative in the checkpoint |

```bash
uv run python -m tangent_ingest --list
uv run python -m tangent_ingest wikipedia --help
uv run python -m tangent_ingest wikipedia --limit 100 --dry-run   # fetch and print, produce nothing
```

## Adding a source

Create `tangent_ingest/sources/<name>.py` with one `Connector` subclass and a test next to the
others. Nothing else needs registering: the file name is the CLI name.

```python
from ..connector import Connector, Page, Skip
from ..models import ContentNode


class ExampleConnector(Connector):
    source = "example"  # topic raw.content.example
    rps = 2

    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        data = await self.http.get_json("https://api.example.org/items", {"after": cursor, "n": size})
        return Page(data["items"], data.get("next"))  # next=None: this was the last page

    def normalize(self, item: dict) -> ContentNode:
        if not item.get("open_license"):
            raise Skip("not openly licensed")  # counted by reason, never produced
        return ContentNode(source="example", external_id=item["id"], kind="object",
                           title=item["title"], url=item["url"], license=item["license"])
```

Test `normalize` on saved sample responses, and `fetch_page` with `httpx.MockTransport` if its
paging is tricky; `tests/test_connector.py` already covers retries, limits and checkpoints.

Wikimedia rejects requests without a contact in the User-Agent: set `WIKIMEDIA_USER_AGENT` (or
`INGEST_USER_AGENT` for every source) in your environment to `AppName/version (your contact)`.
