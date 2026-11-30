# -*- coding: utf-8 -*-
"""淞源 1126 清單 m1126-01「公司儀表板精簡」（2026-11-30，使用者 11-28 定案）。

* 「今日日誌」欄改成「今日出工」：今天人機明細 record_type='personnel' 的 quantity 加總。
* 最近一期估驗加準時燈號：公司設定「每月估驗送件日」N（預設 5，1～28）。
* 各工程表格、地圖彈窗、手機版拿掉「今日照片」「檢驗待補」兩欄。

時間凍結在台灣 2026-11-05 週四 12:00（UTC 04:00）。期望值全部手算寫死。
"""
import os
from datetime import date, datetime

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.controllers.portal_dashboard import ConstructionDashboard

from .test_dashboard_indicators import FROZEN_NOW, TODAY, DashIndicatorCase

MODULE = 'construction_company_dashboard'
JS_COMMON = os.path.join('static', 'src', 'dashboard_page', 'dash_common.js')
OVERVIEW_XML = os.path.join('static', 'src', 'dashboard_page', 'overview.xml')
MAP_XML = os.path.join('static', 'src', 'dashboard_page', 'map.xml')
PORTAL_XML = os.path.join('views', 'portal_dashboard_templates.xml')
DEFAULT_DUE_DAY = 5
YESTERDAY = date(2026, 11, 4)
ON_TIME, LATE_SENT, LATE_UNSENT, NOT_DUE = 'on_time', 'late_sent', 'late_unsent', 'not_due'
# 估驗單的提出時間（UTC naive）。台灣 = UTC + 8
SUBMIT_TW_NOV_03 = datetime(2026, 11, 3, 4, 0)       # 台灣 11/03 12:00
SUBMIT_TW_NOV_04_NOON = datetime(2026, 11, 4, 4, 0)  # 台灣 11/04 12:00
SUBMIT_TW_NOV_05_0100 = datetime(2026, 11, 4, 17, 0)  # 台灣 11/05 01:00（UTC 日期還是 11/04）
SUBMIT_TW_NOV_01_0100 = datetime(2026, 10, 31, 17, 0)  # 台灣 11/01 01:00（UTC 日期是 10/31）
SUBMIT_TW_OCT_31 = datetime(2026, 10, 31, 10, 0)     # 台灣 10/31 18:00


def read_text(*parts):
    with open(os.path.join(get_module_path(MODULE), *parts), encoding='utf-8') as handle:
        return handle.read()


