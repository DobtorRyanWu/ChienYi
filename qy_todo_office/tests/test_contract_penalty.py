# -*- coding: utf-8 -*-
"""逾期罰款「照契約金額算」（1.3.0；1209 會議老闆交辦）。修改前沒有這個依據，每一支都會失敗。"""
from datetime import date, timedelta

from freezegun import freeze_time

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.mail_activity import PENALTY_CAP_RATIO, PENALTY_CONTRACT

TAIPEI = 'Asia/Taipei'
TODAY = date(2026, 11, 18)
NOW_UTC = '2026-11-18 02:00:00'     # 台灣時間 11-18 上午 10 點
# 老闆舉的例子：一天罰一萬五、一天罰一千＝契約金額 1,500 萬、100 萬的千分之一
CONTRACT_BIG = 15000000.0
CONTRACT_SMALL = 1000000.0
DAILY_BIG = 15000.0
DAILY_SMALL = 1000.0
DOUBLE_PERMILLE = 2.0


@tagged('post_install', '-at_install', 'qy_todo')
class TestQyTodoContractPenalty(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='qy_penalty_a',
                                 groups='base.group_user,project.group_project_user', tz=TAIPEI)
        cls.Activity = cls.env['mail.activity']
        cls.big = cls._project('QYPEN-BIG', CONTRACT_BIG)
        cls.small = cls._project('QYPEN-SMALL', CONTRACT_SMALL)

    @classmethod
    def _project(cls, code, amount, company=None):
        company = company or cls.env.company
        project = cls.env['project.project'].with_company(company).create({
            'name': '罰款測試工程 %s' % code, 'code': code, 'project_type': 'general',
            'state': 'construction', 'company_id': company.id})
        project.write({'contract_amount': amount})
        assert project.contract_amount == amount, '測試工程的契約金額沒寫進去'
        return project

    def _todo(self, project, deadline, **extra):
        vals = {'summary': '工期', 'user_id': self.user.id, 'date_deadline': deadline,
                'qy_project_id': project.id, 'qy_penalty_basis': PENALTY_CONTRACT}
        vals.update(extra)
        return self.Activity._qy_todo_create_standalone(vals)

    @freeze_time(NOW_UTC)
    def test_daily_is_contract_amount_times_permille(self):
        """契約 1,500 萬 → 一天一萬五；100 萬 → 一天一千（預設千分之一）"""
        big = self._todo(self.big, TODAY - timedelta(days=20))
        small = self._todo(self.small, TODAY - timedelta(days=20))
        self.assertEqual((big.qy_penalty_daily, small.qy_penalty_daily), (DAILY_BIG, DAILY_SMALL))
        self.assertEqual((big.qy_penalty_total, small.qy_penalty_total), (20 * DAILY_BIG, 20 * DAILY_SMALL))

    @freeze_time(NOW_UTC)
    def test_passed_amount_is_ignored_for_contract_basis(self):
        """照契約金額算的不收手填金額"""
        todo = self._todo(self.small, TODAY - timedelta(days=1), qy_penalty_daily=999999.0)
        self.assertEqual(todo.qy_penalty_daily, DAILY_SMALL)

    @freeze_time(NOW_UTC)
    def test_recomputes_when_ratio_or_amount_changes(self):
        todo = self._todo(self.small, TODAY - timedelta(days=10))
        self.small.write({'qy_penalty_daily_permille': DOUBLE_PERMILLE})
        self.assertEqual(todo.qy_penalty_daily, DOUBLE_PERMILLE * DAILY_SMALL)
        self.assertEqual(todo.qy_penalty_total, 10 * DOUBLE_PERMILLE * DAILY_SMALL)
        self.small.write({'contract_amount': CONTRACT_BIG})
        self.assertEqual(todo.qy_penalty_daily, DOUBLE_PERMILLE * DAILY_BIG)

    @freeze_time(NOW_UTC)
    def test_total_is_capped_at_twenty_percent_of_contract(self):
        """逾期 300 天 × 千分之一＝三成，超過上限：只算到契約金額的兩成"""
        todo = self._todo(self.small, TODAY - timedelta(days=300))
        self.assertEqual(todo.qy_overdue_days, 300)
        self.assertEqual(todo.qy_penalty_total, CONTRACT_SMALL * PENALTY_CAP_RATIO)

    @freeze_time(NOW_UTC)
    def test_fixed_amount_has_no_cap_and_stays_manual(self):
        todo = self._todo(self.small, TODAY - timedelta(days=300),
                          qy_penalty_basis='fixed', qy_penalty_daily=DAILY_SMALL)
        self.assertEqual(todo.qy_penalty_total, 300 * DAILY_SMALL)
        self.small.write({'contract_amount': CONTRACT_BIG})
        self.assertEqual(todo.qy_penalty_daily, DAILY_SMALL, '定額不跟著契約金額變')

    @freeze_time(NOW_UTC)
    def test_without_project_amount_is_zero(self):
        todo = self.Activity._qy_todo_create_standalone({
            'summary': '還沒選工程', 'user_id': self.user.id, 'date_deadline': TODAY - timedelta(days=5),
            'qy_penalty_basis': PENALTY_CONTRACT})
        self.assertEqual((todo.qy_penalty_daily, todo.qy_penalty_total), (0.0, 0.0))

    @freeze_time(NOW_UTC)
    def test_cannot_point_contract_penalty_at_unreadable_project(self):
        """別家公司的工程：自己的待辦改掛過去會被擋（不然從每日罰款看得出對方的契約金額）"""
        other_company = self.env['res.company'].create({'name': 'QY 罰款測試別家公司'})
        hidden = self._project('QYPEN-HIDDEN', CONTRACT_BIG, company=other_company)
        mine = self.Activity.with_user(self.user)._qy_todo_create_standalone({
            'summary': '我的待辦', 'user_id': self.user.id, 'date_deadline': TODAY})
        with self.assertRaises(AccessError):
            mine.write({'qy_penalty_basis': PENALTY_CONTRACT, 'qy_project_id': hidden.id})
            mine.flush_recordset()
