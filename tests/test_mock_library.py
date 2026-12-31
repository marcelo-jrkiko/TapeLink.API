import random
import pytest
from app.libraries.errors import LibraryError
from app.libraries.modules.mock import MockChanger


def lib():
    m = MockChanger(rng=random.Random(1))
    m.slots = {i: None for i in range(1, 25)}
    m.slots[1], m.slots[2] = "KRS001L5", "KRS002L5"
    m.drive_tape = m.drive_source = None
    m.drive_activity = "idle"
    m._wait_ops = 0
    return m


def test_move_from_empty_slot():
    with pytest.raises(LibraryError):
        lib().move_to_slot(5, 6)


def test_move_to_occupied_slot():
    with pytest.raises(LibraryError):
        lib().move_to_slot(1, 2)


def test_load_empty_slot_and_unload_empty_drive():
    m = lib()
    with pytest.raises(LibraryError):
        m.move_to_drive(5)
    with pytest.raises(LibraryError):
        m.unload_drive()


def test_busy_drive_rejects_load_and_unload():
    m = lib()
    m.move_to_drive(1)
    m.drive_activity = "writing"
    with pytest.raises(LibraryError, match="busy"):
        m.move_to_drive(2)
    with pytest.raises(LibraryError, match="busy"):
        m.unload_drive()


def test_busy_drive_waits_two_ops_then_unloads():
    m = lib()
    m.move_to_drive(1)
    m.drive_activity = "reading"
    m.rng = random.Random(0)
    # force the load attempt
    m.rng.shuffle = lambda names: names.sort(key=lambda n: n != "move_to_drive")
    assert m.random_operation() == "drive_wait"
    assert m._wait_ops == 2
    m.random_operation()
    assert m.drive_tape == "KRS001L5"
    m.random_operation()
    assert m.drive_tape is None and m._wait_ops == 0
    assert "KRS001L5" in m.slots.values()


def test_random_operations_never_raise():
    m = MockChanger(rng=random.Random(3))
    for _ in range(500):
        m.random_operation()
    assert m.tape_count() > 0