@tagged('post_install', '-at_install', MODULE)
class TestTodayHeadcount(DashIndicatorCase):
    """今日出工：以看的人的權限讀人機明細，只加總人員列。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.has_detail = 'daily.log.man.machine.detail' in env
        if not cls.has_detail:
            return
        PType = env['personnel.type']
        cls.worker = PType.create({'name': 'DASHH 工人', 'record_type': 'personnel'})
        cls.guard = PType.create({'name': 'DASHH 管理員', 'record_type': 'personnel'})
        cls.crane = PType.create({'name': 'DASHH 吊車', 'record_type': 'equipment'})
        Log = env['daily.log.sheet']
        Detail = env['daily.log.man.machine.detail']
        cls.log_yesterday = Log.search([('supervision_project_id', '=', cls.pa.id), ('log_date', '=', YESTERDAY)])
        # PA 今天：人員 3 ＋ 2、機具 5（不算）；昨天：人員 4（別天不算）
        for log, ptype, qty in ((cls.log_today, cls.worker, 3.0), (cls.log_today, cls.guard, 2.0),
                                (cls.log_today, cls.crane, 5.0), (cls.log_yesterday, cls.worker, 4.0)):
            Detail.create({'daily_log_id': log.id, 'personnel_type_id': ptype.id, 'quantity': qty, 'hours': 8.0})
        # PB 今天另有一張日誌、人員 7（別的工程不能加進 PA）
        cls.pb_log = Log.create({'supervision_project_id': cls.pb.id, 'employee_id': cls.employee.id,
                                 'log_date': TODAY})
        Detail.create({'daily_log_id': cls.pb_log.id, 'personnel_type_id': cls.worker.id,
                       'quantity': 7.0, 'hours': 8.0})

    def setUp(self):
        super().setUp()
        if not self.has_detail:
            self.skipTest('沒裝 construction_equipment')

    @freeze_time(FROZEN_NOW)
    def test_headcount_sums_personnel_today_only(self):
        """PA 今天 3＋2＝5（機具 5、昨天 4、別工程 7 都不算）；PS 沒填日誌＝0 且日誌狀態是未填。"""
        pa, ps, pb = self._as(self.sup, self.pa | self.ps | self.pb)
        self.assertEqual(pa.dash_today_headcount, 5.0)
        self.assertEqual(pb.dash_today_headcount, 7.0)
        self.assertEqual((ps.dash_today_headcount, ps.dash_log_today), (0.0, 'missing'))
        self.assertEqual(pa.dash_log_today, 'filled')

    @freeze_time(FROZEN_NOW)
    def test_headcount_is_taiwan_date(self):
        """台灣 11/06 00:30（UTC 11/05 16:30）：今天是 11/06，PA 沒有 11/06 的日誌 → 0。"""
        with freeze_time('2026-11-05 16:30:00'):
            self.env.invalidate_all()
            self.assertEqual(self._as(self.sup, self.pa).dash_today_headcount, 0.0)

    @freeze_time(FROZEN_NOW)
    def test_headcount_no_access_not_zero(self):
        """看的人讀不到人機明細：標「無權限」（headcount 群組），不是 0；其他群組照常。"""
        from unittest.mock import patch
        Detail = type(self.env['daily.log.man.machine.detail'])
        with patch.object(Detail, 'has_access', lambda self, op: False):
            self.env.invalidate_all()
            pa = self._as(self.sup, self.pa)
            self.assertIn('headcount', (pa.dash_denied_keys or '').split(','))
            self.assertNotIn('log', (pa.dash_denied_keys or '').split(','))
            self.assertEqual(pa.dash_log_today, 'filled')

    @freeze_time(FROZEN_NOW)
    def test_headcount_other_company_not_visible(self):
        """PS 今天只有 B 營造廠的日誌（同工程同天只能一張）：監造方看到 9；營造廠主管 A 讀不到 B 的 → 0。"""
        Detail = self.env['daily.log.man.machine.detail']
        log_b = self.env['daily.log.sheet'].create({
            'supervision_project_id': self.ps.id, 'employee_id': self.employee.id, 'log_date': TODAY,
            'contractor_company_id': self.co_b.id})
        Detail.create({'daily_log_id': log_b.id, 'personnel_type_id': self.worker.id, 'quantity': 9.0, 'hours': 8.0})
        self.env.invalidate_all()
        self.assertEqual(self._as(self.sup, self.ps).dash_today_headcount, 9.0, '監造方看全部')
        self.assertEqual(self._as(self.mgr, self.ps).dash_today_headcount, 0.0, '營造廠主管 A 讀不到 B 的出工')


@tagged('post_install', '-at_install', MODULE)
class TestEstimatePunctual(DashIndicatorCase):
    """最近一期估驗的準時燈號：以台灣日期、公司設定的送件日 N 判斷這個月。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.px = cls._project('DASHP 燈號', 'DASHP-X', [(6, 0, cls.co_a.ids)], date(2026, 6, 1), date(2027, 6, 30))

    def _estimate(self, project, estimate_date, state='pending_approval', submitted=None):
        est = self.env['payment.estimate'].create({'project_id': project.id, 'estimate_date': estimate_date})
        vals = {'state': state}
        if submitted is not None:
            vals['submitted_date'] = submitted
        est.sudo().write(vals)
        return est

    def _lamp(self, project=None, due_day=DEFAULT_DUE_DAY, user=None):
        self.co_s.sudo().write({'dash_estimate_due_day': due_day})
        self.env.invalidate_all()
        return self._as(user or self.sup, project or self.px).dash_estimate_punctual

    @freeze_time(FROZEN_NOW)
    def test_default_due_day_is_five(self):
        self.assertEqual(self.env['res.company'].create({'name': 'DASHP 新公司'}).dash_estimate_due_day, DEFAULT_DUE_DAY)

    @freeze_time(FROZEN_NOW)
    def test_four_states(self):
        """今天 11/05。N=5：沒提出且今天 ≤ 5＝未到期；N=4：沒提出且今天 > 4＝逾期未送；
        11/03 提出：N=5 準時、N=2 逾期送。"""
        self._estimate(self.px, date(2026, 10, 15), 'approved', datetime(2026, 10, 20, 4, 0))   # 10 月的一期（有估驗計畫）
        self.assertEqual(self._lamp(due_day=5), NOT_DUE)
        self.assertEqual(self._lamp(due_day=4), LATE_UNSENT)
        self._estimate(self.px, date(2026, 11, 3), submitted=SUBMIT_TW_NOV_03)
        self.assertEqual(self._lamp(due_day=5), ON_TIME)
        self.assertEqual(self._lamp(due_day=3), ON_TIME, '提出日剛好等於 N 算準時')
        self.assertEqual(self._lamp(due_day=2), LATE_SENT)

    @freeze_time(FROZEN_NOW)
    def test_draft_is_not_submitted(self):
        """草稿不算提出：這個月只有草稿 → 照沒提出判斷。"""
        self._estimate(self.px, date(2026, 11, 3), 'draft')
        self.assertEqual(self._lamp(due_day=5), NOT_DUE)
        self.assertEqual(self._lamp(due_day=4), LATE_UNSENT)

    @freeze_time(FROZEN_NOW)
    def test_submitted_day_is_taiwan_date(self):
        """UTC 11/04 17:00＝台灣 11/05 01:00：提出日是 5，N=4 要算逾期送（用 UTC 日期會誤判成準時）。"""
        self._estimate(self.px, date(2026, 11, 4), submitted=SUBMIT_TW_NOV_05_0100)
        self.assertEqual(self._lamp(due_day=4), LATE_SENT)
        self.assertEqual(self._lamp(due_day=5), ON_TIME)

    @freeze_time(FROZEN_NOW)
    def test_cross_month(self):
        """UTC 10/31 17:00＝台灣 11/01：算 11 月、N=5 準時；台灣 10/31 18:00 是 10 月，不算 11 月提出。"""
        self._estimate(self.px, date(2026, 10, 30), submitted=SUBMIT_TW_OCT_31)
        self.assertEqual(self._lamp(due_day=4), LATE_UNSENT, '10 月提出的不算這個月')
        self._estimate(self.px, date(2026, 11, 1), submitted=SUBMIT_TW_NOV_01_0100)
        self.assertEqual(self._lamp(due_day=4), ON_TIME)

    @freeze_time(FROZEN_NOW)
    def test_earliest_submission_this_month_counts(self):
        """這個月提出兩期：看最早那一期（11/03 準時，後一期 11/04 逾期也不翻成逾期）。"""
        self._estimate(self.px, date(2026, 11, 2), submitted=SUBMIT_TW_NOV_03)
        self._estimate(self.px, date(2026, 11, 4), submitted=SUBMIT_TW_NOV_04_NOON)
        self.assertEqual(self._lamp(due_day=3), ON_TIME)

    @freeze_time(FROZEN_NOW)
    def test_no_lamp_when_not_applicable(self):
        """沒有任何估驗、非施工中（未開始）、已完工：不顯示燈號（False）。"""
        self.assertFalse(self._lamp(due_day=4), '施工中但沒有任何估驗')
        self.assertFalse(self._lamp(project=self.pn, due_day=4), '未開始')
        self._estimate(self.px, date(2026, 10, 15), 'approved', datetime(2026, 10, 20, 4, 0))
        self.assertEqual(self._lamp(due_day=4), LATE_UNSENT, '前提：有估驗計畫就有燈號')
        self.px.write({'actual_end_date': date(2026, 11, 1)})
        self.assertFalse(self._lamp(due_day=4), '已有實際完工日')
        self.px.write({'actual_end_date': False, 'state': 'completion'})
        self.assertFalse(self._lamp(due_day=4), '非施工中（已完工）')

    @freeze_time(FROZEN_NOW)
    def test_due_day_constraint(self):
        for bad in (0, 29, -1):
            with self.assertRaises(ValidationError, msg=str(bad)):
                self.co_s.write({'dash_estimate_due_day': bad})
        for good in (1, 28):
            self.co_s.write({'dash_estimate_due_day': good})

    @freeze_time(FROZEN_NOW)
    def test_estimate_denied_has_no_lamp(self):
        """估驗群組讀不到：沿用「無權限」，燈號為 False（不亂給）。"""
        from unittest.mock import patch
        self._estimate(self.px, date(2026, 10, 15), 'approved', datetime(2026, 10, 20, 4, 0))
        Estimate = type(self.env['payment.estimate'])
        with patch.object(Estimate, 'has_access', lambda self, op: False):
            self.env.invalidate_all()
            px = self._as(self.sup, self.px)
            self.assertIn('estimate', (px.dash_denied_keys or '').split(','))
            self.assertFalse(px.dash_estimate_punctual)


