# -*- coding: utf-8 -*-
"""水位總覽（3.4.0）：警戒等級共用判定、距下一級警戒、抽水機台數、總覽一列、回看時段。

守的幾件事：

1. 等級判定只有一條規則：stored 的 level_state 與回看用的 _level_state_for 結果相同，
   而且與前端 JS 的 levelStateFor 跑同一份案例表（tests/data/level_state_cases.json）。
2. 「距下一級警戒」：壓線算越過，距離一定大於 0；沒設警戒或全部越過＝沒有下一級。
3. 總覽一列不含度數；斷線時水位、距警戒、抽水機運轉台數都是 None。
4. 回看時段依當地時間切、每格取最高值、沒資料的格子是 None（不補值）。
"""

import calendar
import re
import json
import os
from datetime import datetime, timedelta

from odoo import fields
from odoo.tests import common, tagged

from ..models import water_level_device as wld
from .common import site_vals

CASES_PATH = os.path.join(os.path.dirname(__file__), 'data', 'level_state_cases.json')
TOLERANCE = 1e-6
TZ_TAIPEI = 'Asia/Taipei'
LEVEL_FIELDS = {
    'lv3': 'level_3', 'lv2': 'level_2', 'lv1': 'level_1',
    'low3': 'low_level_3', 'low2': 'low_level_2', 'low1': 'low_level_1',
}


def load_cases():
    with open(CASES_PATH, encoding='utf-8') as fh:
        return json.load(fh)['cases']


