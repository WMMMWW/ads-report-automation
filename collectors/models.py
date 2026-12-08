from __future__ import annotations

from django.db import models


class ReportTag(models.Model):
    name = models.CharField("标签名称", max_length=100, unique=True)
    enabled = models.BooleanField("启用", default=True)
    metric_cost = models.BooleanField("消耗", default=True)
    metric_orders = models.BooleanField("订单", default=True)
    metric_gmv = models.BooleanField("GMV", default=True)
    metric_wallet_balance = models.BooleanField("钱包余额", default=False)
    metric_refund_gmv = models.BooleanField("退货 GMV", default=False)
    metric_recharge = models.BooleanField("充值", default=False)
    note = models.CharField("备注", max_length=255, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "报表标签"
        verbose_name_plural = "报表标签"

    def __str__(self) -> str:
        return self.name
