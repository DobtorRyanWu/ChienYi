# -*- coding: utf-8 -*-
"""契約工項施工時程（甘特圖第三段，使用者 2026-12-01：把甘特圖加進工程管理系統）。

一個工程的契約工項排成一張時程圖：每個工項兩條——
* 預定：工項上的「預定開始／預定完成時間」（planned_date_start／planned_date_end）。在這個畫面拖曳或填日期。
  上層工項自己沒填時，由子項彙總（畫面畫淡，不能拖）。
* 實際：已確認的施工日誌裡，這個工項有施作數量（> 0）的最早與最晚日期；上層工項由子項彙總。
  只算已確認的日誌（CONFIRMED_SHEET_STATES，和工項累計完成數量、估驗同一個條件）；
  進度曲線是連編輯中的日誌也算，所以兩個畫面可能差幾天——畫面上有寫。

時程以「日」為單位，日期一律是台灣日期。工項的兩個欄位是 Datetime（資料庫存 UTC）：
寫入時開始＝台灣那一天 00:00:00、完成＝台灣那一天 23:59:59；讀出來時換回台灣日期。讀與寫用同一組換算。
資料以看的人的權限讀、寫（不 sudo）。
"""
from datetime import datetime, time

import pytz

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.construction_daily_log.models.project_task import CONFIRMED_SHEET_STATES
from odoo.addons.construction_supervision_base.utils.local_date import LOCAL_TZ, local_today, to_local_date

TASK_MODEL = 'project.task'
LOG_LINE_MODEL = 'daily.log.line'
LOG_ENTRY_CONTRACT = 'contract'         # 日誌明細的類型：契約工項（自填的項目沒有對應的工項）
# 一個工程一次最多載入幾個工項（目前最大的工程 1,639 個）；超過就只畫前面這些，畫面會寫
TASK_SCHEDULE_LIMIT = 5000
DAY_END = time(23, 59, 59)


def local_day_start_utc(day):
    """台灣那一天的 00:00:00 → 資料庫存的 naive UTC。"""
    return LOCAL_TZ.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)


def local_day_end_utc(day):
    """台灣那一天的 23:59:59 → 資料庫存的 naive UTC。"""
    return LOCAL_TZ.localize(datetime.combine(day, DAY_END)).astimezone(pytz.utc).replace(tzinfo=None)


def _iso(day):
    return day.isoformat() if day else False


def _widen(span, other):
    """兩段起訖取聯集（任一邊是 None 就回另一邊）。"""
    if not span:
        return other
    if not other:
        return span
    return min(span[0], other[0]), max(span[1], other[1])


