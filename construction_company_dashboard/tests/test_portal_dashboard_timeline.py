# -*- coding: utf-8 -*-
"""前台公司儀表板的「工程時程」頁 /construction/dashboard/timeline（甘特圖第四段，使用者 2026-12-01）。

沿用前台卡片頁的夾具（PortalDashCase：營造廠 A、B、監造公司 S 與各前台角色）。斷言打在使用者看得到的結果：
* 哪幾個工程有一列＝卡片頁同一個人、同一個篩選看得到的工程（兩個方向都比：不能多、不能少）；
* 一列裡的橫條與名稱下面那行字（期望值照夾具的日期用手算）；讀不到進度時寫原因、不畫細線、不用 0% 冒充；
* 被預設拒絕的帳號：說原因、沒有任何一列；分頁、刻度、兩頁之間的分頁列。
2026-12-24 起預設是「百分比」看法（使用者：「好做成百分比」）：日期那一種的測試一律帶 view=date，百分比的在 *Ratio* 那幾支。
"""
import re
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from freezegun import freeze_time

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_open

from odoo.addons.construction_company_dashboard.controllers import portal_dashboard as dash_ctrl
from odoo.addons.construction_company_dashboard.controllers.portal_dashboard import ConstructionDashboard

from . import test_dashboard_indicators as ind
from .test_portal_dashboard import PortalDashCase
from .test_scope_rules import require_totp

TODAY = date(2026, 11, 5)
ROW_ID = re.compile(r'data-row="project-(\d+)"')
STATE_LABELS = {'construction': '施工中', 'completion': '竣工', 'closed': '結案'}


def _fake_project(**vals):
    """只給 _timeline_row 用的替身：它只讀這些欄位（真實工程的整合情境另外用夾具驗）。"""
    base = {'id': 7, 'name': '替身工程', 'state': 'construction', 'dash_denied_keys': '', 'dash_error_keys': '',
            'dash_has_schedule': True, 'dash_progress_planned': 50.0, 'dash_progress_actual': 40.0,
            'dash_progress_variance': -10.0, 'contract_start_date': date(2026, 9, 1),
            'contract_end_date': date(2026, 12, 31), 'original_contract_end_date': date(2026, 11, 30),
            'actual_start_date': date(2026, 9, 3), 'actual_end_date': False}
    return SimpleNamespace(**dict(base, **vals))


