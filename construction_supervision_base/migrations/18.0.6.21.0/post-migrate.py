# -*- coding: utf-8 -*-
"""6.21.0（2026-12-20）：工程停工紀錄、終止日期——舊資料照狀態變更紀錄補登。

工程狀態一直有 tracking，聊天區留著「施工中 → 停工」「停工 → 施工中」「→ 終止」的時間：
* 每一次 → 停工 開一筆停工紀錄，停工日＝那一次的日期（台灣時間）；
  下一次離開停工 → 填復工日（離開到終止的那一筆復工日留空＝停工到終止）。
* 已終止、沒有終止日期的工程 → 終止日期＝最後一次 → 終止 的日期。
* 紀錄不完整的（停工後沒有離開紀錄、現在又不是停工）不補——日期不能用猜的，寫進 log。
原因欄沒有來源，一律寫「系統升級時依狀態變更紀錄補登，原因未記錄」。
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

REASON = '（系統升級時依狀態變更紀錄補登，原因未記錄）'
SUSPENDED = {'停工', 'suspended'}
TERMINATED = {'終止', 'terminated'}


def _history(cr):
    cr.execute("""
        SELECT m.res_id, (m.date AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei')::date,
               v.old_value_char, v.new_value_char
          FROM mail_tracking_value v
          JOIN mail_message m ON m.id = v.mail_message_id
          JOIN ir_model_fields f ON f.id = v.field_id
         WHERE m.model = 'project.project' AND f.model = 'project.project' AND f.name = 'state'
         ORDER BY m.res_id, m.date, m.id
    """)
    by_project = {}
    for pid, day, old, new in cr.fetchall():
        by_project.setdefault(pid, []).append((day, old, new))
    return by_project


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {'tracking_disable': True, 'mail_notrack': True})
    Project = env['project.project'].with_context(active_test=False)
    history = _history(cr)
    made, terminated_set, skipped = 0, 0, []

    for pid, rows in history.items():
        project = Project.browse(pid).exists()
        if not project or project.suspension_ids:
            continue
        periods, start = [], None
        for day, old, new in rows:
            if new in SUSPENDED:
                start = day
            elif old in SUSPENDED and start:
                periods.append((start, None if new in TERMINATED else day))
                start = None
        if start:
            if project.state == 'suspended':
                periods.append((start, None))
            else:
                skipped.append(f'{project.display_name}（{start} 停工後沒有離開停工的紀錄）')
        if not periods:
            continue
        try:
            with cr.savepoint():
                vals = {'suspension_ids': [(0, 0, {'suspend_date': s, 'resume_date': r, 'reason': REASON})
                                           for s, r in periods]}
                if project.state == 'terminated' and not project.termination_date:
                    end = [d for d, _o, n in rows if n in TERMINATED]
                    if end:
                        vals['termination_date'] = end[-1]
                        terminated_set += 1
                project.write(vals)
                made += len(periods)
        except Exception as exc:  # noqa: BLE001 —— 一個工程補不起來不擋整個升級，寫進 log
            skipped.append(f'{project.display_name}（{exc}）')

    # 已終止、上面沒處理到（沒有停工過）的工程：只補終止日期
    for project in Project.search([('state', '=', 'terminated'), ('termination_date', '=', False)]):
        end = [d for d, _o, n in history.get(project.id, []) if n in TERMINATED]
        if not end:
            skipped.append(f'{project.display_name}（已終止，找不到 → 終止 的紀錄，終止日期留空）')
            continue
        try:
            with cr.savepoint():
                project.write({'termination_date': end[-1]})
                terminated_set += 1
        except Exception as exc:  # noqa: BLE001
            skipped.append(f'{project.display_name}（{exc}）')

    _logger.info('工程停工紀錄補登 %s 筆、終止日期補 %s 個工程', made, terminated_set)
    for line in skipped:
        _logger.warning('工程停工紀錄沒補：%s', line)
