# -*- coding: utf-8 -*-
"""契約工項施工時程（甘特圖第三段，2026-12-01；models/task_schedule.py）。

每個契約工項兩條：預定（可以填）、實際（由施工日誌自動帶）。這裡鎖住：
* 列的順序是工項樹的順序（上層在前、子項跟在後面），帶層級；
* 實際＝已確認的施工日誌裡，這個工項有施作數量（> 0）的最早與最晚日期；編輯中的日誌不算、數量 0 或負數不算；
  上層工項由子項彙總；
* 預定：自己有填用自己的；沒填由子項彙總（標成不是自己的，畫面畫淡、不能拖）；
* 填預定日期：以「日」為單位來回一致（寫 12-01～12-10，讀回同樣兩天），資料庫存的是台灣那兩天的頭與尾；
  只填一邊、結束早於開始都擋；兩邊都清空＝清掉；
* 唯讀：受限帳號 can_edit 是 False。
期望值依夾具寫死，不是拿實作再算一次。
"""
from datetime import date, datetime
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

D1, D2, D3, D4, D5 = (date(2026, 11, day) for day in (2, 3, 4, 5, 6))


@tagged('post_install', '-at_install', 'construction_progress')
class TestTaskSchedule(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.employee = env['hr.employee'].create({'name': '施工時程測試員工', 'company_id': env.company.id})
        cls.project = env['project.project'].create({
            'name': '施工時程測試工程', 'code': 'TS-P', 'project_type': 'general', 'state': 'construction',
            'company_id': env.company.id, 'contract_start_date': date(2026, 11, 1),
            'contract_end_date': date(2026, 12, 31)})
        Task = env['project.task']
        cls.a = Task.create({'name': '壹 假設工程', 'project_id': cls.project.id, 'item_no': '1'})
        cls.a1 = Task.create({'name': '圍籬', 'project_id': cls.project.id, 'item_no': '1.1', 'parent_id': cls.a.id})
        cls.a2 = Task.create({'name': '告示牌', 'project_id': cls.project.id, 'item_no': '1.2', 'parent_id': cls.a.id})
        cls.b = Task.create({'name': '貳 結構工程', 'project_id': cls.project.id, 'item_no': '2'})
        # 日誌：a1 在 D1、D3 有施作（已確認），D5 的那一筆日誌還在編輯中；a2 在 D2 是負數沖銷、D4 有施作
        cls._log(D1, [(cls.a1, 5.0)])
        cls._log(D2, [(cls.a2, -1.0)])
        cls._log(D3, [(cls.a1, 2.0)])
        cls._log(D4, [(cls.a2, 3.0)])
        cls._log(D5, [(cls.a1, 4.0)], confirm=False)
        env.flush_all()
        env.invalidate_all()

    @classmethod
    def _log(cls, day, items, confirm=True):
        sheet = cls.env['daily.log.sheet'].create({
            'supervision_project_id': cls.project.id, 'company_id': cls.env.company.id,
            'employee_id': cls.employee.id, 'log_date': day})
        for task, qty in items:
            cls.env['daily.log.line'].create({
                'sheet_id': sheet.id, 'entry_type': 'contract', 'work_item_id': task.id, 'daily_qty': qty, 'date': day})
        if confirm:
            sheet.write({'state': 'filled'})
        return sheet

    def _rows(self, project=None):
        self.env.flush_all()
        self.env.invalidate_all()
        data = (project or self.project).get_task_schedule_data()
        return {row['id']: row for row in data['tasks']}, data

    def test_rows_follow_the_item_tree(self):
        rows, data = self._rows()
        self.assertEqual([(row['id'], row['depth'], row['has_children'], row['parent_id']) for row in data['tasks']], [
            (self.a.id, 0, True, False), (self.a1.id, 1, False, self.a.id), (self.a2.id, 1, False, self.a.id),
            (self.b.id, 0, False, False)])
        self.assertEqual((data['project']['id'], data['project']['contract_start'], data['project']['contract_end']),
                         (self.project.id, '2026-11-01', '2026-12-31'))
        self.assertEqual(data['truncated'], False)
        # 工項編號用系統的「完整項次」（full_item_no：最頂層不算，從第二層起每層一段），和契約工項清單同一個寫法；
        # 最頂層自己沒有完整項次，退回它的工項編號
        self.assertEqual([(rows[task.id]['name'], rows[task.id]['item_no']) for task in (self.a, self.a1, self.a2, self.b)],
                         [('壹 假設工程', '1'), ('圍籬', '1'), ('告示牌', '2'), ('貳 結構工程', '2')])

    def test_actual_span_comes_from_confirmed_logs(self):
        rows, _data = self._rows()
        # a1：D1、D3 已確認；D5 的日誌還在編輯中，不算
        self.assertEqual((rows[self.a1.id]['actual_start'], rows[self.a1.id]['actual_end']), ('2026-11-02', '2026-11-04'))
        # a2：D2 是負數，不算；只有 D4
        self.assertEqual((rows[self.a2.id]['actual_start'], rows[self.a2.id]['actual_end']), ('2026-11-05', '2026-11-05'))
        # 上層由子項彙總：D1～D4
        self.assertEqual((rows[self.a.id]['actual_start'], rows[self.a.id]['actual_end']), ('2026-11-02', '2026-11-05'))
        # 沒有任何日誌的工項：沒有實際，不是今天也不是 0
        self.assertEqual((rows[self.b.id]['actual_start'], rows[self.b.id]['actual_end']), (False, False))

    def test_planned_dates_round_trip_by_day_and_roll_up(self):
        self.assertIs(self.a1.set_planned_dates('2026-12-01', '2026-12-10'), True)
        # 資料庫存的是台灣那兩天的頭與尾（UTC：12-01 00:00 台灣＝11-30 16:00；12-10 23:59:59 台灣＝12-10 15:59:59）
        self.assertEqual((self.a1.planned_date_start, self.a1.planned_date_end),
                         (datetime(2026, 11, 30, 16, 0, 0), datetime(2026, 12, 10, 15, 59, 59)))
        rows, _data = self._rows()
        self.assertEqual((rows[self.a1.id]['planned_start'], rows[self.a1.id]['planned_end'], rows[self.a1.id]['planned_own']),
                         ('2026-12-01', '2026-12-10', True))
        # 上層自己沒填：由子項彙總，標成不是自己的
        self.assertEqual((rows[self.a.id]['planned_start'], rows[self.a.id]['planned_end'], rows[self.a.id]['planned_own']),
                         ('2026-12-01', '2026-12-10', False))
        self.a2.set_planned_dates('2026-12-05', '2026-12-20')
        rows, _data = self._rows()
        self.assertEqual((rows[self.a.id]['planned_start'], rows[self.a.id]['planned_end']), ('2026-12-01', '2026-12-20'))
        # 上層自己填了：用自己的
        self.a.set_planned_dates('2026-11-20', '2026-12-25')
        rows, _data = self._rows()
        self.assertEqual((rows[self.a.id]['planned_start'], rows[self.a.id]['planned_end'], rows[self.a.id]['planned_own']),
                         ('2026-11-20', '2026-12-25', True))
        # 兩邊都清空＝清掉
        self.a1.set_planned_dates(False, False)
        rows, _data = self._rows()
        self.assertEqual((rows[self.a1.id]['planned_start'], rows[self.a1.id]['planned_end'], rows[self.a1.id]['planned_own']),
                         (False, False, False))
        self.assertEqual((self.a1.planned_date_start, self.a1.planned_date_end), (False, False))
        # 沒填也沒有子項的工項
        self.assertEqual((rows[self.b.id]['planned_start'], rows[self.b.id]['planned_end'], rows[self.b.id]['planned_own']),
                         (False, False, False))

    def test_planned_dates_must_come_in_pairs_and_in_order(self):
        with self.assertRaises(UserError):
            self.a1.set_planned_dates('2026-12-01', False)
        with self.assertRaises(UserError):
            self.a1.set_planned_dates(False, '2026-12-10')
        with self.assertRaises(UserError):
            self.a1.set_planned_dates('2026-12-10', '2026-12-01')
        # 同一天開始與完成可以（一天的工作）
        self.a1.set_planned_dates('2026-12-10', '2026-12-10')
        rows, _data = self._rows()
        self.assertEqual((rows[self.a1.id]['planned_start'], rows[self.a1.id]['planned_end']), ('2026-12-10', '2026-12-10'))

    def test_restricted_account_cannot_edit(self):
        self.assertIs(self._rows()[1]['can_edit'], True, '有工項寫入權、不是受限帳號：可以填預定日期')
        with patch.object(type(self.env['res.users']), '_dash_is_restricted', return_value=True):
            self.assertIs(self._rows()[1]['can_edit'], False, '受限帳號（營造方、唯讀角色帳號）只能看')
