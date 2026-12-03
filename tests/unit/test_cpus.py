"""How many CPU threads the built-in embedder uses when the config doesn't say."""

from pathlib import Path

import pytest

from findling.embed.cpus import indexing_threads, usable_cpus


def cgroup_v2(tmp_path: Path, cpu_max: str) -> Path:
    (tmp_path / "cpu.max").write_text(cpu_max + "\n")
    return tmp_path


def cgroup_v1(tmp_path: Path, quota: str, period: str) -> Path:
    cpu = tmp_path / "cpu"
    cpu.mkdir()
    (cpu / "cpu.cfs_quota_us").write_text(quota + "\n")
    (cpu / "cpu.cfs_period_us").write_text(period + "\n")
    return tmp_path


def test_cpu_affinity_counts_when_there_is_no_cgroup_limit(tmp_path: Path) -> None:
    assert usable_cpus(affinity=4, cgroup_root=cgroup_v2(tmp_path, "max 100000")) == 4


def test_no_cgroup_files_fall_back_to_affinity(tmp_path: Path) -> None:
    assert usable_cpus(affinity=6, cgroup_root=tmp_path) == 6


def test_a_cgroup_v2_quota_caps_the_count(tmp_path: Path) -> None:
    assert usable_cpus(affinity=12, cgroup_root=cgroup_v2(tmp_path, "400000 100000")) == 4


def test_a_fractional_quota_rounds_up(tmp_path: Path) -> None:
    assert usable_cpus(affinity=12, cgroup_root=cgroup_v2(tmp_path, "150000 100000")) == 2


def test_a_cgroup_v1_quota_caps_the_count(tmp_path: Path) -> None:
    root = cgroup_v1(tmp_path, "200000", "100000")
    assert usable_cpus(affinity=12, cgroup_root=root) == 2


def test_an_unlimited_cgroup_v1_quota_is_ignored(tmp_path: Path) -> None:
    assert usable_cpus(affinity=8, cgroup_root=cgroup_v1(tmp_path, "-1", "100000")) == 8


def test_a_garbled_cgroup_file_is_ignored(tmp_path: Path) -> None:
    assert usable_cpus(affinity=3, cgroup_root=cgroup_v2(tmp_path, "nonsense")) == 3


@pytest.mark.parametrize(
    ("cpus", "threads"), [(1, 1), (2, 1), (3, 1), (4, 2), (5, 2), (8, 4), (12, 6)]
)
def test_indexing_takes_about_half_the_cpus_and_leaves_one_for_search(
    cpus: int, threads: int
) -> None:
    assert indexing_threads(cpus) == threads