@tagged('post_install', '-at_install', MODULE)
class TestColumnsRemoved(DashIndicatorCase):
    """表格／地圖彈窗／手機版：拿掉「今日照片」「檢驗待補」，換成「今日出工」與準時燈號。"""

    def test_row_spec_has_new_fields_not_pending_test(self):
        js = read_text(JS_COMMON)
        spec = js[js.index('ROW_SPECIFICATION'):js.index('SELECTION_FIELDS')]
        self.assertIn('dash_today_headcount', spec)
        self.assertIn('dash_estimate_punctual', spec)
        self.assertNotIn('dash_pending_test_count', spec)
        self.assertNotIn('tests: {', js, 'shapeRow 不再整理 tests')

    def test_overview_table_header_and_cells(self):
        xml = read_text(OVERVIEW_XML)
        start = xml.index('o_dash_tr_head')
        head = xml[start:xml.index('o_dash_loading', start)]
        self.assertIn('今日出工', head)
        self.assertNotIn('今日日誌', head)
        self.assertNotIn('今日照片', head)
        self.assertNotIn('檢驗待補', head)
        self.assertNotIn('row.tests', xml)
        self.assertNotIn('data-label="今日照片"', xml)
        self.assertNotIn('data-label="檢驗待補"', xml)

    def test_map_card_and_label(self):
        xml = read_text(MAP_XML)
        self.assertNotIn('row.tests', xml)
        self.assertNotIn('檢驗待補', xml)
        self.assertIn('今日出工', xml)
        self.assertNotIn('今日日誌', xml)
        self.assertNotIn('日誌 ${', read_text('static', 'src', 'dashboard_page', 'map.js'))

    def test_portal_card_has_no_test_or_photos(self):
        xml = read_text(PORTAL_XML)
        self.assertNotIn('data-field="test"', xml)
        self.assertNotIn('data-field="photos"', xml)
        self.assertIn('data-field="headcount"', xml)
        self.assertFalse(hasattr(ConstructionDashboard, '_photos'))

    @freeze_time(FROZEN_NOW)
    def test_portal_card_values(self):
        card = ConstructionDashboard()._card(self._as(self.sup, self.pa), {})
        self.assertNotIn('test', card)
        self.assertNotIn('photos', card)
        self.assertEqual(card['headcount']['ok'], True)
        self.assertIn('text', card['headcount'])
        self.assertIn('lamp', card['estimate'] if card['estimate']['ok'] else {'lamp': None})
