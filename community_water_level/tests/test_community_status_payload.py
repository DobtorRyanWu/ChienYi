# -*- coding: utf-8 -*-
"""社區水情頁：選定那個池的設備溫度與水位控制（4.1.0，內容由 water_level_core 3.3.0 提供）。

守三件事：
1. 池的摘要取「代表設備」的溫度狀態與水位控制；沒裝表、或設備沒設定的池，兩塊都是 None（前台不畫）。
2. 摘要裡**沒有度數**——管委會看得到的是正常／偏高／過熱。
3. 原本就有的欄位一個都不少。
"""

import json
from datetime import timedelta

from odoo import fields
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged

from ..controllers.portal_community_water import CommunityWaterPortal

# 改這個功能之前池摘要就有的欄位（核心前台 JS 還在用）
LEGACY_KEYS = {'id', 'name', 'usage', 'has_device', 'status', 'fill_rate', 'volume', 'capacity', 'level',
               'low_pct', 'high_pct', 'last_seen', 'last_ts', 'last_ts_age_h', 'latitude', 'longitude'}
REPORTED_TEMP_C = 91.3      # 落在預設門檻的「過熱」區段，數字本身好認


@tagged('post_install', '-at_install')
class TestCommunityStatusPayload(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        owner = cls.env['res.partner'].create({'name': '測試管委會（溫度與水位控制）'})
        cls.site = cls.env['water.level.site'].create({
            'name': '狀態測試社區', 'site_type': 'community', 'owner_partner_id': owner.id})
        Tank = cls.env['water.level.tank']
        tank_vals = {'site_id': cls.site.id, 'bottom_elevation': 0.0, 'full_elevation': 3.0,
                     'effective_volume_m3': 30.0}
        cls.tank_full = Tank.create(dict(tank_vals, name='有抽水機的池'))
        cls.tank_plain = Tank.create(dict(tank_vals, name='沒設定的池'))
        cls.tank_empty = Tank.create(dict(tank_vals, name='沒裝表的池'))
        Device = cls.env['water.level.device']
        now = fields.Datetime.now()
        cls.device_full = Device.create({
            'name': '有抽水機的池 水位計', 'device_uid': 'CW-STATUS-FULL', 'site_id': cls.site.id,
            'tank_id': cls.tank_full.id, 'last_seen': now, 'last_value': 1.8,
            'pump_start_level': 1.2, 'pump_stop_level': 2.6})
        cls.device_full.update_health({
            'temperature_c': REPORTED_TEMP_C,
            'pumps': [{'no': 1, 'state': 'running'}, {'no': 2, 'state': 'standby'}]})
        Device.create({
            'name': '沒設定的池 水位計', 'device_uid': 'CW-STATUS-PLAIN', 'site_id': cls.site.id,
            'tank_id': cls.tank_plain.id, 'last_seen': now, 'last_value': 1.5})
        cls.portal = CommunityWaterPortal()

    def test_tank_with_pumps_and_temperature(self):
        payload = self.portal._community_tank_payload(self.tank_full)
        self.assertEqual(payload['thermal'], {'state': 'hot', 'pos': self.device_full.thermal_gauge_pos})
        control = payload['control']
        self.assertEqual((control['start'], control['stop'], control['mode']), (1.2, 2.6, 'fill'))
        self.assertEqual([pump['state'] for pump in control['pumps']], ['running', 'standby'])
        self.assertNotIn(str(REPORTED_TEMP_C), json.dumps(payload), '度數不可以出現在送給前台的資料裡')
        self.assertEqual(set(payload), LEGACY_KEYS | {'thermal', 'control', 'pumps'})
        self.assertEqual(payload['pumps'], {'total': 2, 'running': 1, 'fault': 0})

    def test_unconfigured_and_unmetered_tanks_show_nothing(self):
        for tank in (self.tank_plain, self.tank_empty):
            with self.subTest(tank=tank.name):
                payload = self.portal._community_tank_payload(tank)
                self.assertIsNone(payload['thermal'])
                self.assertIsNone(payload['control'])
                self.assertEqual(set(payload), LEGACY_KEYS | {'thermal', 'control', 'pumps'})
                self.assertIsNone(payload['pumps'], '沒有抽水機（或沒裝表）的池不給抽水機欄')


@tagged('post_install', '-at_install')
class TestCommunityTimeline(HttpCase):
    """總覽回看（4.2.0）：只有這個社區的成員拿得到；池的儲水率與「現在」用同一條換算；沒裝表的池不在 series 裡。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        owner = cls.env['res.partner'].create({'name': '測試管委會（回看）'})
        cls.member = new_test_user(cls.env, login='cw_timeline_member', groups='base.group_portal')
        cls.outsider = new_test_user(cls.env, login='cw_timeline_outsider', groups='base.group_portal')
        cls.site = cls.env['water.level.site'].create({
            'name': '回看測試社區', 'site_type': 'community', 'owner_partner_id': owner.id,
            'member_user_ids': [(6, 0, cls.member.ids)]})
        Tank = cls.env['water.level.tank']
        tank_vals = {'site_id': cls.site.id, 'bottom_elevation': 0.0, 'full_elevation': 3.0,
                     'effective_volume_m3': 30.0}
        cls.tank = Tank.create(dict(tank_vals, name='有裝表的池'))
        cls.tank_empty = Tank.create(dict(tank_vals, name='沒裝表的池'))
        cls.device = cls.env['water.level.device'].create({
            'name': '回看測試水位計', 'device_uid': 'CW-TIMELINE-1', 'site_id': cls.site.id,
            'tank_id': cls.tank.id, 'last_seen': fields.Datetime.now(), 'last_value': 1.5})
        # 一小時前一筆 1.5 m（直壁池 0～3 m ＝ 50%）
        cls.env['water.level.reading'].create({
            'device_id': cls.device.id, 'ts': fields.Datetime.now() - timedelta(minutes=50), 'value': 1.5})

    def _timeline(self, user):
        # 真的打 HTTP（社區站沒裝 website，不用 MockRequest）；new_test_user 的密碼就是登入名
        self.authenticate(user.login, user.login)
        return self.make_jsonrpc_request('/community/%s/water/timeline' % self.site.id, {'hours': 24})

    def test_outsider_denied(self):
        self.assertEqual(self._timeline(self.outsider), {'error': 'Access denied'})

    def test_member_gets_fill_rate_series(self):
        res = self._timeline(self.member)
        self.assertEqual(res['bucket'], 'hour')
        self.assertEqual([s['id'] for s in res['series']], [self.tank.id], '只有裝表的池、只有這個社區的池')
        values = [v for v in res['series'][0]['values'] if v is not None]
        self.assertEqual(len(values), 1)
        self.assertAlmostEqual(values[0], 50.0, places=6)
