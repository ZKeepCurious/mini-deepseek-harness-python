"""跨版本数据迁移（040 工作包 C）：只读预检与备份契约，不写用户域。"""
from __future__ import annotations

from .c1_execute import (
    C1MigrationError,
    C1PrepareResult,
    commit_c1_migration,
    migration_c1_dir,
    prepare_c1_migration,
)
from .c1_plan import (
    build_schedule_unit_v3,
    build_workspace_unit_v3_from_mini_registry,
)
from .c1_precheck import (
    C1PrecheckReport,
    backup_manifest,
    default_c1_paths,
    run_c1_precheck,
)

__all__ = [
    "C1MigrationError",
    "C1PrecheckReport",
    "C1PrepareResult",
    "backup_manifest",
    "build_schedule_unit_v3",
    "build_workspace_unit_v3_from_mini_registry",
    "commit_c1_migration",
    "default_c1_paths",
    "migration_c1_dir",
    "prepare_c1_migration",
    "run_c1_precheck",
]