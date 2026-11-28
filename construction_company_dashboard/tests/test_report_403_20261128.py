# -*- coding: utf-8 -*-
"""C3（2026-11-28）：受限帳號請求範圍外單據的報表。

結論：查證後關掉。實打 /report/html/construction_payment.report_payment_estimate/<id>：範圍外單據已經是 403（不是 500），
範圍內 200。11-20 看到的 500 是 hr_holidays.report_holidayssummary——它的樣板要靠精靈傳資料，直接帶 docids 打，
連不受限的帳號也是 TypeError 500（'NoneType' object is not subscriptable），與權限無關。本檔把「範圍外 403」鎖住。
"""
from odoo import fields
from odoo.tests import tagged

from .test_role_accounts import TestRoleMailHttp

REPORT = 'construction_payment.report_payment_estimate'


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestReportDownloadDenied(TestRoleMailHttp):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.co_other = env['res.company'].create({'name': 'ROLE 報表 別家', 'company_type': 'supervision'})
        cls.co_other_ctr = env['res.company'].create({'name': 'ROLE 報表 別家營造', 'company_type': 'contractor'})
        cls.other_project = env['project.project'].create({
            'name': 'ROLE-RPT 別家工程', 'code': 'ROLE-RPT', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.co_other.id, 'contractor_company_ids': [(6, 0, cls.co_other_ctr.ids)]})
        cls.other_estimate = env['payment.estimate'].create({
            'project_id': cls.other_project.id, 'estimate_date': fields.Date.today(),
            'contractor_company_id': cls.co_other_ctr.id})

    def _status(self, user, estimate):
        self._login(user)
        return self.url_open(f'/report/html/{REPORT}/{estimate.id}').status_code

    def test_out_of_scope_report_is_403_in_scope_is_200(self):
        for user in (self.cb, self.sup):
            self.assertEqual(self._status(user, self.estimate), 200, f'{user.login}：範圍內的單據報表可看')
            self.assertEqual(self._status(user, self.other_estimate), 403, f'{user.login}：別家的單據報表要 403，不是 500')
