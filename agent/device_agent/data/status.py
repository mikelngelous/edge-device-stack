"""What the data plane exposes to the control plane: a read-only summary."""

from .outbox import Outbox
from .sync import SyncWorker


def summary(outbox: Outbox, sync: SyncWorker) -> dict | None:
    snapshot = outbox.snapshot()
    if snapshot is None:
        return None
    return snapshot | {"backend": {"state": sync.state, "last_error": sync.last_error}}
