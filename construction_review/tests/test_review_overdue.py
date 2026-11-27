# -*- coding: utf-8 -*-
"""材料設備送審的「已逾期」（淞源 2026-11-26：每份文件什麼時候要送、實際什麼時候送、有沒有逾期，查核會檢查）。

預定日、實際日、延遲天數原本就有；缺的是「預定日已過、還沒送」這種逾期判斷（延遲天數要兩個日期都填才算得出來）。
* 已逾期＝有送審預定日期、預定日期在今天以前、還沒填送審實際日期、狀態還是編輯中。
* 逾期天數＝今天－預定日期；沒逾期是 0。
* 不儲存（每次讀都以今天算），所以要有 search 才能篩選。

送審實際日期是 review_date（舊系統 reviewDate）；final_review_date（舊系統 finalReviewDate）是審查日期。
2026-11-27 前這兩個欄位的標籤是對調的，逾期與延遲天數也跟著看了 final_review_date：舊系統轉進來的資料
「送了還沒審」被當成還沒送、「審過但沒填實際送審日」被當成已送。test_date_fields_follow_old_system 鎖住對應。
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
        # 已送、還沒審：有實際送審日期、沒有審查日期 → 不是逾期（修前看審查日期，會被當成還沒送）
        submitted = self._review('已送', expected_review_date=date(2026, 11, 2), review_date=date(2026, 11, 4))
        no_plan = self._review('沒填預定日')
        finished = self._review('已完成但沒填實際日', expected_review_date=date(2026, 11, 2))
        finished.action_done()
        # 有審查日期、沒填實際送審日期（舊資料常見）→ 照「還沒填實際送審日期」算逾期（修前被當成已送）
        reviewed_only = self._review('只填審查日期', expected_review_date=date(2026, 11, 2),
                                     final_review_date=date(2026, 11, 4))
        records = late | due_today | future | submitted | no_plan | finished | reviewed_only
        self.assertEqual(records.mapped('is_overdue'), [True, False, False, False, False, False, True])
        self.assertEqual(records.mapped('overdue_days'), [3, 0, 0, 0, 0, 0, 3])
        # 延遲天數＝實際送審日期－預定日期，和逾期天數是兩回事；只填審查日期的算不出來（0）
        self.assertEqual(submitted.review_delay_days, 2)
        self.assertEqual(reviewed_only.review_delay_days, 0)

    @freeze_time(FROZEN_NOW)
    def test_overdue_search(self):
        late = self._review('篩選：逾期', expected_review_date=date(2026, 11, 2))
        future = self._review('篩選：還沒到', expected_review_date=date(2026, 11, 20))
        submitted = self._review('篩選：已送', expected_review_date=date(2026, 11, 2),
                                 review_date=date(2026, 11, 3))
        no_plan = self._review('篩選：沒填預定日')
        reviewed_only = self._review('篩選：只填審查日期', expected_review_date=date(2026, 11, 2),
                                     final_review_date=date(2026, 11, 3))
        mine = [('id', 'in', (late | future | submitted | no_plan | reviewed_only).ids)]
        self.assertEqual(self.Review.search(mine + [('is_overdue', '=', True)]), late | reviewed_only)
        self.assertEqual(self.Review.search(mine + [('is_overdue', '!=', False)]), late | reviewed_only)
        self.assertEqual(self.Review.search(mine + [('is_overdue', '=', False)]), future | submitted | no_plan)
        with self.assertRaises(UserError):
            self.Review.search([('is_overdue', '>', 0)])

    def test_date_fields_follow_old_system(self):
        """兩個日期欄位的意思以舊系統為準：review_date＝實際送審日期、final_review_date＝審查日期。

        舊資料照欄位名搬進來、管制表樣板也照這個意思印（reviewDate 印在「實際送審日期」欄、
        finalReviewDate 印在「審查日期」欄），所以畫面上的標籤不可以反過來標（2026-01～11-27 是反的）。
        """
        fields_info = self.Review.fields_get(['review_date', 'final_review_date'], ['string'])
        self.assertEqual(
            (fields_info['review_date']['string'], fields_info['final_review_date']['string']),
            ('送審-實際日期', '審查日期'))

