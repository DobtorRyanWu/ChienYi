# -*- coding: utf-8 -*-
"""送審文件範本的「實際送審日」（代號 final_date）要給實際送審日期（review_date），不是審查日期。

2026-11-27 前給的是 final_review_date（舊系統 finalReviewDate＝審查日期；當時它在畫面上被誤標成「送審-實際日期」）。
"""
from datetime import date

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'dobtor_doc_editor_chienyi')
class TestReviewDocDates(TransactionCase):

    def test_final_date_token_is_actual_submit_date(self):
        project = self.env['project.project'].create({
            'name': '送審文件日期測試工程', 'code': 'RV-DOC-DATE', 'project_type': 'general', 'state': 'construction',
            'company_id': self.env.company.id})
        review = self.env['supervision.review.application'].create({
            'name': '送審文件日期測試', 'project_id': project.id,
            'expected_review_date': date(2026, 11, 2),
            'review_date': date(2026, 11, 4),            # 實際送審日期
            'final_review_date': date(2026, 11, 9),      # 審查日期
        })
        ctx = review._doc_render_context()
        self.assertEqual((ctx['expected_date'], ctx['final_date']), ('2026-11-02', '2026-11-04'))
