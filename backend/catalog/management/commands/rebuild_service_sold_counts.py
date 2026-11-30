"""按已完成订单重建服务累计销售数量。"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandParser

from backend.catalog.services import rebuild_completed_service_sold_counts


class Command(BaseCommand):
    """提供历史订单服务销量的幂等回填入口。"""

    help = "按已完成订单重新计算所有服务的累计销售数量。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="只统计需要调整的服务，不写入数据库",
        )

    def handle(self, *args: object, **options: object) -> None:
        result = rebuild_completed_service_sold_counts(dry_run=bool(options["dry_run"]))
        action = "待调整" if result["dry_run"] else "已更新"
        self.stdout.write(
            self.style.SUCCESS(
                f"服务总数 {result['service_count']}，{action} {result['changed_count']} 个服务。"
            )
        )
