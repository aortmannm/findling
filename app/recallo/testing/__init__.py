"""Test helpers for connector authors: a fake-service base and the conformance suite."""

import pytest

pytest.register_assert_rewrite("recallo.testing.conformance")

from recallo.testing.conformance import ConnectorConformance  # noqa: E402
from recallo.testing.fake import FakeService, route  # noqa: E402

__all__ = ["ConnectorConformance", "FakeService", "route"]
