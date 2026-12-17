"""Pure checks of the write-loss attribution rule used by the #119 invariant."""
from __future__ import annotations

import logging

from tests.characterization._attribution import attributed_write_loss


def _record(level: int, message: str) -> logging.LogRecord:
    return logging.LogRecord("hermes_librarian", level, __file__, 0, message, None, None)


def test_error_naming_the_lost_op_id_attributes_the_loss():
    assert attributed_write_loss([_record(logging.ERROR, "write lost op_id=abc123")], {"abc123"})


def test_unrelated_error_does_not_attribute_a_loss():
    records = [_record(logging.ERROR, "schema migration failed: unrelated")]
    assert not attributed_write_loss(records, {"abc123"})


def test_error_naming_a_different_turn_does_not_attribute_this_loss():
    records = [_record(logging.ERROR, "write lost op_id=zzz999")]
    assert not attributed_write_loss(records, {"abc123"})


def test_warning_naming_the_lost_op_id_is_not_enough():
    assert not attributed_write_loss([_record(logging.WARNING, "queue full op_id=abc123")], {"abc123"})


def test_no_lost_ops_means_nothing_is_attributed():
    assert not attributed_write_loss([_record(logging.ERROR, "anything")], set())
