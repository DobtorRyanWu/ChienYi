# -*- coding: utf-8 -*-
"""示範資料：設備溫度、抽水機狀態與水池補水模擬——3.3.0。

真設備 12 月才到位，介面先用合成值做。這組測試守的是：

1. 合成值是決定性的（同一台、同一格永遠同一個數字），重跑不會整段變動。
2. 水池模擬的水位真的在啟動、停止水位之間來回，而且序號接在設備自己的游標後面
   （舊的示範資料帶小序號，改用 tick 當序號會被缺號偵測抓成一個大缺口）。
3. **只有 demo_profile 有寫 thermal／pump 的設備才合成**——沒設定的示範站（例如 jt 上那兩台）
   換版後不會自己多出溫度與抽水機。
"""

import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import common, tagged

from ..models import demo_synth
from ..models import water_level_device as wld
from .common import site_vals

# 測試用的固定時間格子（任意一個整天的起點）
BASE_TICK = 100 * demo_synth.TICKS_PER_DAY
WEEK_TICKS = 7 * demo_synth.TICKS_PER_DAY


@tagged('post_install', '-at_install', 'water_level_core')
class TestDemoStatusPureFunctions(common.TransactionCase):

    def test_temp_is_deterministic_and_plausible(self):
        first = [demo_synth.synth_temp_c('DEV-A', tick) for tick in range(BASE_TICK, BASE_TICK + WEEK_TICKS)]
        again = [demo_synth.synth_temp_c('DEV-A', tick) for tick in range(BASE_TICK, BASE_TICK + WEEK_TICKS)]
        other = [demo_synth.synth_temp_c('DEV-B', tick) for tick in range(BASE_TICK, BASE_TICK + WEEK_TICKS)]
        self.assertEqual(first, again)
        self.assertNotEqual(first, other, '不同設備不該是同一條線')
        self.assertGreaterEqual(min(first), wld.TEMP_VALID_MIN_C)
        self.assertLessEqual(max(first), wld.TEMP_VALID_MAX_C)
        self.assertGreater(max(first) - min(first), demo_synth.DEMO_TEMP_DAY_SWING_C,
                           '一週裡至少看得到日夜起伏')

    def test_temp_params_override(self):
        """demo_profile 的 thermal 可以把某一台調熱（示範偏高／過熱的畫面用）。"""
        hot = {'base': 92.0, 'swing': 0.0, 'noise': 0.0, 'hot_day_probability': 0.0}
        self.assertEqual(demo_synth.synth_temp_c('DEV-A', BASE_TICK, hot), 92.0)

    def test_pump_lead_rotates_daily(self):
        today = demo_synth.pump_states([1, 2], True, BASE_TICK)
        tomorrow = demo_synth.pump_states([1, 2], True, BASE_TICK + demo_synth.TICKS_PER_DAY)
        for states in (today, tomorrow):
            self.assertEqual(sorted(entry['state'] for entry in states), ['running', 'standby'])
        self.assertNotEqual(today, tomorrow, '主機每天換一台')
        idle = demo_synth.pump_states([1, 2], False, BASE_TICK)
        self.assertEqual({entry['state'] for entry in idle}, {'standby'})
        self.assertEqual(demo_synth.pump_states([], True, BASE_TICK), [])

    def test_tank_series_sawtooth_between_setpoints(self):
        """補水池：水位掉到啟動水位就開始補、補到停止水位就停，一直在兩條線之間來回。"""
        start_level, stop_level = 1.2, 2.6
        rows = demo_synth.synth_tank_series(
            'TANK-A', BASE_TICK, BASE_TICK + WEEK_TICKS, 1.9, False,
            start_level=start_level, stop_level=stop_level)
        values = [value for _ts, value in rows]
        self.assertEqual(len(values), WEEK_TICKS)
        # 一格最多走一步（補水量或用水量），所以超出線外不會超過一步
        step = demo_synth.DEMO_TANK_FILL_PER_TICK
        self.assertGreaterEqual(min(values), start_level - step)
        self.assertLessEqual(max(values), stop_level + step)
        self.assertLessEqual(min(values), start_level, '一週內至少掉到啟動水位一次')
        self.assertGreaterEqual(max(values), stop_level, '也至少補滿到停止水位一次')
        self.assertEqual(rows[0][0], demo_synth.ts_of(BASE_TICK))

        again = demo_synth.synth_tank_series(
            'TANK-A', BASE_TICK, BASE_TICK + WEEK_TICKS, 1.9, False,
            start_level=start_level, stop_level=stop_level)
        self.assertEqual(rows, again)

    def test_tank_series_can_resume(self):
        """分兩次接著演，要跟一次演完一樣——排程每 15 分鐘接一小段，不能在接縫處跳。"""
        start_level, stop_level = 1.2, 2.6
        middle = BASE_TICK + 300
        end = BASE_TICK + 600
        whole = demo_synth.synth_tank_series(
            'TANK-A', BASE_TICK, end, 1.9, False, start_level=start_level, stop_level=stop_level)
        first = demo_synth.synth_tank_series(
            'TANK-A', BASE_TICK, middle, 1.9, False, start_level=start_level, stop_level=stop_level)
        # 接續時的抽水機狀態，用跟線上一樣的規則從已有讀值往回找
        pump_on = False
        for _ts, value in first:
            pump_on = demo_synth.step_pump_demand(pump_on, value, start_level, stop_level)
        second = demo_synth.synth_tank_series(
            'TANK-A', middle, end, first[-1][1], pump_on,
            start_level=start_level, stop_level=stop_level)
        self.assertEqual(first + second, whole)

    def test_tank_series_drain_mode(self):
        """排水池（啟動高於停止）：進水讓水位升、抽水機往下抽，同樣在兩條線之間。"""
        rows = demo_synth.synth_tank_series(
            'SUMP-A', BASE_TICK, BASE_TICK + WEEK_TICKS, 1.5, False,
            start_level=2.0, stop_level=1.0)
        values = [value for _ts, value in rows]
        step = demo_synth.DEMO_TANK_FILL_PER_TICK
        self.assertGreaterEqual(min(values), 1.0 - step)
        self.assertLessEqual(max(values), 2.0 + step)
        self.assertGreaterEqual(max(values), 2.0)
        self.assertLessEqual(min(values), 1.0)

    def test_tank_without_setpoints_stays_put(self):
        """沒有抽水控制的池（消防池）：停在原地，只有一個量化單位的雜訊。"""
        rows = demo_synth.synth_tank_series('FIRE-A', BASE_TICK, BASE_TICK + WEEK_TICKS, 3.3, False)
        values = [value for _ts, value in rows]
        self.assertLessEqual(max(values) - min(values), 2 * demo_synth.VALUE_QUANTUM + 1e-9)
        self.assertAlmostEqual(sorted(values)[len(values) // 2], 3.3, places=2)


@tagged('post_install', '-at_install', 'water_level_core')
class TestDemoStatusPull(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env['water.level.site'].create(site_vals(cls.env, '測試場域（示範狀態）'))
        cls.source = cls.env['water.level.source'].create({
            'name': '測試示範合成器',
            'source_type': 'demo_synth',
            'key_timestamp': 'ts',
            'key_value': 'value',
            'key_seq': 'seq_no',
        })
        cls.device = cls.env['water.level.device'].create({
            'name': '測試水池',
            'site_id': cls.site.id,
            'device_uid': 'TEST-DEMO-TANK-001',
            'source_id': cls.source.id,
            'expected_interval_min': demo_synth.TICK_SECONDS // 60,
            'pump_start_level': 1.2,
            'pump_stop_level': 2.6,
            'demo_profile': json.dumps({'mode': 'tank', 'thermal': {}, 'pump': {}}),
        })
        cls.env['water.level.pump'].create([
            {'device_id': cls.device.id, 'pump_no': 1, 'name': '1 號機'},
            {'device_id': cls.device.id, 'pump_no': 2, 'name': '2 號機'},
        ])

    def _pull(self):
        """pull() 每台設備 commit 一次；測試交易裡不能真的 commit，換成什麼都不做。"""
        with patch.object(self.env.cr, 'commit', lambda: None):
            self.source.pull()

    def _seed_old_readings(self, count, hours_ago):
        """舊的示範資料：帶小序號（1..count）、停在好幾小時前。"""
        start = (fields.Datetime.now() - timedelta(hours=hours_ago)).replace(second=0, microsecond=0)
        self.device.ingest_readings([
            {'ts': start + timedelta(minutes=index), 'value': 1.9, 'seq_no': index + 1}
            for index in range(count)])
        self.assertEqual(self.device.last_seq_no, count)

    def test_pull_continues_sequence_without_gap(self):
        old_count = 30
        self._seed_old_readings(old_count, hours_ago=20)
        self._pull()
        self.assertEqual(self.source.sync_state, 'ok', self.source.last_error)

        readings = self.env['water.level.reading'].search(
            [('device_id', '=', self.device.id)], order='seq_no')
        new = readings.filtered(lambda r: r.seq_no > old_count)
        self.assertTrue(new, '應該補出舊資料之後到現在的讀值')
        self.assertEqual(new.mapped('seq_no'),
                         list(range(old_count + 1, old_count + 1 + len(new))),
                         '序號要接在設備自己的游標後面、一號接一號')
        self.assertEqual(self.device.last_seq_no, old_count + len(new))
        self.assertFalse(self.env['water.level.gap'].search([('device_id', '=', self.device.id)]),
                         '不能被缺號偵測抓成缺口')
        self.assertFalse(self.device.is_offline)
        step = demo_synth.DEMO_TANK_FILL_PER_TICK
        self.assertGreaterEqual(min(new.mapped('value')), 1.2 - step)
        self.assertLessEqual(max(new.mapped('value')), 2.6 + step)

    def test_pull_sets_temperature_and_pump_states(self):
        self._seed_old_readings(5, hours_ago=3)
        self._pull()
        self.assertEqual(self.source.sync_state, 'ok', self.source.last_error)
        self.assertTrue(self.device.temp_reported_at)
        self.assertNotEqual(self.device.thermal_state, 'unknown')
        states = self.device.pump_ids.mapped('state')
        self.assertTrue(all(state in ('running', 'standby') for state in states), states)
        demand = self.device._pump_demand_from_readings()
        self.assertEqual(states.count('running'), 1 if demand else 0,
                         '要抽水時只開今天的主機，不用抽就全部待機')
        # 再跑一輪（沒有新的一格）不會出錯，也不會多建抽水機
        self._pull()
        self.assertEqual(self.source.sync_state, 'ok', self.source.last_error)
        self.assertEqual(len(self.device.pump_ids), 2)

    def test_pull_leaves_unconfigured_demo_device_alone(self):
        """demo_profile 沒寫 thermal／pump 的示範站：照常補水位，但不會多出溫度與抽水機狀態。"""
        plain = self.env['water.level.device'].create({
            'name': '沒設定的示範池',
            'site_id': self.site.id,
            'device_uid': 'TEST-DEMO-TANK-002',
            'source_id': self.source.id,
            'expected_interval_min': demo_synth.TICK_SECONDS // 60,
            'demo_profile': json.dumps({'mode': 'tank', 'tank': {'initial': 3.3}}),
        })
        self._pull()
        self.assertEqual(self.source.sync_state, 'ok', self.source.last_error)
        self.assertTrue(self.env['water.level.reading'].search_count([('device_id', '=', plain.id)]))
        self.assertFalse(plain.temp_reported_at)
        self.assertEqual(plain.thermal_state, 'unknown')
        self.assertFalse(plain.pump_ids)
        self.assertEqual(plain._frontend_status_payload(), {'thermal': None, 'control': None})