@tagged('post_install', '-at_install', 'water_level_core')
class TestOverview(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env['water.level.site'].create(site_vals(cls.env, '測試場域（總覽）'))
        cls.device = cls.env['water.level.device'].create({
            'name': '測試站（總覽）',
            'site_id': cls.site.id,
            'device_uid': 'TEST-OVERVIEW-001',
            'offline_after_min': 30,
            'level_3': 11.1, 'level_2': 11.4, 'level_1': 11.7,
        })
        cls.other = cls.env['water.level.device'].create({
            'name': '測試站（總覽，第二台）',
            'site_id': cls.site.id,
            'device_uid': 'TEST-OVERVIEW-002',
        })

    def _reading(self, device, utc_ts, value):
        self.env['water.level.reading'].create(
            {'device_id': device.id, 'ts': utc_ts, 'value': value})

    def _set_live(self, value):
        self.device.write({'last_value': value, 'last_seen': fields.Datetime.now()})

    # ---------- 等級與距離：共用案例表 ----------

    def test_case_table_is_not_empty(self):
        """案例表讀不到或是空的要紅，不可以靜默通過。"""
        self.assertGreaterEqual(len(load_cases()), 10)

    def test_shared_cases(self):
        """與前端 JS 跑同一份案例表（node tests/js/check_overview_logic.mjs）。"""
        Device = self.env['water.level.device']
        for case in load_cases():
            with self.subTest(case=case['name']):
                vals = {'alert_direction': case['direction']}
                for key, fname in LEVEL_FIELDS.items():
                    vals[fname] = case['levels'].get(key) or 0.0
                device = Device.new(vals)
                self.assertEqual(device._level_state_for(case['value']), case['state'])
                line, margin = device._alert_margin_for(case['value'])
                self.assertEqual(line or None, case['margin_line'])
                self.assertAlmostEqual(margin, case['margin'], delta=TOLERANCE)

    def test_stored_state_uses_same_rule(self):
        """存起來的 level_state 就是 _level_state_for(last_value)：兩者不會各說各話。"""
        for value in (10.0, 11.1, 11.5, 12.0):
            with self.subTest(value=value):
                self._set_live(value)
                self.assertEqual(self.device.level_state, self.device._level_state_for(value))

    def test_margin_fields(self):
        self._set_live(10.54)
        self.assertEqual(self.device.alert_margin_line, 'lv3')
        self.assertAlmostEqual(self.device.alert_margin, 0.56, delta=TOLERANCE)
        self._set_live(12.0)
        self.assertFalse(self.device.alert_margin_line, '超過一級就沒有下一級')
        self.assertFalse(self.other.alert_margin_line, '沒設警戒就沒有下一級')

    # ---------- 抽水機台數 ----------

    def test_pump_counts(self):
        Pump = self.env['water.level.pump']
        self.assertEqual(self.device.pump_count, 0)
        for no, state in ((1, 'running'), (2, 'standby'), (3, 'fault')):
            Pump.create({'device_id': self.device.id, 'pump_no': no, 'name': '%s 號機' % no, 'state': state})
        self.assertEqual(
            (self.device.pump_count, self.device.pump_running_count, self.device.pump_fault_count), (3, 1, 1))

    # ---------- 總覽一列 ----------

    def test_row_online(self):
        self._set_live(10.54)
        self.env['water.level.pump'].create(
            {'device_id': self.device.id, 'pump_no': 1, 'name': '1 號機', 'state': 'running'})
        row = self.device._overview_row()
        self.assertEqual(row['state'], 'normal')
        self.assertAlmostEqual(row['value'], 10.54, delta=TOLERANCE)
        self.assertEqual(row['margin']['line'], 'lv3')
        self.assertEqual(row['pumps'], {'total': 1, 'running': 1, 'fault': 0})
        self.assertEqual(row['direction'], 'high')
        self.assertEqual(row['levels']['lv1'], 11.7)
        self.assertIsNone(row['levels']['low1'], '沒訂的線給 None，不給 0')

    def test_row_offline_hides_numbers(self):
        """斷線：水位、距警戒、抽水機運轉台數都不給，狀態蓋成 offline。"""
        self.device.write({'last_value': 10.54,
                           'last_seen': fields.Datetime.now() - timedelta(hours=3)})
        self.env['water.level.pump'].create(
            {'device_id': self.device.id, 'pump_no': 1, 'name': '1 號機', 'state': 'running'})
        row = self.device._overview_row()
        self.assertEqual(row['state'], 'offline')
        self.assertIsNone(row['value'])
        self.assertIsNone(row['margin'])
        self.assertEqual(row['pumps'], {'total': 1, 'running': None, 'fault': None})

    def test_row_has_no_degrees(self):
        """度數不外流：回報 87.3 度之後，總覽一列的任何地方都不能出現這個數字。"""
        self._set_live(10.54)
        self.device.update_health({'temperature_c': 87.3})
        row = self.device._overview_row()
        self.assertEqual(row['thermal']['state'], 'warm')
        self.assertNotIn('87.3', json.dumps(row))
        self.assertNotIn('temp', json.dumps(sorted(row)))

    def test_row_without_pumps(self):
        self._set_live(10.54)
        self.assertIsNone(self.device._overview_row()['pumps'])

    # ---------- 回看時段 ----------

    def test_timeline_hourly_max_and_gaps(self):
        """台灣時間 10:00～12:59 三格：第一格取最高、第二格沒資料是 None、第三格只有一筆。"""
        self._reading(self.device, datetime(2026, 11, 29, 2, 5), 10.5)    # 台灣 10:05
        self._reading(self.device, datetime(2026, 11, 29, 2, 45), 10.9)   # 台灣 10:45
        self._reading(self.device, datetime(2026, 11, 29, 4, 10), 10.6)   # 台灣 12:10
        result = (self.device | self.other)._overview_timeline(
            datetime(2026, 11, 29, 2, 0), datetime(2026, 11, 29, 4, 59),
            wld.TIMELINE_BUCKET_HOUR, TZ_TAIPEI)
        self.assertEqual(result['ticks'], ['11/29 10:00', '11/29 11:00', '11/29 12:00'])
        self.assertEqual([s['id'] for s in result['series']], [self.device.id, self.other.id])
        self.assertEqual(result['series'][0]['values'], [10.9, None, 10.6])
        self.assertEqual(result['series'][1]['values'], [None, None, None])
        # 每格的開始時間（UTC 毫秒）：台灣 10:00＝UTC 02:00
        self.assertEqual(result['epochs'][0], calendar.timegm((2026, 11, 29, 2, 0, 0)) * 1000)
        self.assertEqual(result['epochs'][1] - result['epochs'][0], 3600 * 1000)

    def test_timeline_day_cut_at_local_midnight(self):
        """台灣 23:30 與 00:30：UTC 是同一天，回看要分在兩天。"""
        self._reading(self.device, datetime(2026, 11, 20, 15, 30), 1.0)   # 台灣 11-20 23:30
        self._reading(self.device, datetime(2026, 11, 20, 16, 30), 3.0)   # 台灣 11-21 00:30
        result = self.device._overview_timeline(
            datetime(2026, 11, 19, 16, 0), datetime(2026, 11, 21, 15, 59),
            wld.TIMELINE_BUCKET_DAY, TZ_TAIPEI)
        self.assertEqual(result['ticks'], ['11/20', '11/21'])
        self.assertEqual(result['series'][0]['values'], [1.0, 3.0])

    def test_timeline_rejects_bad_bucket_and_too_many_ticks(self):
        start = datetime(2026, 1, 1)
        with self.assertRaises(ValueError):
            self.device._overview_timeline(start, start + timedelta(hours=1), 'minute', TZ_TAIPEI)
        with self.assertRaises(ValueError):
            self.device._overview_timeline(
                start, start + timedelta(hours=wld.TIMELINE_MAX_TICKS + 5), wld.TIMELINE_BUCKET_HOUR, TZ_TAIPEI)


@tagged('post_install', '-at_install', 'water_level_core')
class TestOverviewBackend(common.TransactionCase):
    """後台「水位總覽」（3.4.0）：選單分組、client action、畫面要讀的欄位都存在。"""

    def test_menu_groups(self):
        ref = lambda xmlid: self.env.ref('water_level_core.%s' % xmlid, raise_if_not_found=False)   # noqa: E731
        root = ref('menu_water_level_root')
        overview = ref('menu_water_level_overview')
        self.assertEqual(overview.parent_id, root)
        self.assertEqual(overview.action.tag, 'wl_overview')
        self.assertEqual(root.child_id.sorted('sequence')[:1], overview, '水位總覽要是第一個')
        self.assertFalse(ref('menu_water_level_device_status'), '「設備狀態總覽」選單已拿掉')
        expected = {
            'menu_water_level_device': 'menu_water_level_root',
            'menu_water_level_reading': 'menu_water_level_records',
            'menu_water_level_event': 'menu_water_level_records',
            'menu_water_level_site': 'menu_water_level_config',
            'menu_water_level_source': 'menu_water_level_config',
            'menu_water_level_alert_channel': 'menu_water_level_config',
            'menu_water_level_gap': 'menu_water_level_audit',
            'menu_water_level_integrity': 'menu_water_level_audit',
            'menu_water_level_alert_delivery': 'menu_water_level_audit',
        }
        for child, parent in expected.items():
            with self.subTest(menu=child):
                self.assertEqual(ref(child).parent_id, ref(parent))
        self.assertIn('kanban', ref('action_water_level_device').view_mode, '原本的狀態卡片併進監測站')

    def test_overview_page_fields_exist(self):
        """wl_overview.js 用 search_read 讀的欄位名打錯，整頁會開不起來——這裡逐一對模型。"""
        path = os.path.join(os.path.dirname(__file__), '..', 'static', 'src', 'overview', 'wl_overview.js')
        with open(path, encoding='utf-8') as fh:
            source = fh.read()
        match = re.search(r'const DEVICE_FIELDS = \[(.*?)\];', source, re.S)
        self.assertTrue(match, '找不到 DEVICE_FIELDS')
        names = re.findall(r'"([a-z_0-9]+)"', match.group(1))
        self.assertGreaterEqual(len(names), 20)
        Device = self.env['water.level.device']
        missing = [name for name in names if name not in Device._fields]
        self.assertFalse(missing, '模型沒有這些欄位：%s' % missing)
        self.assertNotIn('device_temp_c', names, '總覽頁不讀度數')
