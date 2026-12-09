# -*- coding: utf-8 -*-
"""後台「批次上傳照片」可以填拍攝日期（淞源 12-09）。

sy_boss 用批次上傳補傳以前拍的照片（LINE 轉存，沒有 EXIF 拍攝時間），
原本精靈沒有日期欄、程式固定寫上傳當下，拍攝日期全部變成上傳那天。
修前：精靈沒有 shot_date 欄位，下面建精靈就失敗；修後：照片存成填的那一天。
"""

from datetime import datetime, time, timedelta

import pytz

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_photo.models.supervision_photo import SHOT_DATE_LOCAL_HOUR
from odoo.addons.construction_supervision_base.utils.local_date import LOCAL_TZ, local_today

# 測試用的「以前拍的」日期距今天幾天（不能是今天：今天走「上傳當下」那條）
PAST_DAYS = 19
# 「上傳當下」允許的誤差（秒）：測試前後各取一次現在
NOW_TOLERANCE_SECONDS = 60


@tagged('post_install', '-at_install', 'construction_photo')
class TestUploadWizardShotDate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({
            'name': '批次上傳拍攝日期', 'code': 'UP-SD', 'company_id': cls.env.company.id})

    def _upload(self, **wizard_vals):
        """從照片管理開精靈（沒有來源記錄）上傳一張，回傳建出來的照片。"""
        att = self.env['ir.attachment'].create({
            'name': 'shot_date.jpg', 'raw': b'x', 'mimetype': 'image/jpeg',
            'res_model': 'supervision.photo.upload.wizard', 'res_id': 0})
        wizard = self.env['supervision.photo.upload.wizard'].create({
            'project_id': self.project.id,
            'attachment_ids': [(6, 0, att.ids)],
            **wizard_vals})
        wizard.action_upload()
        self.env.flush_all()
        photo = self.env['supervision.photo'].search([('attachment_id', '=', att.id)])
        self.assertEqual(len(photo), 1, '一個檔案要建出一張照片')
        return wizard, photo

    def test_past_date_is_kept(self):
        """填以前的日期 → 照片的拍攝日期就是那一天（台灣時間中午）。"""
        day = local_today() - timedelta(days=PAST_DAYS)
        _wizard, photo = self._upload(shot_date=day)
        self.assertEqual(photo.shot_date, day, '拍攝日期要是填的那一天，不是上傳當天')
        local_shot = pytz.utc.localize(photo.shot_at).astimezone(LOCAL_TZ)
        self.assertEqual(local_shot.date(), day)
        self.assertEqual(local_shot.hour, SHOT_DATE_LOCAL_HOUR)

    def test_default_today_keeps_upload_time(self):
        """沒改日期（預設今天）→ 與原本相同，存上傳當下的時刻。"""
        before = fields.Datetime.now() - timedelta(seconds=NOW_TOLERANCE_SECONDS)
        wizard, photo = self._upload()
        after = fields.Datetime.now() + timedelta(seconds=NOW_TOLERANCE_SECONDS)
        self.assertEqual(wizard.shot_date, local_today(), '日期預設台灣的今天')
        self.assertEqual(photo.shot_date, local_today())
        self.assertTrue(before <= photo.shot_at <= after,
                        '預設今天時要存上傳當下：%s 不在 %s～%s' % (photo.shot_at, before, after))

    def test_helper_rejects_empty_and_bad_values(self):
        """空值、格式不對、不存在的日期 → None（呼叫端退回上傳當下），不丟例外。"""
        Photo = self.env['supervision.photo']
        for value in (None, False, '', 'abc', '2026-02-30'):
            self.assertIsNone(Photo._shot_at_from_local_date(value), repr(value))
        day = local_today() - timedelta(days=PAST_DAYS)
        expected = LOCAL_TZ.localize(datetime.combine(day, time(SHOT_DATE_LOCAL_HOUR)))
        self.assertEqual(Photo._shot_at_from_local_date(str(day)),
                         expected.astimezone(pytz.utc).replace(tzinfo=None),
                         '字串日期（手機上傳頁送來的）與 date 結果相同')
