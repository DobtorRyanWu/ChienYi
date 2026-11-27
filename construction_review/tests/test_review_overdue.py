# -*- coding: utf-8 -*-
"""材料設備送審的「已逾期」（淞源 2026-11-26：每份文件什麼時候要送、實際什麼時候送、有沒有逾期，查核會檢查）。

預定日、實際日、延遲天數原本就有；缺的是「預定日已過、還沒送」這種逾期判斷（延遲天數要兩個日期都填才算得出來）。
* 已逾期＝有送審預定日期、預定日期在今天以前、還沒填送審實際日期、狀態還是編輯中。
* 逾期天數＝今天－預定日期；沒逾期是 0。
* 不儲存（每次讀都以今天算），所以要有 search 才能篩選。
"""
from datetime import date

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

FROZEN_NOW = '2026-11-05 04:00:00'       # UTC；台灣 2026-11-05 12:00


@tagged('post_install', '-at_install', 'construction_review')
class TestReviewOverdue(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Review = cls.env['supervision.review.application']
        cls.project = cls.env['project.project'].create({
            'name': '送審逾期測試工程', 'code': 'RV-OVERDUE', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.env.company.id})

    def _review(self, name, **vals):
        return self.Review.create(dict({'name': '逾期測試 %s' % name, 'project_id': self.project.id}, **vals))

    @freeze_time(FROZEN_NOW)
    def test_overdue_flag_and_days(self):
        late = self._review('預定已過還沒送', expected_review_date=date(2026, 11, 2))
        due_today = self._review('今天到期', expected_review_date=date(2026, 11, 5))
        future = self._review('還沒到', expected_review_date=date(2026, 11, 20))
        submitted = self._review('已送', expected_review_date=date(2026, 11, 2), final_review_date=date(2026, 11, 4))
        no_plan = self._review('沒填預定日')
        finished = self._review('已完成但沒填實際日', expected_review_date=date(2026, 11, 2))
        finished.action_done()
        records = late | due_today | future | submitted | no_plan | finished
        self.assertEqual(records.mapped('is_overdue'), [True, False, False, False, False, False])
        self.assertEqual(records.mapped('overdue_days'), [3, 0, 0, 0, 0, 0])
        # 已送的那一筆照舊算延遲天數（實際－預定），和逾期天數是兩回事
        self.assertEqual(submitted.review_delay_days, 2)

    @freeze_time(FROZEN_NOW)
    def test_overdue_search(self):
        late = self._review('篩選：逾期', expected_review_date=date(2026, 11, 2))
        future = self._review('篩選：還沒到', expected_review_date=date(2026, 11, 20))
        submitted = self._review('篩選：已送', expected_review_date=date(2026, 11, 2),
                                 final_review_date=date(2026, 11, 3))
        no_plan = self._review('篩選：沒填預定日')
        mine = [('id', 'in', (late | future | submitted | no_plan).ids)]
        self.assertEqual(self.Review.search(mine + [('is_overdue', '=', True)]), late)
        self.assertEqual(self.Review.search(mine + [('is_overdue', '!=', False)]), late)
        self.assertEqual(self.Review.search(mine + [('is_overdue', '=', False)]), future | submitted | no_plan)
        with self.assertRaises(UserError):
            self.Review.search([('is_overdue', '>', 0)])
