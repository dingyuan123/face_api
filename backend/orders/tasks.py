"""订单超时处理异步任务。"""

from __future__ import annotations

from celery import shared_task

from backend.orders.services import auto_refund_unstarted_orders, expire_pending_accept_orders


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def expire_pending_accept_orders_task(self) -> dict[str, int]:
    """定时处理超过接单时限的订单，任务必须幂等。"""

    try:
        return expire_pending_accept_orders()
    except Exception as exc:
        raise self.retry(exc=exc) from exc


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def auto_refund_unstarted_orders_task(self) -> dict[str, int]:
    """定时退款超过开始履约窗口但尚未开始的订单，任务必须幂等。"""

    try:
        return auto_refund_unstarted_orders()
    except Exception as exc:
        raise self.retry(exc=exc) from exc
