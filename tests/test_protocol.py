import json

import pytest

from companion.device.protocol import (
    MAX_LINE_BYTES,
    WORKER_TO_CORE,
    Message,
    MessageType,
    ProtocolError,
    decode,
    encode,
)


def test_roundtrip():
    message = Message(
        type=MessageType.HEARTBEAT, source="n1", payload={"resources": {"ram": 1}}
    )
    raw = encode(message)
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1
    assert decode(raw, WORKER_TO_CORE) == message


def _raw(**overrides):
    data = Message(type="heartbeat", source="n1").to_dict()
    data.update(overrides)
    data = {k: v for k, v in data.items() if v is not ...}
    return json.dumps(data).encode()


@pytest.mark.parametrize(
    "raw",
    [
        b"not json\n",
        b"[1,2]\n",
        _raw(schema_version=2),
        _raw(schema_version=...),
        _raw(type=...),
        _raw(type="task_assign"),  # Richtung falsch
        _raw(source=""),
        _raw(payload=[1]),
        _raw(message_id=...),
        b"\xff\xfe\n",
    ],
)
def test_invalid_messages(raw):
    with pytest.raises(ProtocolError):
        decode(raw, WORKER_TO_CORE)


def test_legacy_message_without_type_is_rejected():
    legacy = json.dumps(
        {"source": "nord2-02", "name": "device.heartbeat", "payload": {}}
    ).encode()
    with pytest.raises(ProtocolError):
        decode(legacy, WORKER_TO_CORE)


def test_too_large_message():
    message = Message(type="event", source="n", payload={"x": "a" * MAX_LINE_BYTES})
    with pytest.raises(ProtocolError):
        encode(message)
