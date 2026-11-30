# -*- coding: utf-8 -*-
"""水位頁的設備溫度與水位控制（v2.41.0，內容由 water_level_core 3.3.0 提供）。

守三件事：
1. 沒設定的站，站台摘要的 thermal／control 都是 None，其餘欄位照舊——畫面與加這個功能之前一樣。
2. 有設定的站，摘要裡只有狀態區段與橫條位置，**沒有度數**（度數只給後台）。
3. 頁面模板留有這兩塊的容器，而且預設是收起來的（由前台 JS 依資料決定要不要打開）。
"""

import json

from lxml import etree

from odoo import fields
from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal

# 改這個功能之前站台摘要就有的欄位：一個都不能少（前台 JS 還在用）
LEGACY_KEYS = {'id', 'name', 'is_demo', 'seq', 'map_label', 'latitude', 'longitude',
               'value', 'state', 'last_seen', 'last_ts', 'last_ts_age_h', 'levels'}
REPORTED_TEMP_C = 88.8      # 落在預設門檻的「偏高」區段，數字本身好認


@tagged('post_install', '-at_install', 'construction_portal')
class TestWaterLevelStatusPayload(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ctrl = ConstructionPortal()
        cls.project = cls.env['project.project'].create({'name': '水位狀態測試工程'})
        cls.site = cls.env['water.level.site'].create({
            'name': '水位狀態測試場域',
            'site_type': 'project',
            'project_id': cls.project.id,
        })
        Device = cls.env['water.level.device']
        common_vals = {'site_id': cls.site.id, 'last_seen': fields.Datetime.now(), 'last_value': 10.5}
        cls.plain = Device.create(dict(common_vals, name='沒設定的站', device_uid='TEST-WL-STATUS-PLAIN'))
        cls.equipped = Device.create(dict(
            common_vals, name='有溫度與抽水機的站', device_uid='TEST-WL-STATUS-FULL',
            pump_start_level=10.9, pump_stop_level=10.5))
        cls.equipped.update_health({
            'temperature_c': REPORTED_TEMP_C,
            'pumps': [{'no': 1, 'state': 'running'}, {'no': 2, 'state': 'standby'}],
        })

    def _payload(self, device):
        with MockRequest(self.env):
            return self.ctrl._water_level_device_payload(device)

    def test_unconfigured_station_is_unchanged(self):
        payload = self._payload(self.plain)
        self.assertIsNone(payload['thermal'])
        self.assertIsNone(payload['control'])
        self.assertEqual(set(payload), LEGACY_KEYS | {'thermal', 'control'})

    def test_configured_station_has_status_without_degrees(self):
        payload = self._payload(self.equipped)
        self.assertEqual(payload['thermal']['state'], 'warm')
        self.assertEqual(set(payload['thermal']), {'state', 'pos'})
        self.assertEqual(payload['control']['mode'], 'drain')
        self.assertEqual(payload['control']['start'], 10.9)
        self.assertEqual(payload['control']['stop'], 10.5)
        self.assertEqual([pump['state'] for pump in payload['control']['pumps']],
                         ['running', 'standby'])
        self.assertNotIn(str(REPORTED_TEMP_C), json.dumps(payload),
                         '度數不可以出現在送給前台的資料裡')

    def test_page_template_has_hidden_slots(self):
        """兩塊的容器要在，而且預設 hidden——沒資料的站不會露出空白卡片。"""
        arch = self.env.ref('construction_portal.portal_construction_water_level').arch_db
        root = etree.fromstring(arch.encode('utf-8'))
        for node_id in ('wlThermal', 'wlControl', 'wlControlBody'):
            self.assertEqual(len(root.xpath("//*[@id='%s']" % node_id)), 1, '#%s 要恰好一個' % node_id)
        for node_id in ('wlThermal', 'wlControl'):
            node = root.xpath("//*[@id='%s']" % node_id)[0]
            self.assertTrue(node.get('hidden'), '#%s 預設要收起來' % node_id)
        self.assertTrue(root.xpath("//*[@id='wlApp']//*[@id='wlControl']"), '水位控制卡要在 #wlApp 裡，JS 才抓得到')
