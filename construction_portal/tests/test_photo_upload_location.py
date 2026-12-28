# -*- coding: utf-8 -*-
"""手機上傳照片的位置（淞源 2026-12-28）。

每張各讀各的 EXIF；檔案沒有位置時用前端送來的手機位置；都沒有才沿用工程座標。
"""

import base64
from io import BytesIO

from PIL import Image

from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.tests.dash_fixtures import (
    contractor_project_vals, contractor_user_vals, make_contractor)

FIELD = 'construction_supervision_base.group_portal_user'      # 現場人員
GPS_IFD = 0x8825


def _jpeg(lat_dms=None, lng_dms=None):
    """產生一張小 JPEG；有給度分秒就寫進 EXIF GPS（北緯、東經）。"""
    exif = Image.Exif()
    if lat_dms:
        exif[GPS_IFD] = {1: 'N', 2: lat_dms, 3: 'E', 4: lng_dms}
    buf = BytesIO()
    Image.new('RGB', (8, 8), 'green').save(buf, 'JPEG', exif=exif)
    return base64.b64encode(buf.getvalue()).decode()


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalPhotoUploadLocation(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ctrl = ConstructionPortal()
        cls.contractor = make_contractor(env, '照片位置測試營造')
        cls.project = env['project.project'].create({
            'name': '照片位置一般式工程', 'code': 'GEO-GEN', 'project_type': 'general',
            'state': 'construction', 'company_id': env.company.id,
            **contractor_project_vals(cls.contractor)})
        cls.worker = env['res.users'].create({
            'name': 'geo_worker', 'login': 'geo_worker',
            'groups_id': [(6, 0, [env.ref(FIELD).id])],
            **contractor_user_vals(cls.contractor)})
        env['supervision.project.member'].create({
            'project_id': cls.project.id, 'user_id': cls.worker.id})

    def _upload(self, data, latitude='', longitude=''):
        """現場人員打一次上傳路由（JS 沒座標時送空字串），回傳建出來的照片。"""
        self.env.flush_all()
        self.env.invalidate_all()
        with MockRequest(self.env(user=self.worker)):
            res = self.ctrl.portal_construction_photo_upload_ajax(
                project_id=self.project.id, photo_data=data, filename='geo.jpg',
                latitude=latitude, longitude=longitude)
        self.assertTrue(res.get('success'), res)
        self.env.invalidate_all()
        return self.env['supervision.photo'].browse(res['photo_id'])

    def _assert_geo(self, photo, lat, lng, source):
        self.assertAlmostEqual(photo.latitude, lat, places=5)
        self.assertAlmostEqual(photo.longitude, lng, places=5)
        self.assertEqual(photo.gps_source, source)

    def test_each_photo_keeps_its_own_exif(self):
        first = self._upload(_jpeg((25.0, 6.0, 0.0), (121.0, 24.0, 0.0)))
        second = self._upload(_jpeg((25.0, 9.0, 0.0), (121.0, 30.0, 0.0)))
        self._assert_geo(first, 25.1, 121.4, 'exif')
        self._assert_geo(second, 25.15, 121.5, 'exif')

    def test_device_position_used_when_no_exif(self):
        self._assert_geo(self._upload(_jpeg(), '25.123456', '121.456789'),
                         25.123456, 121.456789, 'input')

    def test_no_position_falls_back_to_project(self):
        self.project.write({'latitude': 0.0, 'longitude': 0.0})
        self.assertFalse(self._upload(_jpeg()).gps_source, '工程也沒座標就留空，不亂猜')
        self.project.write({'latitude': 25.2, 'longitude': 121.45})
        self._assert_geo(self._upload(_jpeg()), 25.2, 121.45, 'inherit')
