# -*- coding: utf-8 -*-
"""6.21.1（2026-12-27）：工程的實際成本改成只加頂層工項，重算全部工程。

actual_cost、budget_usage_rate 是 stored compute，改公式之後 -u 不會自己重算，
所以排進重算佇列、flush 落庫。只動這兩個欄位，不碰工項與估驗。
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {'active_test': False, 'tracking_disable': True})
    cr.execute('SELECT id, actual_cost FROM project_project')
    before = dict(cr.fetchall())
    projects = env['project.project'].search([])
    for fname in ('actual_cost', 'budget_usage_rate'):
        env.add_to_compute(projects._fields[fname], projects)
    env.flush_all()
    cr.execute('SELECT id, actual_cost FROM project_project')
    changed = [pid for pid, cost in cr.fetchall() if abs((cost or 0) - (before.get(pid) or 0)) > 0.005]
    _logger.info('實際成本改成只加頂層工項：重算工程 %d 個，數字有變的 %d 個', len(projects), len(changed))