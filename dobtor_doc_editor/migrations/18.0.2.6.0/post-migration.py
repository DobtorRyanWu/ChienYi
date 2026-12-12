# -*- coding: utf-8 -*-
"""範本卡片牆的縮圖（2026-12-12）：既有範本全部標成「要重畫」，由排程在背景分批畫。

新欄位 thumbnail_stale 在既有資料列不一定帶到預設值，這裡明確設成 TRUE；
不在升級當下畫圖（每份約 1 秒），升級時間不受影響。idempotent：重跑只是再排一次。
"""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    cr.execute("UPDATE doc_template SET thumbnail_stale = TRUE WHERE thumbnail_stale IS NOT TRUE")
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref('dobtor_doc_editor.cron_doc_template_thumbnails', raise_if_not_found=False)
    if cron:
        cron._trigger()
