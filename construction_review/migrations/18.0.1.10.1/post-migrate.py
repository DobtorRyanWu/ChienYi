# -*- coding: utf-8 -*-
"""1.10.1：送審延遲天數改成「實際送審日期（review_date）－預定日期」，既有記錄要重算一次。

review_delay_days 是儲存的計算欄位，計算式改了以後 Odoo 不會自己重算既有的列。
2026-11-27 前它算的是 final_review_date（審查日期）－預定日期（當時 final_review_date 被誤標成「送審-實際日期」）。
兩個日期缺一個時是 0，和 _compute_review_delay_days 一致。只改這一欄，不動任何日期。
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE supervision_review_application
           SET review_delay_days = CASE
                   WHEN expected_review_date IS NOT NULL AND review_date IS NOT NULL
                   THEN review_date - expected_review_date
                   ELSE 0
               END
         WHERE review_delay_days IS DISTINCT FROM CASE
                   WHEN expected_review_date IS NOT NULL AND review_date IS NOT NULL
                   THEN review_date - expected_review_date
                   ELSE 0
               END
    """)
    _logger.info('construction_review 1.10.1：送審延遲天數重算 %d 筆', cr.rowcount)
