"""How many CPUs this process may really use, and how many of them embedding takes.

``os.cpu_count()`` reports the host's CPUs, even inside a container or an LXC that
is limited to fewer. Running more ONNX threads than there are CPUs makes embedding
slower and keeps every core busy, so the count comes from the CPU affinity and the
cgroup's CPU quota instead.
"""

import math
import os
from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")


def usable_cpus(*, affinity: int | None = None, cgroup_root: Path = CGROUP_ROOT) -> int:
    """CPUs this process may run on, capped by the cgroup quota (v2 or v1) if there is one."""
    if affinity is None:
        affinity = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 0
        affinity = affinity or os.cpu_count() or 1
    quota = _cgroup_quota(cgroup_root)
    return max(1, min(affinity, math.ceil(quota))) if quota else max(1, affinity)


def indexing_threads(cpus: int) -> int:
    """About half the CPUs for embedding while indexing, leaving at least one for search."""
    return max(1, min(cpus // 2, cpus - 1))


def _cgroup_quota(root: Path) -> float | None:
    """The CPU quota in CPUs, or None when there is none or it can't be read."""
    try:
        quota, period = (root / "cpu.max").read_text().split()
    except (OSError, ValueError):
        try:
            quota = (root / "cpu" / "cpu.cfs_quota_us").read_text().strip()
            period = (root / "cpu" / "cpu.cfs_period_us").read_text().strip()
        except OSError:
            return None
    try:
        value = int(quota) / int(period)
    except (ValueError, ZeroDivisionError):  # "max" (v2) is no limit
        return None
    return value if value > 0 else None  # -1 (v1) is no limit
