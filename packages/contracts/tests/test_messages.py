import pytest
from pydantic import ValidationError

from tg_contracts import Event


class ChestOpened(Event):
    viewer: str


def test_messages_are_immutable():
    event = ChestOpened(viewer="alice")
    with pytest.raises(ValidationError):
        event.viewer = "bob"  # type: ignore[misc]


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        ChestOpened(viewer="alice", typo="x")  # type: ignore[call-arg]


def test_each_message_gets_unique_id():
    assert ChestOpened(viewer="a").message_id != ChestOpened(viewer="a").message_id


def test_round_trips_through_json():
    event = ChestOpened(viewer="alice")
    assert ChestOpened.model_validate_json(event.model_dump_json()) == event
