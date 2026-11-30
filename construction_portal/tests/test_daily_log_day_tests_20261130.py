# -*- coding: utf-8 -*-
"""手機施工日誌頁：當天（抽樣日期）的檢試驗紀錄跟自主檢查一起列出來（淞源 m1126-14）。

真實前台帳號跑真實路由；前台帳號只讀得到自己參與工程的檢試驗，別人的工程讀不到。
"""
from odoo import fields
from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.tests.dash_fixtures import (
    contractor_project_vals, contractor_user_vals, make_contractor)

FIELD = 'construction_supervision_base.group_portal_user'
TEST_RECORD = 'supervision.test.record'


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalDailyLogDayTests(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        if TEST_RECORD not in env:
            return
        cls.ctrl = ConstructionPortal()
        cls.contractor = make_contractor(env, '日誌帶入檢試驗測試營造')

        def project(code):
            return env['project.project'].create({
                'name': code, 'code': code, 'project_type': 'general', 'state': 'construction',
                'company_id': env.company.id, **contractor_project_vals(cls.contractor)})
        cls.project = project('PM-DAYTEST')
        cls.other_project = project('PM-DAYTEST2')
        cls.worker = env['res.users'].create({
            'name': 'daytest_worker', 'login': 'daytest_worker',
            'groups_id': [(6, 0, [env.ref(FIELD).id])],
            **contractor_user_vals(cls.contractor)})
        env['supervision.project.member'].create({
            'project_id': cls.project.id, 'user_id': cls.worker.id})
        cls.employee = env['hr.employee'].search([('user_id', '=', cls.worker.id)], limit=1) \
            or env['hr.employee'].create({
                'name': 'daytest_worker_emp', 'company_id': env.company.id, 'user_id': cls.worker.id})
        cls.today = fields.Date.today()
        cls.log = env['daily.log.sheet'].create({
            'supervision_project_id': cls.project.id, 'company_id': env.company.id,
            'employee_id': cls.employee.id, 'log_date': cls.today})
        cls.standards = {
            p: env['supervision.test.standard'].create({
                'name': '混凝土抗壓強度', 'material': '預拌混凝土', 'project_id': p.id})
            for p in (cls.project, cls.other_project)}

    def setUp(self):
        super().setUp()
        if TEST_RECORD not in self.env:
            self.skipTest('construction_test 沒裝')

    def _record(self, project):
        return self.env[TEST_RECORD].create({
            'project_id': project.id, 'standard_id': self.standards[project].id,
            'sample_date': self.today, 'result': 'pass'})

    def _drive(self, method, *args):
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
            self.assertIn('tpl', seen, '路由沒有 render（被導走了）')
            html = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
        return seen['vals'], html.decode() if isinstance(html, bytes) else html

    def test_detail_lists_own_project_test_record_only(self):
        mine = self._record(self.project)
        theirs = self._record(self.other_project)
        values, html = self._drive(
            self.ctrl.portal_construction_daily_log_detail, self.project.id, self.log.id)
        self.assertEqual([r['id'] for r in values['day_inspections']], [mine.id])
        self.assertIn('本日自主檢查與檢試驗', html)
        self.assertIn('/construction/%s/test/%s"' % (self.project.id, mine.id), html)
        self.assertNotIn('/test/%s"' % theirs.id, html)
        self.assertIn('混凝土抗壓強度', html)

    def test_worker_cannot_read_other_project_test_record(self):
        theirs = self._record(self.other_project)
        visible = self.env[TEST_RECORD].with_user(self.worker).search([('id', '=', theirs.id)])
        self.assertFalse(visible, '前提：前台帳號讀不到別人工程的檢試驗')
        rows = self.env['self.inspection.daily.summary'].with_user(self.worker)._test_rows(
            self.other_project, self.today)
        self.assertEqual(rows, [])

    def test_edit_form_count_includes_test_record(self):
        self._record(self.project)
        values, html = self._drive(
            self.ctrl.portal_construction_daily_log_edit, self.project.id, self.log.id)
        self.assertEqual(values['day_inspection_count'], 1)
        self.assertIn('目前 1 筆', html)
