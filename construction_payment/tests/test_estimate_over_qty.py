# -*- coding: utf-8 -*-
"""估驗超量：不擋，只亮紅燈（老闆 2026-11-18：「不綁系統，只做防呆」「有這個狀況就亮紅燈，現場自己要注意」）。

2026-11-20 已有：明細行 is_over_qty（清單整列變紅）、按「核定」時跳確認。當時沒有留測試，這裡補上，並加
估驗單表頭的提醒（over_qty_line_count／over_qty_note：表單上方一行紅字、公司儀表板「最近一期估驗」的紅燈）。

鎖住的行為：
1. 本次估驗後的累計 > 可估驗數量（已確認施工日誌累計）→ 超量；剛好等於不算。
2. 彙總項（一式）不判斷。
3. 超量不擋存檔；畫面上的「核定」先跳確認，不直接核定。
4. 估驗單表頭的超量項數與說明跟著明細變。
"""
from odoo import fields
from odoo.tests.common import TransactionCase, tagged

CONFIRM_MODEL = 'payment.estimate.approve.confirm'


@tagged('post_install', '-at_install', 'construction_payment')
class TestEstimateOverQty(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.project = cls.env['project.project'].create({
            'name': '估驗超量測試工程', 'code': 'EST-OVER', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.company.id,
        })
        # 建日誌前工程要有「使用中」的進度表（同 test_estimate_fill_available 的前置）
        cls.schedule = cls.env['progress.schedule'].create({
            'project_id': cls.project.id, 'change_date': fields.Date.today()})
        cls.schedule.write({'state': 'active'})
        cls.employee = cls.env['hr.employee'].create({'name': '超量測試員工', 'company_id': cls.company.id})
        Task = cls.env['project.task']
        cls.parent_task = Task.create({
            'name': '彙總群組', 'project_id': cls.project.id, 'item_no': '1', 'unit': '式',
            'planned_qty': 1.0, 'unit_price': 0.0})
        cls.task_over = Task.create({
            'name': '超量工項', 'project_id': cls.project.id, 'parent_id': cls.parent_task.id, 'item_no': '1.1',
            'unit': 'm3', 'planned_qty': 100.0, 'unit_price': 10.0})
        cls.task_ok = Task.create({
            'name': '沒超量工項', 'project_id': cls.project.id, 'item_no': '2', 'unit': 'm2',
            'planned_qty': 50.0, 'unit_price': 20.0})
        cls.task_equal = Task.create({
            'name': '剛好做滿工項', 'project_id': cls.project.id, 'item_no': '3', 'unit': 'm',
            'planned_qty': 20.0, 'unit_price': 5.0})
        cls.today = fields.Date.today()
        cls.estimate = cls.env['payment.estimate'].create({'project_id': cls.project.id, 'estimate_date': cls.today})
        Line = cls.env['payment.estimate.line']

        def line(task, sequence, qty):
            # 明細照畫面上「載入工項」的做法產生（_prepare_line_vals：契約數量、核定數量、單價由工項帶入），
            # 再填本次估驗數量——直接 create 不帶契約數量的話，契約數量是 0，任何數量都會被判成超過契約
            vals = Line._prepare_line_vals(task, sequence)
            if not task.is_summary_item:
                vals['estimate_qty'] = qty
            return Line.create(dict(vals, estimate_id=cls.estimate.id))

        cls.summary_line = line(cls.parent_task, 1, 1.0)
        cls.line_over = line(cls.task_over, 2, 40.0)        # 日誌累計 30、本次估 40 → 超過可估驗數量
        cls.line_ok = line(cls.task_ok, 3, 8.0)             # 日誌累計 15、本次估 8 → 沒超量
        cls.line_equal = line(cls.task_equal, 4, 20.0)      # 日誌累計 20＝契約 20、本次估 20 → 剛好等於，不算
        sheet = cls.env['daily.log.sheet'].create({
            'supervision_project_id': cls.project.id, 'company_id': cls.company.id,
            'employee_id': cls.employee.id, 'log_date': cls.today})
        for task, qty in ((cls.task_over, 30.0), (cls.task_ok, 15.0), (cls.task_equal, 20.0)):
            cls.env['daily.log.line'].create({
                'sheet_id': sheet.id, 'work_item_id': task.id, 'entry_type': 'contract', 'daily_qty': qty,
                'date': sheet.log_date})
        sheet.action_mark_filled()
        cls.env.invalidate_all()

    def test_line_flags(self):
        """明細行：超過可估驗數量才算；剛好等於、彙總項都不算。"""
        self.assertEqual(self.line_over.available_qty, 30.0, '前提：可估驗數量＝已確認日誌累計')
        self.assertEqual(
            (self.line_over.is_over_qty, self.line_ok.is_over_qty, self.line_equal.is_over_qty,
             self.summary_line.is_over_qty),
            (True, False, False, False))

    def test_over_qty_does_not_block_save_and_approve_asks_first(self):
        """超量不擋存檔；畫面上的「核定」先跳確認視窗，估驗單還沒被核定。"""
        self.line_ok.write({'estimate_qty': 16.0})          # 日誌累計 15 → 超量，照樣存得進去
        self.env.invalidate_all()
        self.assertTrue(self.line_ok.is_over_qty)
        before = self.estimate.state
        action = self.estimate.action_approve_with_check()
        self.assertEqual(action.get('res_model'), CONFIRM_MODEL)
        self.assertEqual(self.estimate.state, before, '跳確認時還沒核定')
        message = self.env[CONFIRM_MODEL].browse(action['res_id']).message
        self.assertIn('1.1', message)
        self.assertIn('2', message)

    def test_estimate_header_count_and_note(self):
        """估驗單表頭：超量幾項、是哪幾項；改回不超量就清掉（表單上方的紅字與儀表板紅燈讀這兩個欄位）。"""
        self.assertEqual(self.estimate.over_qty_line_count, 1)
        self.assertIn('1.1', self.estimate.over_qty_note)
        self.assertNotIn('、', self.estimate.over_qty_note, '只有一項超量')
        self.line_over.write({'estimate_qty': 30.0})        # 改成剛好等於可估驗數量
        self.env.invalidate_all()
        self.assertEqual(self.estimate.over_qty_line_count, 0)
        self.assertFalse(self.estimate.over_qty_note)
