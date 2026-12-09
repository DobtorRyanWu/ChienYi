# -*- coding: utf-8 -*-
"""手機上傳頁的「拍攝日期」要真的存進去（淞源 12-09）。

上傳頁一直有拍攝日期欄，JS 也有送 photo_date，但 create_from_portal 寫的是 shot_date——
那是從 shot_at 算出來的欄位（沒有 inverse），建好後被蓋回上傳當下的日期，填了等於沒填。
修前：test_past_date_is_kept 拿到的是今天；修後：是填的那一天。

以 website.tools.MockRequest 用現場人員身分跑真實的上傳路由（批次上傳時逐張呼叫的那一條）。
"""

from datetime import timedelta

import pytz

from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_photo.models.supervision_photo import SHOT_DATE_LOCAL_HOUR
from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.tests.dash_fixtures import (
    contractor_project_vals, contractor_user_vals, make_contractor)
from odoo.addons.construction_supervision_base.utils.local_date import LOCAL_TZ, local_today

FIELD = 'construction_supervision_base.group_portal_user'      # 現場人員
PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
# 測試用的「以前拍的」日期距今天幾天（不能是今天：今天走「上傳當下」那條）
PAST_DAYS = 19


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalPhotoUploadShotDate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ctrl = ConstructionPortal()
        cls.contractor = make_contractor(env, '拍攝日期測試營造')
        cls.project = env['project.project'].create({
            'name': '拍攝日期一般式工程', 'code': 'SD-GEN', 'project_type': 'general',
            'state': 'construction', 'company_id': env.company.id,
            **contractor_project_vals(cls.contractor)})
        cls.worker = env['res.users'].create({
            'name': 'sd_worker', 'login': 'sd_worker',
            'groups_id': [(6, 0, [env.ref(FIELD).id])],
            **contractor_user_vals(cls.contractor)})
        env['supervision.project.member'].create({
            'project_id': cls.project.id, 'user_id': cls.worker.id})

    def _upload(self, **post):
        """現場人員打一次上傳路由，回傳建出來的照片。"""
        self.env.flush_all()
        self.env.invalidate_all()
        with MockRequest(self.env(user=self.worker)):
            res = self.ctrl.portal_construction_photo_upload_ajax(
                project_id=self.project.id, photo_data=PNG_B64, filename='sd.png', **post)
        self.assertTrue(res.get('success'), res)
        self.env.invalidate_all()
        return self.env['supervision.photo'].browse(res['photo_id'])

    def test_past_date_is_kept(self):
        """填以前的日期 → 照片的拍攝日期是那一天（照片牆依這個分組）。"""
        day = local_today() - timedelta(days=PAST_DAYS)
        photo = self._upload(photo_date=str(day))
        self.assertEqual(photo.shot_date, day, '拍攝日期要是填的那一天，不是上傳當天')
        local_shot = pytz.utc.localize(photo.shot_at).astimezone(LOCAL_TZ)
        self.assertEqual((local_shot.date(), local_shot.hour), (day, SHOT_DATE_LOCAL_HOUR))

    def test_empty_or_bad_date_falls_back_to_today(self):
        """沒填（JS 送空字串）或格式不對 → 照原本存上傳當天，不會 500。"""
        for value in ('', 'abc'):
            photo = self._upload(photo_date=value)
            self.assertEqual(photo.shot_date, local_today(), repr(value))
