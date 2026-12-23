"""Test helpers for connector authors: a fake-service base and the conformance suite."""

import pytest

pytest.register_assert_rewrite("seekloft.testing.conformance")

from seekloft.testing.conformance import ConnectorConformance  # noqa: E402
from seekloft.testing.fake import FakeService, route  # noqa: E402

__all__ = ["ConnectorConformance", "FakeService", "route"]
