# -*- coding: utf-8 -*-
"""頂列的「開工第幾天」（2026-12-24）。

新增自主檢查那一頁以前沒把天數交給頂列，頂列只剩「DAY」兩個字、沒有數字；同一個工程的其他頁都有。
真實前台帳號跑真實路由，模板實際渲染成 HTML，讀頂列那一格的字。
"""
import re
from datetime import timedelta

from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.tests.dash_fixtures import (
    contractor_project_vals, contractor_user_vals, make_contractor)
from odoo.addons.construction_supervision_base.utils.local_date import LOCAL_TZ_NAME, local_today

FIELD = 'construction_supervision_base.group_portal_user'
DAYS_SINCE_START = 9                      # 開工日＝9 天前
EXPECTED_DAY = DAYS_SINCE_START + 1       # 含頭含尾：今天是第 10 天
DAY_CELL = re.compile(r'<div class="cy-hud-day-num">(.*?)</div>', re.S)


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalHudDay(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ctrl = ConstructionPortal()
        contractor = make_contractor(env, '頂列天數測試營造')
        cls.project = env['project.project'].create({
            'name': 'PM-HUDDAY', 'code': 'PM-HUDDAY', 'project_type': 'general', 'state': 'construction',
            'company_id': env.company.id, 'contract_start_date': local_today() - timedelta(days=DAYS_SINCE_START),
            **contractor_project_vals(contractor)})
        cls.worker = env['res.users'].create({
            'name': 'hudday_worker', 'login': 'hudday_worker', 'tz': LOCAL_TZ_NAME,
            'groups_id': [(6, 0, [env.ref(FIELD).id])], **contractor_user_vals(contractor)})
        env['supervision.project.member'].create({'project_id': cls.project.id, 'user_id': cls.worker.id})

    def _day_cells(self, method, *args):
        """前台帳號跑真實路由、模板實際渲染，回頂列天數那一格裡的字（一頁只會有一格）。"""
        self.env.flush_all()
        self.env.invalidate_all()
        env = self.env(user=self.worker)
        seen = {}
        with MockRequest(env) as req:
            req.httprequest.files.getlist.return_value = []
            req.httprequest.args = {}
            req.params = {}
            req.render = lambda tpl, vals=None, **k: seen.update(tpl=tpl, vals=vals) or '<render>'
            method(*args)
            self.assertIn('tpl', seen, '路由沒有出頁面（被導走了）')
            html = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
        html = html.decode() if isinstance(html, bytes) else html
        return [cell.strip() for cell in DAY_CELL.findall(html)]

    def test_new_inspection_page_shows_the_day(self):
        """修前：這一頁沒把天數交給頂列，那一格是空的（畫面上只剩「DAY」）。"""
        self.assertEqual(self._day_cells(self.ctrl.portal_construction_inspection_new, self.project.id),
                         [str(EXPECTED_DAY)])

    def test_inspection_list_shows_the_same_day(self):
        """對照：同一個工程的自主檢查列表本來就有天數，兩頁要是同一個數字。"""
        self.assertEqual(self._day_cells(self.ctrl.portal_construction_inspections, self.project.id),
                         [str(EXPECTED_DAY)])
