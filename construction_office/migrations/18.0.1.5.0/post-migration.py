# -*- coding: utf-8 -*-
"""1.5.0：既有公文補收發文號。

收發文號（register_no）是這一版才有的欄位。升級前就在庫裡的公文沒有號，這裡補上：
每家公司、收文與發文各自照日期先後編（收文看收文日期，沒有才看公文日期；發文看公文日期）。
人填的文號（doc_number）不動，也不替舊的發文補發文字號。全新安裝沒有舊公文，不會跑這支。
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    count = env['construction.official.doc']._backfill_register_no()
    _logger.info('construction_office 1.5.0：既有公文補收發文號 %s 筆', count)
