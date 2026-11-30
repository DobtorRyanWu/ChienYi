# -*- coding: utf-8 -*-
"""設備溫度（散熱狀況）與水位控制（啟停水位、抽水機組）——3.3.0。

這組測試守的幾件事：

1. 溫度狀態只跟「回報的溫度」與三個門檻有關；沒回報過就是「未回報」，不是「正常」。
2. **度數不外流**：前台摘要（_frontend_status_payload）裡沒有度數，前台帳號用 ORM 也讀不到度數欄位。
3. 沒設定的站，前台摘要兩塊都是 None——畫面與加這個功能之前一樣。
4. 斷線時溫度與抽水機一律「未回報」，不給一個看起來正常的狀態。
5. 設備回報的壞資料（不是數字的溫度、亂寫的抽水機狀態）不寫入，也不讓整批失敗。
"""

import json
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import common, tagged
from odoo.tools import mute_logger

from ..models import demo_synth
from ..models import water_level_device as wld
from .common import site_vals

DEVICE_LOGGER = 'odoo.addons.water_level_core.models.water_level_device'


class DeviceStatusCase(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env['water.level.site'].create(site_vals(cls.env, '測試場域（溫度與水位控制）'))
        cls.device = cls.env['water.level.device'].create({
            'name': '測試站（溫度與水位控制）',
            'site_id': cls.site.id,
            'device_uid': 'TEST-STATUS-001',
            'offline_after_min': 30,
        })

    def _online(self, device=None):
        """讓設備算「在線」：最後上報＝現在。"""
        (device or self.device).write({'last_seen': fields.Datetime.now()})

    def _report_temp(self, temp, device=None):
        (device or self.device).update_health({'temperature_c': temp})


@tagged('post_install', '-at_install', 'water_level_core')
class TestDeviceThermal(DeviceStatusCase):

    def test_unknown_until_reported(self):
        """沒回報過溫度＝未回報（度數欄位預設是 0，不能把 0 度當成「正常」）。"""
        self.assertEqual(self.device.thermal_state, 'unknown')
        self.assertFalse(self.device.temp_reported_at)

    def test_state_boundaries(self):
        """門檻本身算進較重的那一級：85 偏高、90 過熱、95 危險（預設門檻）。"""
        cases = [
            (wld.DEFAULT_TEMP_WARN_C - 0.1, 'normal'),
            (wld.DEFAULT_TEMP_WARN_C, 'warm'),
            (wld.DEFAULT_TEMP_HOT_C - 0.1, 'warm'),
            (wld.DEFAULT_TEMP_HOT_C, 'hot'),
            (wld.DEFAULT_TEMP_CRITICAL_C - 0.1, 'hot'),
            (wld.DEFAULT_TEMP_CRITICAL_C, 'critical'),
        ]
        for temp, expected in cases:
            with self.subTest(temp=temp):
                self._report_temp(temp)
                self.assertEqual(self.device.thermal_state, expected)

    def test_state_follows_device_thresholds(self):
        """門檻每台可改，改了狀態要跟著重算。"""
        self._report_temp(70.0)
        self.assertEqual(self.device.thermal_state, 'normal')
        self.device.write({'temp_warn_c': 60.0, 'temp_hot_c': 65.0, 'temp_critical_c': 80.0})
        self.assertEqual(self.device.thermal_state, 'hot')

    def test_gauge_position_is_coarse(self):
        """橫條位置只有幾個固定值，正常區段不會跑進偏高那一段，也不能反推度數。"""
        allowed_normal = set(range(0, wld.THERMAL_GAUGE_NORMAL_MAX + 1, wld.THERMAL_GAUGE_STEP))
        seen = set()
        temp = wld.THERMAL_GAUGE_COLD_C - 5
        while temp < wld.DEFAULT_TEMP_WARN_C:
            self._report_temp(temp)
            self.assertEqual(self.device.thermal_state, 'normal')
            self.assertIn(self.device.thermal_gauge_pos, allowed_normal)
            seen.add(self.device.thermal_gauge_pos)
            temp += 0.5
        self.assertEqual(seen, allowed_normal, '正常區段的每一格都要走得到，兩端也是')
        for temp, state in [(86.0, 'warm'), (91.0, 'hot'), (99.0, 'critical')]:
            self._report_temp(temp)
            self.assertEqual(self.device.thermal_gauge_pos, wld.THERMAL_GAUGE_POS[state])

    def test_bad_temperature_is_ignored(self):
        """不是數字、NaN、離譜的值都不寫入，原本的值留著。"""
        self._report_temp(55.0)
        reported_at = self.device.temp_reported_at
        for bad in ('55', True, None, float('nan'), float('inf'), 9999, -100):
            with self.subTest(bad=bad), mute_logger(DEVICE_LOGGER):
                self._report_temp(bad)
                self.assertEqual(self.device.device_temp_c, 55.0)
                self.assertEqual(self.device.temp_reported_at, reported_at)

    def test_health_without_temperature_keeps_it(self):
        """健康回報沒帶溫度時不要用 0 蓋掉既有的值（update_health 的既有約定）。"""
        self._report_temp(61.5)
        self.device.update_health({'battery_percent': 80.0})
        self.assertEqual(self.device.device_temp_c, 61.5)
        self.assertEqual(self.device.thermal_state, 'normal')

    def test_threshold_order_constraint(self):
        with self.assertRaises(ValidationError):
            self.device.write({'temp_warn_c': 90.0, 'temp_hot_c': 85.0})
        with self.assertRaises(ValidationError):
            self.device.write({'temp_warn_c': 0.0})

    def test_degrees_not_readable_by_portal(self):
        """度數與門檻只給內部使用者：前台帳號讀這幾個欄位要被拒，狀態與橫條位置可以讀。"""
        portal = self.env['res.users'].create({
            'name': 'wl_status_portal', 'login': 'wl_status_portal',
            'groups_id': [(6, 0, [self.env.ref('base.group_portal').id])]})
        Device = self.env['water.level.device'].with_user(portal)
        for name in ('device_temp_c', 'temp_warn_c', 'temp_hot_c', 'temp_critical_c', 'pump_ids'):
            with self.subTest(field=name):
                with self.assertRaises(AccessError):
                    Device.check_field_access_rights('read', [name])
                self.assertNotIn(name, Device.check_field_access_rights('read', None))
        self.assertEqual(
            Device.check_field_access_rights('read', ['thermal_state', 'thermal_gauge_pos']),
            ['thermal_state', 'thermal_gauge_pos'])
        internal = self.env['res.users'].create({
            'name': 'wl_status_internal', 'login': 'wl_status_internal',
            'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        self._report_temp(66.6)
        self.assertEqual(self.device.with_user(internal).device_temp_c, 66.6)


@tagged('post_install', '-at_install', 'water_level_core')
class TestPumpControl(DeviceStatusCase):

    def test_levels_must_come_together(self):
        with self.assertRaises(ValidationError):
            self.device.write({'pump_start_level': 2.0})
        with self.assertRaises(ValidationError):
            self.device.write({'pump_start_level': 2.0, 'pump_stop_level': 2.0})

    def test_control_mode_from_levels(self):
        self.assertFalse(self.device.pump_control_mode)
        self.device.write({'pump_start_level': 2.0, 'pump_stop_level': 1.0})
        self.assertEqual(self.device.pump_control_mode, 'drain')
        self.device.write({'pump_start_level': 1.0, 'pump_stop_level': 2.0})
        self.assertEqual(self.device.pump_control_mode, 'fill')
        self.device.write({'pump_start_level': 0.0, 'pump_stop_level': 0.0})
        self.assertFalse(self.device.pump_control_mode)

    def test_step_pump_demand(self):
        """啟停磁滯：兩條線中間維持前一刻的狀態。"""
        step = demo_synth.step_pump_demand
        # 排水：啟動 2.0、停止 1.0
        self.assertTrue(step(False, 2.0, 2.0, 1.0))
        self.assertTrue(step(True, 1.5, 2.0, 1.0))
        self.assertFalse(step(False, 1.5, 2.0, 1.0))
        self.assertFalse(step(True, 1.0, 2.0, 1.0))
        # 補水：啟動 1.0、停止 2.0
        self.assertTrue(step(False, 1.0, 1.0, 2.0))
        self.assertTrue(step(True, 1.5, 1.0, 2.0))
        self.assertFalse(step(False, 1.5, 1.0, 2.0))
        self.assertFalse(step(True, 2.0, 1.0, 2.0))

    def test_pumps_created_and_updated_from_report(self):
        self.device.update_health({'pumps': [{'no': 1, 'state': 'running'},
                                             {'no': 2, 'state': 'standby'}]})
        pumps = self.device.pump_ids.sorted('pump_no')
        self.assertEqual(pumps.mapped('pump_no'), [1, 2])
        self.assertEqual(pumps.mapped('state'), ['running', 'standby'])
        self.assertTrue(all(pumps.mapped('state_since')))
        self.assertEqual(self.device.pump_summary, '運轉 1／2 台')

        # 狀態沒變就不動「狀態起始時間」——它才會是真的切換時間
        earlier = fields.Datetime.now() - timedelta(hours=3)
        pumps.write({'state_since': earlier})
        self.device.update_health({'pumps': [{'no': 1, 'state': 'running'},
                                             {'no': 2, 'state': 'fault'}]})
        self.assertEqual(pumps[0].state_since, earlier)
        self.assertEqual(pumps[1].state, 'fault')
        self.assertGreater(pumps[1].state_since, earlier)
        self.assertEqual(len(self.device.pump_ids), 2, '同一個機號不會再建一台')
        self.assertEqual(self.device.pump_summary, '運轉 1／2 台，故障 1 台')

    def test_bad_pump_entries_are_skipped(self):
        """壞的那一筆略過，好的照收；整包不是清單就整包略過。都不能丟例外。"""
        bad_entries = [
            {'no': 0, 'state': 'running'},
            {'no': wld.MAX_PUMPS_PER_DEVICE + 1, 'state': 'running'},
            {'no': True, 'state': 'running'},
            {'no': '1', 'state': 'running'},
            {'no': 3, 'state': 'unknown'},        # 「未回報」是我們自己的狀態，設備不能送
            {'no': 4, 'state': 'exploded'},
            'pump-1',
        ]
        with mute_logger(DEVICE_LOGGER):
            self.device.update_health({'pumps': bad_entries + [{'no': 2, 'state': 'standby'}]})
            self.device.update_health({'pumps': 'running'})
        self.assertEqual(self.device.pump_ids.mapped('pump_no'), [2])

    def test_archived_pump_keeps_its_number(self):
        """封存的那一台機號還是它的：設備再回報同一個機號時更新它，不是再建一台撞唯一鍵。"""
        self.device.update_health({'pumps': [{'no': 1, 'state': 'standby'}]})
        pump = self.device.pump_ids
        pump.active = False
        self.device.update_health({'pumps': [{'no': 1, 'state': 'running'}]})
        self.assertEqual(pump.state, 'running')
        self.assertEqual(self.env['water.level.pump'].with_context(active_test=False).search_count(
            [('device_id', '=', self.device.id)]), 1)

    def test_demand_from_readings(self):
        """最近一筆碰到啟動線或停止線的讀值決定現在的狀態；兩線中間的讀值不改變它。"""
        device = self.device
        self.assertIsNone(device._pump_demand_from_readings(), '沒設啟停水位就沒有答案')
        device.write({'pump_start_level': 2.0, 'pump_stop_level': 1.0})   # 排水
        now = fields.Datetime.now().replace(microsecond=0)

        def feed(minutes_ago, value):
            device.ingest_readings([{'ts': now - timedelta(minutes=minutes_ago), 'value': value}])

        self.assertFalse(device._pump_demand_from_readings(), '還沒有讀值＝不轉')
        feed(50, 1.5)
        self.assertFalse(device._pump_demand_from_readings())
        feed(40, 2.1)
        self.assertTrue(device._pump_demand_from_readings())
        feed(30, 1.5)
        self.assertTrue(device._pump_demand_from_readings(), '退到兩線中間還在抽')
        feed(20, 0.9)
        self.assertFalse(device._pump_demand_from_readings())
        feed(10, 1.5)
        self.assertFalse(device._pump_demand_from_readings())


@tagged('post_install', '-at_install', 'water_level_core')
class TestFrontendStatusPayload(DeviceStatusCase):

    def test_none_when_not_configured(self):
        """沒回報過溫度、沒設啟停水位、沒有抽水機 → 兩塊都是 None（前台不畫）。"""
        self._online()
        self.assertEqual(self.device._frontend_status_payload(),
                         {'thermal': None, 'control': None})

    def test_payload_has_no_degrees(self):
        """前台摘要只有狀態與橫條位置；回報的度數、三個門檻都不在裡面。"""
        self._online()
        marker = 88.8                       # 落在偏高區段，數字本身好認
        self._report_temp(marker)
        thermal = self.device._frontend_status_payload()['thermal']
        self.assertEqual(set(thermal), {'state', 'pos'})
        self.assertEqual(thermal['state'], 'warm')
        self.assertEqual(thermal['pos'], wld.THERMAL_GAUGE_POS['warm'])
        dumped = json.dumps(self.device._frontend_status_payload())
        for secret in (marker, wld.DEFAULT_TEMP_WARN_C, wld.DEFAULT_TEMP_HOT_C,
                       wld.DEFAULT_TEMP_CRITICAL_C):
            self.assertNotIn(str(secret), dumped)

    def test_critical_reads_as_hot_on_frontend(self):
        """前台只分三段：後台的「危險」在前台也寫「過熱」。"""
        self._online()
        self._report_temp(wld.DEFAULT_TEMP_CRITICAL_C + 2)
        self.assertEqual(self.device.thermal_state, 'critical')
        self.assertEqual(self.device._frontend_status_payload()['thermal']['state'], 'hot')

    def test_control_payload(self):
        self._online()
        self.device.write({'pump_start_level': 1.2, 'pump_stop_level': 2.6})
        self.device.update_health({'pumps': [{'no': 1, 'state': 'running'},
                                             {'no': 2, 'state': 'standby'}]})
        control = self.device._frontend_status_payload()['control']
        self.assertEqual(control['start'], 1.2)
        self.assertEqual(control['stop'], 2.6)
        self.assertEqual(control['mode'], 'fill')
        self.assertEqual(control['pumps'], [{'name': '1 號機', 'state': 'running'},
                                            {'name': '2 號機', 'state': 'standby'}])

    def test_offline_never_looks_normal(self):
        """斷線時溫度與抽水機一律「未回報」，橫條不畫指標。"""
        self._online()
        self._report_temp(55.0)
        self.device.write({'pump_start_level': 2.0, 'pump_stop_level': 1.0})
        self.device.update_health({'pumps': [{'no': 1, 'state': 'running'}]})
        self.assertEqual(self.device._frontend_status_payload()['thermal']['state'], 'normal')

        self.device.write({'last_seen': fields.Datetime.now() - timedelta(hours=5)})
        self.assertTrue(self.device.is_offline, '前提：這台現在算斷線')
        payload = self.device._frontend_status_payload()
        self.assertEqual(payload['thermal'], {'state': 'unknown', 'pos': None})
        self.assertEqual([pump['state'] for pump in payload['control']['pumps']], ['unknown'])
        self.assertEqual(payload['control']['start'], 2.0, '設定值照常顯示，它不會因為斷線而失真')
