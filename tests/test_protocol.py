from datetime import datetime, timezone

import pytest

from backend.app.models import Envelope


def test_envelope_requires_aware_timestamp_and_limits_chunks():
    base = {"v": 1, "type": "output.chunk", "id": "x", "ts": datetime.now(timezone.utc), "payload": {"data": "ok"}}
    assert Envelope.model_validate(base).type == "output.chunk"
    with pytest.raises(ValueError):
        Envelope.model_validate({**base, "payload": {"data": "x" * (64 * 1024 + 1)}})
    with pytest.raises(ValueError):
        Envelope.model_validate({**base, "ts": datetime.now()})
