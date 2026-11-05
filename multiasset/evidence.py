"""Read-side uncertainty is distinct from incompatible, confirmed evidence."""
from broker.alpaca_paper import UncertainResponse


class PendingEvidence(UncertainResponse):
    """A newer GET may resolve this observation; never authorize a POST."""


class SnapshotMismatch(PendingEvidence):
    """Order/FILL evidence agrees, but financial snapshots need confirmation."""


class ReadDeadline(PendingEvidence):
    """The bounded read window ended; keep entries paused for later GETs."""