class ProjectProjectTaskSchedule(models.Model):
    _inherit = 'project.project'

    def get_task_schedule_data(self):
        """這個工程的契約工項施工時程。

        回傳 {'today', 'project': {'id', 'name', 'contract_start', 'contract_end'}, 'can_edit', 'truncated',
              'limit', 'tasks': [...]}
        task（照工項樹的順序，上層在前、子項跟在後面）：
          id、name、item_no、depth、parent_id（上層不在這個工程裡就是 False）、has_children、
          planned_start／planned_end（ISO 日期或 False）、planned_own（True＝自己填的；False＝由子項彙總或沒有）、
          actual_start／actual_end（ISO 日期或 False）、completion_rate（%）
        can_edit：看的人能不能在畫面上填預定日期（有工項寫入權而且不是受限帳號）。
        """
        self.ensure_one()
        Task = self.env[TASK_MODEL]
        tasks = Task.search([('project_id', '=', self.id)], limit=TASK_SCHEDULE_LIMIT + 1)
        truncated = len(tasks) > TASK_SCHEDULE_LIMIT
        tasks = tasks[:TASK_SCHEDULE_LIMIT]
        task_ids = set(tasks.ids)

        # 工項樹：子項照模型的排序（工項編號）掛在上層底下；上層不在這個工程裡的當成最上層
        children, roots = {}, []
        for task in tasks:
            parent_id = task.parent_id.id
            if parent_id in task_ids:
                children.setdefault(parent_id, []).append(task)
            else:
                roots.append(task)

        own_planned = {}
        for task in tasks:
            start, end = to_local_date(task.planned_date_start), to_local_date(task.planned_date_end)
            if start and end and start <= end:
                own_planned[task.id] = (start, end)
        actual = self._task_schedule_actual_spans(tasks)

        rows = []

        def walk(nodes, depth):
            """照樹的順序排列；回這一批節點（含底下全部）的 (預定起訖聯集, 實際起訖聯集)。"""
            planned_union, actual_union = None, None
            for task in nodes:
                row = {
                    'id': task.id,
                    'name': task.name or '',
                    'item_no': task.full_item_no or task.item_no or '',
                    'depth': depth,
                    'parent_id': task.parent_id.id if task.parent_id.id in task_ids else False,
                    'has_children': bool(children.get(task.id)),
                    'completion_rate': round(task.completion_rate or 0.0, 2),
                }
                rows.append(row)
                child_planned, child_actual = walk(children.get(task.id, []), depth + 1)
                planned = own_planned.get(task.id) or child_planned
                span = _widen(actual.get(task.id), child_actual)
                row.update(
                    planned_start=_iso(planned and planned[0]), planned_end=_iso(planned and planned[1]),
                    planned_own=task.id in own_planned,
                    actual_start=_iso(span and span[0]), actual_end=_iso(span and span[1]))
                planned_union = _widen(planned_union, planned)
                actual_union = _widen(actual_union, span)
            return planned_union, actual_union

        walk(roots, 0)
        return {
            'today': local_today().isoformat(),
            'project': {'id': self.id, 'name': self.name or '',
                        'contract_start': _iso(self.contract_start_date), 'contract_end': _iso(self.contract_end_date)},
            # 被範圍規則拒絕寫入的受限帳號，has_access 只看 ACL 會回 True，所以另外看受限帳號
            'can_edit': bool(Task.has_access('write') and not self.env.user._dash_is_restricted()),
            'truncated': truncated,
            'limit': TASK_SCHEDULE_LIMIT,
            'tasks': rows,
        }

    def _task_schedule_actual_spans(self, tasks):
        """{工項 id: (最早施作日, 最晚施作日)}：已確認的日誌裡施作數量大於 0 的明細。讀不到日誌明細就是空的。"""
        if not tasks or LOG_LINE_MODEL not in self.env:
            return {}
        Line = self.env[LOG_LINE_MODEL]
        if not Line.has_access('read'):
            return {}
        groups = Line._read_group(
            [('work_item_id', 'in', tasks.ids), ('entry_type', '=', LOG_ENTRY_CONTRACT), ('daily_qty', '>', 0),
             ('sheet_state', 'in', CONFIRMED_SHEET_STATES), ('date', '!=', False)],
            groupby=['work_item_id'], aggregates=['date:min', 'date:max'])
        return {task.id: (first, last) for task, first, last in groups}


class ProjectTaskSchedule(models.Model):
    _inherit = TASK_MODEL

    def set_planned_dates(self, start_date, end_date):
        """施工時程畫面改一個工項的預定起訖。日期是 'YYYY-MM-DD'；兩個都空＝清掉預定。

        以本人的權限寫（不 sudo）：沒有工項寫入權、或被範圍規則拒絕的帳號會拿到 AccessError。
        這個方法不在公司儀表板的方法閘門清單裡：受限帳號從畫面叫不到，直接叫也過不了寫入權。
        """
        self.ensure_one()
        start = fields.Date.to_date(start_date) if start_date else False
        end = fields.Date.to_date(end_date) if end_date else False
        if bool(start) != bool(end):
            raise UserError('預定開始與預定完成要一起填，或一起清掉。')
        if start and end < start:
            raise UserError('預定完成不可以早於預定開始。')
        self.write({
            'planned_date_start': local_day_start_utc(start) if start else False,
            'planned_date_end': local_day_end_utc(end) if end else False,
        })
        return True
