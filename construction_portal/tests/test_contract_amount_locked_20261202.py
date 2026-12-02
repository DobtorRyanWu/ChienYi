# -*- coding: utf-8 -*-
"""前台：有已套用的契約變更單之後，契約金額不能改（2026-12-02 契約金額規則 R4，portal 2.47.0）。

沒有變更單時照舊可以手改（PJ-10，見 test_eagle_parity_20261120）。
這兩支在 2.46.0／supervision_base 6.14.4 的程式上會失敗。
"""
import re

from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.tests.dash_fixtures import (
    SUPERVISION_USER_VALS, contractor_project_vals, make_contractor)

LEADER = 'construction_supervision_base.group_portal_leader'


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalContractAmountLocked(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ctrl = ConstructionPortal()
        contractor = make_contractor(env, '契約金額鎖定前台營造')
        cls.project = env['project.project'].create({
            'name': '契約金額鎖定前台工程', 'code': 'CA-PORTAL', 'project_type': 'general',
            'state': 'construction', 'company_id': env.company.id,
            **contractor_project_vals(contractor)})
        env['project.task'].create({'name': '契約金額鎖定工項', 'project_id': cls.project.id,
                                    'unit': 'M', 'planned_qty': 100.0, 'unit_price': 10.0})
        cls.leader = env['res.users'].create({
            'name': 'ca_portal_leader', 'login': 'ca_portal_leader',
            'groups_id': [(6, 0, [env.ref(LEADER).id])], **SUPERVISION_USER_VALS})
        env['supervision.project.member'].create({'project_id': cls.project.id, 'user_id': cls.leader.id})

    def _drive(self, method, *args, **kw):
        """跑真實路由、模板真的渲染；回 (values, html)，redirect 時 values 為 None、html 為 Location。"""
        self.env.flush_all()
        self.env.invalidate_all()
        env = self.env(user=self.leader)
        seen = {}
        with MockRequest(env) as req:
            req.httprequest.files.getlist.return_value = []
            req.httprequest.args = {}
            req.params = {}
            req.render = lambda tpl, vals=None, **k: seen.update(tpl=tpl, vals=vals) or '<render>'
            res = method(*args, **kw)
            if 'tpl' not in seen:
                return None, res.headers.get('Location', '')
            html = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
        self.env.invalidate_all()
        return seen['vals'], html.decode() if isinstance(html, bytes) else str(html)

    def _apply_lump_order(self, lump):
        if 'contract.change.order' not in self.env:
            self.skipTest('沒有裝 construction_contract_change')
        order = self.env['contract.change.order'].create({
            'project_id': self.project.id, 'change_date': '2026-02-01', 'change_reason': 'other',
            'other_reason_detail': '測試', 'lump_adjust_amount': lump})
        order.action_submit()
        order.action_review()
        order.action_approve()
        order.action_apply()
        self.env.flush_all()

    def test_update_blocked_after_applied_change(self):
        self._apply_lump_order(100.0)
        locked_amount = self.project.contract_amount
        self.assertAlmostEqual(locked_amount, 1100.0, places=2)
        _vals, loc = self._drive(self.ctrl.portal_construction_project_update, self.project.id,
                                 location='不該被存的地點', contract_amount=str(locked_amount + 1))
        self.assertIn('error=contract_amount_locked', loc)
        self.env.invalidate_all()
        self.assertAlmostEqual(self.project.contract_amount, locked_amount, places=2)
        self.assertNotEqual(self.project.location, '不該被存的地點', '退回時整筆不存')
        # 金額原樣送回來（沒改）照常存檔
        _vals, loc = self._drive(self.ctrl.portal_construction_project_update, self.project.id,
                                 location='只改地點', contract_amount=str(locked_amount))
        self.assertIn('message=updated', loc)
        self.env.invalidate_all()
        self.assertEqual(self.project.location, '只改地點')

    def test_edit_page_amount_readonly_after_applied_change(self):
        self._apply_lump_order(100.0)
        vals, html = self._drive(self.ctrl.portal_construction_project_edit, self.project.id)
        self.assertIsNotNone(vals, html)
        self.assertTrue(vals.get('contract_amount_locked'))
        element = re.search(r'<input[^>]*name="contract_amount"[^>]*>', html).group(0)
        self.assertIn('readonly', element)
        self.assertIn('不能直接修改', html)
        _vals, html = self._drive(self.ctrl.portal_construction_project_edit, self.project.id,
                                  error='contract_amount_locked')
        self.assertIn('這次沒有存檔', html)
