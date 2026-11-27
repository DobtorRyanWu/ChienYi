# -*- coding: utf-8 -*-
"""估驗超量：不擋，只亮紅燈（老闆 2026-11-18：「不綁系統，只做防呆」「有這個狀況就亮紅燈，現場自己要注意」）。

2026-11-20 已有：明細行 is_over_qty（清單整列變紅）、按「核定」時跳確認。當時沒有留測試，這裡補上，並加
估驗單表頭的提醒（over_qty_line_count／over_qty_note：表單上方一行紅字、公司儀表板「最近一期估驗」的紅燈）。

鎖住的行為：
1. 本次估驗後的累計 > 已確認施工日誌累計到估驗日 → 超量；剛好等於不算。
2. 彙總項（一式）不判斷。
3. 超量不擋存檔；畫面上的「核定」先跳確認，不直接核定。
4. 估驗單表頭的超量項數與說明跟著明細變。
5. 第 2 期以後比的是「累計對累計」，不是累計對本期（TestEstimateOverQtyLaterPeriod；2026-11-27 修）。
"""
from datetime import timedelta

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


@tagged('post_install', '-at_install', 'construction_payment')
class TestEstimateOverQtyLaterPeriod(TransactionCase):
    """第 2 期以後的超量：累計估驗數量要和「施工日誌累計到估驗日」比，不是和本期的日誌完成量比。

    修前（2026-11-20～27）拿累計估驗數量去比 available_qty（本期日誌完成量），以前估過的工項到了下一期
    幾乎都被判超量：dev 工程 524 第 6 期 76 項全是誤判（累計估驗 720＝日誌累計 720，本期只有 120）。
    舊系統（EAGLE）擋的是「本次估驗數量 ≤ 日誌累計 − 上次估驗累計」，等於累計對累計。
    """

    FIRST_DAYS_AGO = 10

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.today = fields.Date.today()
        cls.first_day = cls.today - timedelta(days=cls.FIRST_DAYS_AGO)
        cls.project = cls.env['project.project'].create({
            'name': '估驗超量第二期測試工程', 'code': 'EST-OVER2', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.company.id,
        })
        cls.schedule = cls.env['progress.schedule'].create({
            'project_id': cls.project.id, 'change_date': cls.first_day})
        cls.schedule.write({'state': 'active'})
        cls.employee = cls.env['hr.employee'].create({'name': '超量第二期測試員工', 'company_id': cls.company.id})
        Task = cls.env['project.task']

        def task(item_no, name):
            return Task.create({'name': name, 'project_id': cls.project.id, 'item_no': item_no, 'unit': 'm3',
                                'planned_qty': 100.0, 'unit_price': 10.0})

        cls.task_keep_up = task('1', '兩期都估到和日誌一樣多')
        cls.task_idle = task('2', '第一期估過、第二期沒做也沒估')
        cls.task_really_over = task('3', '第二期估得比日誌多')
        # 第一期：日誌 30／25／30，估 30／20／30，核定
        cls._log(cls.first_day, ((cls.task_keep_up, 30.0), (cls.task_idle, 25.0), (cls.task_really_over, 30.0)))
        cls.first = cls._estimate(cls.first_day, ((cls.task_keep_up, 30.0), (cls.task_idle, 20.0),
                                                 (cls.task_really_over, 30.0)))
        cls.first.action_approve()
        # 第二期：日誌再加 10／0／5（累計 40／25／35），估 10／0／10（累計估驗 40／20／40）
        cls._log(cls.today, ((cls.task_keep_up, 10.0), (cls.task_really_over, 5.0)))
        cls.second = cls._estimate(cls.today, ((cls.task_keep_up, 10.0), (cls.task_idle, 0.0),
                                               (cls.task_really_over, 10.0)))
        cls.env.invalidate_all()

    @classmethod
    def _log(cls, day, task_qtys):
        sheet = cls.env['daily.log.sheet'].create({
            'supervision_project_id': cls.project.id, 'company_id': cls.company.id,
            'employee_id': cls.employee.id, 'log_date': day})
        for task, qty in task_qtys:
            cls.env['daily.log.line'].create({
                'sheet_id': sheet.id, 'work_item_id': task.id, 'entry_type': 'contract', 'daily_qty': qty,
                'date': day})
        sheet.action_mark_filled()

    @classmethod
    def _estimate(cls, day, task_qtys):
        estimate = cls.env['payment.estimate'].create({'project_id': cls.project.id, 'estimate_date': day})
        Line = cls.env['payment.estimate.line']
        for sequence, (task, qty) in enumerate(task_qtys, start=1):
            Line.create(dict(Line._prepare_line_vals(task, sequence), estimate_id=estimate.id, estimate_qty=qty))
        return estimate

    def _line(self, estimate, task):
        return estimate.line_ids.filtered(lambda l: l.task_id == task)

    def test_second_period_compares_cumulative_with_cumulative(self):
        keep_up = self._line(self.second, self.task_keep_up)
        idle = self._line(self.second, self.task_idle)
        really_over = self._line(self.second, self.task_really_over)
        # 前提：累計估驗 40／20／40；本期可估驗（本期日誌完成量）10／0／5
        self.assertEqual((keep_up | idle | really_over).mapped('cumulative_estimate_qty'), [40.0, 20.0, 40.0])
        self.assertEqual((keep_up | idle | really_over).mapped('available_qty'), [10.0, 0.0, 5.0])
        # 日誌累計 40／25／35 → 只有第三項（40 > 35）超量。修前三項都是 True
        self.assertEqual(
            (keep_up.is_over_qty, idle.is_over_qty, really_over.is_over_qty), (False, False, True))
        self.assertEqual(self.second.over_qty_line_count, 1)
        self.assertIn('3', self.second.over_qty_note)

    def test_without_estimate_date_only_contract_qty_counts(self):
        """還沒填估驗日期：不知道日誌要算到哪一天，只比契約數量（不因為「日誌是 0」整張變紅）。"""
        no_date = self.env['payment.estimate'].create({'project_id': self.project.id})
        Line = self.env['payment.estimate.line']
        within = Line.create(dict(Line._prepare_line_vals(self.task_idle, 1), estimate_id=no_date.id,
                                  estimate_qty=5.0))
        beyond = Line.create(dict(Line._prepare_line_vals(self.task_keep_up, 2), estimate_id=no_date.id,
                                  estimate_qty=120.0))      # 契約 100（沒有估驗日期時前期累計也是 0）
        self.env.invalidate_all()
        self.assertFalse(no_date.estimate_date, '前提：沒有估驗日期')
        self.assertEqual((within.is_over_qty, beyond.is_over_qty), (False, True))