def _spans(item):
    return [(mark['key'], mark['start'], mark['end'], mark['kind'], mark['track'], bool(mark.get('thin')))
            for mark in item['bars']]


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestPortalDashboardTimelineRow(TransactionCase):
    """一個工程 → 一列橫條（純整理，不讀資料庫）。"""

    def _row(self, **vals):
        return ConstructionDashboard._timeline_row(_fake_project(**vals), STATE_LABELS, TODAY)

    def test_contract_extension_progress_and_actual(self):
        item = self._row()
        # 契約 09-01～12-31（122 天）、原完工 11-30：契約橫條到 11-30、展延 12-01～12-31；
        # 實際進度 40% → 122 × 0.4 = 48.8 → 49 天 → 細線 09-01～10-19；實際 09-03 開工、施工中 → 畫到今天
        self.assertEqual(_spans(item), [
            ('contract', '2026-09-01', '2026-11-30', 'planned', 0, False),
            ('extension', '2026-12-01', '2026-12-31', 'extension', 0, False),
            ('progress', '2026-09-01', '2026-10-19', 'progress', 0, True),
            ('actual', '2026-09-03', '2026-11-05', 'actual', 1, False),
        ])
        self.assertEqual(item['tracks'], 2)
        self.assertEqual(item['sublabel'], '契約 2026/09/01～2026/12/31｜展延 31 天｜'
                                           '預定 50.0%　實際 40.0%　落後 10.0%｜實際 2026/09/03～')
        self.assertEqual(item['badge'], {'text': '施工中', 'tone': 'neutral'})
        self.assertEqual((item['id'], item['label'], item['url']),
                         ('project-7', '替身工程', '/construction/7/timeline'))
        # 進度的數字也寫在契約橫條的說明裡（細線不接點擊）
        self.assertIn(['累計實際進度', '40.0%'], item['bars'][0]['tip']['lines'])
        self.assertIn(['進度差', '落後 10.0%'], item['bars'][0]['tip']['lines'])

    def test_no_extension_no_actual_is_one_track(self):
        item = self._row(original_contract_end_date=False, actual_start_date=False,
                         dash_progress_actual=55.0, dash_progress_variance=5.0)
        self.assertEqual([span[:3] for span in _spans(item)], [
            ('contract', '2026-09-01', '2026-12-31'),
            ('progress', '2026-09-01', '2026-11-06'),       # 122 × 0.55 = 67.1 → 67 天
        ])
        self.assertEqual(item['tracks'], 1)
        self.assertEqual(item['sublabel'], '契約 2026/09/01～2026/12/31｜預定 50.0%　實際 55.0%　超前 5.0%')

    def test_unreadable_progress_gives_reason_not_zero(self):
        """修前的寫法若直接畫數字：讀不到的工程會顯示「實際 0.0%」。"""
        cases = (({'dash_denied_keys': 'progress'}, '無權限查看'),
                 ({'dash_error_keys': 'log,progress'}, '讀取失敗'),
                 ({'dash_has_schedule': False}, '未建進度表'))
        for vals, reason in cases:
            item = self._row(dash_progress_planned=0.0, dash_progress_actual=0.0, dash_progress_variance=0.0, **vals)
            self.assertNotIn('progress', [span[0] for span in _spans(item)], f'{reason}：不畫實際進度細線')
            self.assertIn(reason, item['sublabel'])
            self.assertNotIn('0.0%', item['sublabel'], reason)
            self.assertIn(['進度', reason], item['bars'][0]['tip']['lines'])

    def test_missing_contract_dates_and_finished_without_end_date(self):
        bare = self._row(contract_start_date=False, contract_end_date=False, original_contract_end_date=False,
                         actual_start_date=False)
        self.assertEqual(_spans(bare), [])
        self.assertEqual(bare['sublabel'], '未設定契約工期｜預定 50.0%　實際 40.0%　落後 10.0%')
        # 已經結案又沒填實際完工日：實際那一條只畫開工那一天，不替它猜到今天
        closed = self._row(state='closed')
        self.assertEqual(_spans(closed)[-1], ('actual', '2026-09-03', '2026-09-03', 'actual', 1, False))
        self.assertEqual(closed['badge'], {'text': '結案', 'tone': 'good'})
        self.assertIn(['實際完工', '未填'], closed['bars'][-1]['tip']['lines'])


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestPortalDashboardTimeline(PortalDashCase):

    def _timeline(self, user, view='date', **params):
        params = dict(params, view=view)
        return self._drive(user, self.dash.construction_dashboard_timeline, params=params, **params)

    def _row_ids(self, user, **params):
        vals, html = self._timeline(user, **params)
        self.assertIsNotNone(vals, f'{user.login}：應渲染時程頁而不是被導走：{html}')
        items = vals['ratio_rows'] or [item for group in vals['chart']['groups'] for item in group['rows']]
        ids = [int(item['id'].split('-')[1]) for item in items]
        self.assertEqual(sorted(ids), sorted(int(i) for i in ROW_ID.findall(html)), '畫面上的列要與資料一致')
        return ids

    def test_rows_equal_cards_per_role(self):
        """每個角色在時程頁看到的工程＝卡片頁看到的工程（預設施工中、state=all 兩種都比）。"""
        for user in (self.boss_a, self.boss_b, self.leader_a, self.field_a, self.sup_leader, self.mgr):
            for params in ({}, {'state': 'all'}):
                for view in ('ratio', 'date'):
                    self.assertCountEqual(self._row_ids(user, view=view, **params), self._card_ids(user, **params),
                                          f'{user.login} {params} {view}')
        # 寫死的對照（不靠卡片頁）：營造廠 A 的老闆看不到只有 B 的工程，B 的老闆看不到 A 的
        self.assertNotIn(self.pb.id, self._row_ids(self.boss_a, state='all'))
        self.assertIn(self.pa.id, self._row_ids(self.boss_a, state='all'))
        self.assertNotIn(self.pa.id, self._row_ids(self.boss_b, state='all'))
        self.assertIn(self.pb.id, self._row_ids(self.boss_b, state='all'))

    @freeze_time(ind.FROZEN_NOW)
    def test_row_of_a_real_project(self):
        vals, html = self._timeline(self.boss_a)
        rows = {item['id']: item for item in vals['chart']['groups'][0]['rows']}
        pa = rows[f'project-{self.pa.id}']
        # PA：契約 2026-11-02～11-30；工程名稱是帶 HTML 的字串，畫面上要跳脫
        self.assertEqual([mark['key'] for mark in pa['bars'] if not mark['thin']][0], 'contract')
        self.assertIn('契約 2026/11/02～2026/11/30', pa['sublabel'])
        self.assertEqual(pa['url'], f'/construction/{self.pa.id}/timeline')
        self.assertIn(f'href="/construction/{self.pa.id}/timeline"', html)
        self.assertNotIn(ind.EVIL_NAME, html, '工程名稱要跳脫')
        # 時間軸涵蓋 2015 開工的那個工程（今天往前 20 年以內），預設用「季」
        self.assertEqual(vals['chart']['zoom'], 'quarter')
        self.assertEqual(vals['chart']['range_start'], '2015-03-01')
        self.assertIn('cy-tl-k-planned', html)

    @require_totp
    def test_blocked_accounts_get_reason_and_no_rows(self):
        for user, needle in ((self.blank, '範圍公司'), (self.mgr_nototp, '兩步驟驗證')):
            vals, html = self._timeline(user)
            self.assertIsNotNone(vals, f'{user.login}：不能被導走或報錯')
            self.assertEqual(vals['chart']['row_count'], 0, user.login)
            self.assertIn(needle, vals['blocked_message'], user.login)
            self.assertIn(vals['blocked_message'], html)
            self.assertIn('看不到工程（原因見上方）', html)
            self.assertNotIn('data-row=', html)

    def test_no_projects_says_so(self):
        vals, html = self._timeline(self.field_a)
        self.assertFalse(vals['blocked_message'])
        self.assertIn('目前沒有符合條件的工程', html)
        self.assertNotIn('cy-tl-scroll', html)

    def test_pagination_and_links_keep_filter_and_zoom(self):
        with patch.object(dash_ctrl, 'TIMELINE_ROWS_PER_PAGE', 2):
            seen = []
            for page in (1, 2, 3):
                vals, html = self._timeline(self.boss_a, state='all', page=page, zoom='week')
                self.assertEqual((vals['page'], vals['pages'], vals['total']), (page, 3, 6))
                seen += [int(i) for i in ROW_ID.findall(html)]
            self.assertCountEqual(seen, [p.id for p in (self.pa, self.ps, self.pr, self.pe, self.pn, self.pt)])
            vals, html = self._timeline(self.boss_a, state='all', page=2, zoom='week')
            # 換頁保留篩選與刻度；換刻度保留篩選與頁碼
            self.assertIn('href="/construction/dashboard/timeline?state=all&amp;view=date&amp;zoom=week&amp;page=3"', html)
            self.assertIn('href="/construction/dashboard/timeline?state=all&amp;page=2&amp;view=date&amp;zoom=month"', html)
            # 換看法保留篩選與頁碼；百分比看法換頁也留在百分比
            self.assertIn('href="/construction/dashboard/timeline?state=all&amp;page=2&amp;view=ratio"', html)
            ratio_html = self._timeline(self.boss_a, view='ratio', state='all', page=2)[1]
            self.assertIn('href="/construction/dashboard/timeline?state=all&amp;view=ratio&amp;page=3"', ratio_html)
            self.assertEqual(self._timeline(self.boss_a, state='all', page=999)[0]['page'], 3)
            self.assertEqual(self._timeline(self.boss_a, state='all', page='abc')[0]['page'], 1)
        self.assertEqual(self._timeline(self.boss_a, zoom='nonsense')[0]['chart']['zoom'], 'quarter')

    def test_tabs_link_the_two_pages(self):
        _vals, cards_html = self._dashboard(self.boss_a)
        _vals, timeline_html = self._timeline(self.boss_a)
        for html in (cards_html, timeline_html):
            self.assertIn('href="/construction/dashboard/timeline"', html)
            self.assertIn('href="/construction/dashboard"', html)
        current = re.compile(r'<a href="([^"]+)"[^>]*aria-current="page"')
        self.assertEqual(current.findall(cards_html), ['/construction/dashboard'])
        self.assertEqual(current.findall(timeline_html), ['/construction/dashboard/timeline'])

    @freeze_time(ind.FROZEN_NOW)
    def test_ratio_is_the_default_view_and_draws_real_numbers(self):
        """沒帶 view（或帶不認得的）＝百分比。畫面上的寬度與文字＝同一組儀表板欄位，跟後台、卡片頁同一個數字。"""
        for view in (None, 'nonsense'):
            vals, html = self._timeline(self.boss_a, view=view)
            self.assertEqual(vals['view'], 'ratio')
        self.assertNotIn('cy-tl-scroll', html, '百分比看法不用左右滑')
        self.assertNotIn(ind.EVIL_NAME, html, '工程名稱要跳脫')
        self.assertIn(f'href="/construction/{self.pa.id}/timeline"', html)
        rows = {item['id']: item for item in vals['ratio_rows']}
        pa = rows[f'project-{self.pa.id}']
        project = self.pa.with_user(self.boss_a)
        elapsed, total = project.dash_workday_elapsed, project.dash_workday_total
        self.assertEqual((elapsed, total), (4, 21), '前提：PA 的工作天與總覽頁那一份相同')
        self.assertEqual(pa['duration']['elapsed'], round(4 / 21 * 100, 2))
        self.assertTrue(pa['duration']['text'].startswith('已過 19.0%　第 4／21 工作天，剩 17 工作天'), pa['duration']['text'])
        self.assertIn(f"width:{pa['duration']['elapsed']}%", html)
        self.assertEqual((pa['progress']['planned'], pa['progress']['actual']),
                         (round(ind.PA_PLANNED_TODAY, 2), round(ind.PA_ACTUAL_TODAY, 2)))

    @require_totp
    def test_ratio_blocked_accounts_get_reason_and_no_rows(self):
        for user, needle in ((self.blank, '範圍公司'), (self.mgr_nototp, '兩步驟驗證')):
            vals, html = self._timeline(user, view='ratio')
            self.assertEqual((vals['ratio_rows'], vals['row_count']), ([], 0), user.login)
            self.assertIn(needle, vals['blocked_message'], user.login)
            self.assertIn('看不到工程（原因見上方）', html)
            self.assertNotIn('data-row=', html)


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestPortalDashboardRatioRow(TransactionCase):
    """百分比看法的一列（純整理，不讀資料庫）。期望值照替身的日期用手算。"""

    def _row(self, **vals):
        base = {'dash_workday_state': 'ok', 'dash_workday_elapsed': 30, 'dash_workday_total': 80, 'dash_workday_remaining': 50,
                'dash_workday_note': '', 'contract_amount': 1000.0, 'dash_estimate_cum_percent': 25.0}
        return ConstructionDashboard._ratio_row(_fake_project(**dict(base, **vals)), STATE_LABELS, TODAY)

    def test_bars_and_texts(self):
        item = self._row()
        # 起算日＝實際開工 09-03；到原完工 11-30 共 89 天、到展延後 12-31 共 120 天 → 展延從 74.17% 開始
        self.assertEqual(item['duration'], {'ok': True, 'elapsed': 37.5, 'extension_from': 74.17,
                                            'text': '已過 37.5%　第 30／80 工作天，剩 50 工作天'})
        self.assertEqual(item['progress'], {'ok': True, 'planned': 50.0, 'actual': 40.0, 'estimate': 25.0,
                                            'text': '預定 50.0%　實際 40.0%　落後 10.0%　已估驗 25.0%'})
        self.assertEqual((item['start_label'], item['end_label']), ('2026/09/03', '2026/12/31'))

    def test_elapsed_bar_does_not_hide_the_extension(self):
        """已過工期的綠條上下縮窄：進入展延期後，底下的展延還看得到（同電腦版）。"""
        with file_open('construction_company_dashboard/static/src/portal/dashboard.css') as stream:
            self.assertIn('.cy-dash .cy-ratio-fill.cy-ratio-k-elapsed { top: 3px; bottom: 3px; }', stream.read())

    def test_extension_starts_from_the_same_day_as_elapsed(self):
        # 沒填實際開工：從契約開工 09-01 算，91／122 天
        self.assertEqual(self._row(actual_start_date=False)['duration']['extension_from'], 74.59)
        self.assertEqual(self._row(actual_start_date=date(2026, 12, 5))['duration']['extension_from'], 0.0, '開工比原完工還晚')
        self.assertIsNone(self._row(original_contract_end_date=False)['duration']['extension_from'])

    def test_over_100_stays_on_the_scale_but_text_tells(self):
        item = self._row(dash_workday_elapsed=100, dash_workday_remaining=0, dash_workday_note='超過 20 工作天',
                         dash_progress_actual=120.0, dash_estimate_cum_percent=130.0)
        self.assertEqual((item['duration']['elapsed'], item['progress']['actual'], item['progress']['estimate']), (100.0,) * 3)
        self.assertEqual(item['duration']['text'], '已過 125.0%　第 100／80 工作天（超過 20 工作天）')
        self.assertIn('已估驗 130.0%', item['progress']['text'])

    def test_unreadable_parts_say_why_not_zero(self):
        for vals, reason in (({'dash_denied_keys': 'progress,estimate'}, '無權限查看'), ({'dash_has_schedule': False}, '未建進度表')):
            item = self._row(dash_progress_planned=0.0, dash_progress_actual=0.0, dash_progress_variance=0.0, **vals)
            self.assertFalse(item['progress']['ok'])
            self.assertTrue(item['progress']['text'].startswith(reason), item['progress']['text'])
            self.assertNotIn('0.0%', item['progress']['text'])
        self.assertNotIn('已估驗', self._row(dash_denied_keys='estimate')['progress']['text'], '看不到估驗的整段不寫')
        self.assertIn('已估驗：未填契約金額', self._row(contract_amount=0.0)['progress']['text'])
        missing = self._row(dash_workday_state='no_calendar', dash_workday_note='缺 2027 年政府辦公日曆')
        self.assertEqual((missing['duration']['ok'], missing['duration']['text']), (False, '缺 2027 年政府辦公日曆'))
