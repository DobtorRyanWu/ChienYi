# -*- coding: utf-8 -*-
"""6.19.0（2026-12-11）：手機「行事曆」的起始值改成所有等級都開（使用者問「手機上這五項要不要也對現場人員、閱覽者開」答「要」）。

起始值只在「還沒有的格子」補（access_switch._seed_missing），已經建好表的庫（開發站、測試複本）要在這裡跟上。
只動還是舊起始值的格子：現場人員、閱覽者那兩欄的「增」「改」都關著的；有人手動開過其中一個的不動。
表還不存在（從 6.18.0 以前直接升上來）就什麼都不做——表建好時直接照新的起始值補。
"""
import logging

_logger = logging.getLogger(__name__)

TABLE = 'construction_access_switch'
FEATURE = 'p.calendar'
TIERS = ('field', 'observer')   # access_features.TIER_FIELD、TIER_OBSERVER


def migrate(cr, version):
    cr.execute("SELECT to_regclass(%s)", (TABLE,))
    if not cr.fetchone()[0]:
        return
    cr.execute(f"""
        UPDATE {TABLE} SET perm_create = TRUE, perm_write = TRUE
         WHERE feature = %s AND tier IN %s AND NOT perm_create AND NOT perm_write
    """, (FEATURE, TIERS))
    _logger.info('權限開關表：手機行事曆起始值改開，更新 %s 格', cr.rowcount)
