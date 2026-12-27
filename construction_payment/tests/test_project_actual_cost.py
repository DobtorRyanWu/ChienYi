# -*- coding: utf-8 -*-
"""工程的實際成本＝頂層契約工項的實際請款金額合計，不可每一層重複加總（2026-12-27）。

淡五號（三層工項）實際請款 19,906,700，工程上卻存成 57,424,211：上層的金額已經包含
子工項，又把每一層都加了一次。
"""
from odoo import fields
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_payment')
class TestProjectActualCost(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({
            'name': '實際成本測試工程', 'code': 'ACT-COST', 'state': 'construction',
            'company_id': cls.env.company.id, 'budget_amount': 2000.0,
        })
        cls.root = cls._task('壹', '發包工程費')
        cls.section = cls._task('一', '施工費', cls.root)
        cls.item = cls._task('1', '一般工項', cls.section, 100.0, 10.0)

    @classmethod
    def _task(cls, no, name, parent=None, qty=1.0, price=0.0, **vals):
        return cls.env['project.task'].create({
            'name': name, 'item_no': no, 'project_id': cls.project.id, 'unit': 'M3',
            'parent_id': parent.id if parent else False, 'planned_qty': qty, 'unit_price': price, **vals})

    def _estimate(self, *lines):
        estimate = self.env['payment.estimate'].create({
            'project_id': self.project.id, 'estimate_date': fields.Date.today()})
        Line = self.env['payment.estimate.line']
        for task, qty in lines:
            Line.create(dict(Line._prepare_line_vals(task, 10), estimate_id=estimate.id, estimate_qty=qty))
        return estimate

    def _approve(self, estimate):
        estimate.action_submit_estimate()
        estimate.action_approve()

    def test_three_levels_counted_once(self):
        """三層工項：核定 500 元，實際成本就是 500，不是 1,500；預算使用率跟著對。"""
        self._approve(self._estimate((self.item, 50.0)))
        self.assertEqual(self.root.actual_amount, 500.0, '前提：上層已包含子工項')
        self.assertEqual(self.project.actual_cost, 500.0)
        self.assertEqual(self.project.budget_usage_rate, 25.0)

    def test_draft_estimate_not_counted(self):
        """草稿估驗不算（照原本的規則），核定之後才算。"""
        estimate = self._estimate((self.item, 50.0))
        self.assertEqual(self.project.actual_cost, 0.0)
        self._approve(estimate)
        self.assertEqual(self.project.actual_cost, 500.0)

    def test_several_roots_and_excluded_item(self):
        """多個頂層工項都要加；預備單價項目不計入（跟契約金額同一套）。"""
        other = self._task('貳', '另一個頂層工項', None, 10.0, 20.0)
        spare = self._task('參', '預備單價項目', None, 10.0, 30.0, exclude_from_contract_amount=True)
        self._approve(self._estimate((self.item, 50.0), (other, 5.0), (spare, 1.0)))
        self.assertEqual(spare.actual_amount, 30.0, '前提：預備單價項目自己有金額')
        self.assertEqual(self.project.actual_cost, 600.0)
        spare.exclude_from_contract_amount = False
        self.assertEqual(self.project.actual_cost, 630.0, '改了排除勾選要跟著重算')