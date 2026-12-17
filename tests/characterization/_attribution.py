"""Attribution rule for write-loss reports (HM-00D.1, item 2 of the review).

A write loss counts as reported only when an ERROR-level record names the op_id of
the turn that was lost. Any other ERROR (an unrelated failure, a different turn)
does not satisfy it. Pure: no database, no provider.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable


def attributed_write_loss(records: Iterable[logging.LogRecord], op_ids: set[str]) -> bool:
    """True iff some ERROR-level record's message contains one of the lost op_ids."""
    if not op_ids:
        return False
    return any(
        record.levelno >= logging.ERROR
        and any(op in record.getMessage() for op in op_ids)
        for record in records
    )
