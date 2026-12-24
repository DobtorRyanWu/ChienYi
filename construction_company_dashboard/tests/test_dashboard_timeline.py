# -*- coding: utf-8 -*-
"""公司儀表板「施工進度表」頁（2026-12-24 以前叫「工程時程」；2026-12-01，使用者：把甘特圖加進工程管理系統）。

這一頁沒有新的後端方法（用核心 web_search_read 讀工程欄位），所以斷言放在「頁面要用的東西真的都在」：
資源有登記而且檔案存在、要讀的欄位都在模型上、排序字串 ORM 收得下、總覽抬頭有入口。
漏任何一項，使用者看到的是整個後台白畫面（資源包編不起來）或按鈕點了沒反應。
"""
import os
import re

from freezegun import freeze_time

from odoo.modules.module import get_manifest, get_module_path
from odoo.tests import TransactionCase, tagged

from ..models.method_gate import DASHBOARD_METHODS
from .test_dashboard_indicators import FROZEN_NOW, DashIndicatorCase

MODULE = 'construction_company_dashboard'
PROGRESS_MODULE = 'construction_progress'
BACKEND_BUNDLE = 'web.assets_backend'
PAGE_DIR = os.path.join('static', 'src', 'dashboard_page')
CHART_DIR = os.path.join('static', 'src', 'components', 'timeline_chart')
PAGE_ASSETS = ('timeline.scss', 'timeline.js', 'timeline.xml')
CHART_ASSETS = ('timeline_chart.scss', 'timeline_utils.js', 'timeline_chart.js', 'timeline_chart.xml')
BASE_STYLE = 'dashboard_page.scss'       # timeline.scss 用它定義的顏色變數，要排在它後面
PAGE_TAG = 'company_dashboard_timeline'
SPEC_BLOCK = re.compile(r'TIMELINE_ROW_SPECIFICATION\s*=\s*\{(.*?)\n\};', re.S)
SPEC_KEY = re.compile(r'^\s*([a-z_]+)\s*:', re.M)
ORDER_CONST = re.compile(r'TIMELINE_ROW_ORDER\s*=\s*"([^"]+)"')
MIN_SPEC_FIELDS = 10                     # 掃描器要真的掃到東西：規格至少這麼多欄
# 工期那一條的文字「第幾／共幾工作天，剩幾工作天」要讀的欄位（2026-12-21 每個工程兩條：工期、進度）
WORKDAY_FIELDS = ('dash_workday_elapsed', 'dash_workday_total', 'dash_workday_remaining',
                  'dash_workday_note', 'dash_workday_state')
# 進度那一條上的「已估驗」圓點與文字要讀的欄位（2026-12-21：累計估驗金額占契約金額）
ESTIMATE_FIELDS = ('contract_amount', 'currency_id', 'dash_estimate_cum_amount', 'dash_estimate_cum_percent')
TEST_CONTRACT_AMOUNT = 1000.0
FULL_PERCENT = 100.0
SAMPLE_LIMIT = 3


def _read(module, *parts):
    with open(os.path.join(get_module_path(module), *parts), encoding='utf-8') as handle:
        return handle.read()


@tagged('post_install', '-at_install', MODULE)
class TestDashboardTimeline(TransactionCase):

    def _assert_assets(self, module, folder, names):
        bundle = get_manifest(module)['assets'][BACKEND_BUNDLE]
        for name in names:
            path = '/'.join([module] + folder.split(os.sep) + [name])
            self.assertIn(path, bundle, f'{module} 的 {BACKEND_BUNDLE} 沒有登記 {name}')
            self.assertTrue(os.path.isfile(os.path.join(get_module_path(module), folder, name)), f'檔案不存在：{path}')
        return bundle

    def test_timeline_assets_registered_and_exist(self):
        bundle = self._assert_assets(MODULE, PAGE_DIR, PAGE_ASSETS)
        prefix = '/'.join([MODULE] + PAGE_DIR.split(os.sep))
        self.assertLess(bundle.index(f'{prefix}/{BASE_STYLE}'), bundle.index(f'{prefix}/timeline.scss'),
                        'timeline.scss 用 dashboard_page.scss 的顏色變數，要排在它後面')
        self._assert_assets(PROGRESS_MODULE, CHART_DIR, CHART_ASSETS)

    def _specification(self):
        match = SPEC_BLOCK.search(_read(MODULE, PAGE_DIR, 'timeline.js'))
        if not match:
            self.fail('timeline.js 要有 TIMELINE_ROW_SPECIFICATION')
        names = SPEC_KEY.findall(match.group(1))
        self.assertGreaterEqual(len(names), MIN_SPEC_FIELDS, f'只掃到 {names}')
        return names

    def test_row_specification_fields_exist_on_project(self):
        fields = self.env['project.project']._fields
        for name in self._specification():
            self.assertIn(name, fields, f'工程時程頁要讀的欄位 {name} 不在 project.project 上')

    def test_row_specification_and_order_work_with_web_search_read(self):
        """照頁面實際的呼叫方式讀一次：規格或排序字串寫錯，頁面只會顯示「讀取失敗」。"""
        order = ORDER_CONST.search(_read(MODULE, PAGE_DIR, 'timeline.js'))
        if not order:
            self.fail('timeline.js 要有 TIMELINE_ROW_ORDER')
        names = self._specification()
        result = self.env['project.project'].web_search_read(
            [('active', '=', True)], specification={name: {} for name in names},
            limit=SAMPLE_LIMIT, order=order.group(1))
        self.assertIn('records', result)
        self.assertIn('length', result)
        for record in result['records']:
            for name in names:
                self.assertIn(name, record)

    def test_row_specification_reads_workday_fields(self):
        """工期那一條的數字用後端現成的工作天欄位：規格漏了任何一個，那一條旁邊只會寫 0 或空白。"""
        names = self._specification()
        for name in WORKDAY_FIELDS:
            self.assertIn(name, names, f'工程時程頁的規格沒有讀 {name}，工期那一條寫不出工作天')

    def test_row_specification_reads_estimate_fields(self):
        """已估驗那一點用後端的占比與金額：規格漏了任何一個，圓點不畫、旁邊的字寫成「未填契約金額」或 0%。"""
        names = self._specification()
        for name in ESTIMATE_FIELDS:
            self.assertIn(name, names, f'工程時程頁的規格沒有讀 {name}，已估驗那一點畫不出來')

    def test_amount_percent_guards_missing_contract_amount(self):
        """占比的分母是契約金額：沒填、0、負數一律給 0（畫面另外寫「未填契約金額」），不除以零。"""
        Project = self.env['project.project']
        self.assertAlmostEqual(Project._dash_amount_percent(250.0, TEST_CONTRACT_AMOUNT), 25.0)
        self.assertAlmostEqual(Project._dash_amount_percent(1500.0, TEST_CONTRACT_AMOUNT), 150.0, msg='超過契約金額照實算，不壓在 100')
        for missing in (0, 0.0, False, None, -1.0):
            self.assertEqual(Project._dash_amount_percent(250.0, missing), 0.0, repr(missing))
        self.assertEqual(Project._dash_amount_percent(False, TEST_CONTRACT_AMOUNT), 0.0)

    def test_overview_has_entry_and_page_is_registered(self):
        self.assertIn(f'TIMELINE_PAGE_TAG = "{PAGE_TAG}"', _read(MODULE, PAGE_DIR, 'dash_common.js'))
        self.assertIn('t-on-click="openTimeline"', _read(MODULE, PAGE_DIR, 'overview.xml'), '總覽抬頭要有「施工進度表」按鈕')
        self.assertIn('tag: TIMELINE_PAGE_TAG', _read(MODULE, PAGE_DIR, 'overview.js'))
        self.assertRegex(_read(MODULE, PAGE_DIR, 'timeline.js'),
                         r'registry\.category\("actions"\)\.add\(TIMELINE_PAGE_TAG,')

    def test_page_is_named_construction_progress_table(self):
        """1223 會議老闆：「表頭應該叫做施工進度表」「因為它是送審資料」。按鈕、頁名、麵包屑、手機分頁都要是這個名稱，
        使用者看得到的地方不留「工程時程」（單一工程的手機時程頁是另一頁，不在這裡）。"""
        self.assertIn('TIMELINE_PAGE_NAME = "施工進度表"', _read(MODULE, PAGE_DIR, 'dash_common.js'))
        self.assertIn('<h1>施工進度表</h1>', _read(MODULE, PAGE_DIR, 'timeline.xml'))
        self.assertIn('/>施工進度表</button>', _read(MODULE, PAGE_DIR, 'overview.xml'))
        self.assertIn('name: TIMELINE_PAGE_NAME', _read(MODULE, PAGE_DIR, 'overview.js'))
        self.assertIn('setDisplayName(TIMELINE_PAGE_NAME)', _read(MODULE, PAGE_DIR, 'timeline.js'))
        for xmlid in ('portal_company_dashboard_tabs', 'portal_company_dashboard_timeline'):
            arch = self.env.ref(f'{MODULE}.{xmlid}').arch
            self.assertIn('施工進度表', arch, xmlid)
            self.assertNotIn('工程時程', arch, xmlid)

    def test_ratio_view_is_default_and_date_view_stays(self):
        """1223 會議老闆：「用無因次化百分之百把它拉齊」→ 預設百分比；原本照日期的那一張留著可以切。"""
        script, template = _read(MODULE, PAGE_DIR, 'timeline.js'), _read(MODULE, PAGE_DIR, 'timeline.xml')
        self.assertRegex(script, r'\? stored : VIEW_RATIO;', '沒選過的人看到的要是百分比')
        self.assertIn('t-if="isRatioView"', template)
        self.assertIn('<TimelineChart t-else=""', template)
        for bar in ('contract', 'elapsed', 'progress_scale', 'progress_planned', 'progress_actual'):
            self.assertIn(f'data-bar="{bar}"', template)
        self.assertIn('data-marker="estimate"', template)


MISSING_PROJECT_ID = 2 ** 31 - 1         # 不存在的工程 id
STAFF_ONLY_LANE = 'acceptance'           # 驗收與保固：受限帳號不出現（construction_portal project_timeline.py）
ACCEPTANCE_MODEL = 'acceptance.final'    # construction_acceptance（選裝）


@tagged('post_install', '-at_install', MODULE)
class TestDashboardProjectTimeline(DashIndicatorCase):
    """單一工程頁的「時程」卡片（甘特圖第二段，2026-12-01）：後台入口 get_dash_project_timeline。

    泳道內容的細節在 construction_portal 的 tests/test_project_timeline.py；這裡鎖住入口的三件事：
    方法在閘門清單（營造廠主管、角色帳號才叫得到）、別家的工程回無權限（不是空的時程）、
    受限帳號拿不到驗收與保固那條泳道。夾具：PA 是 A 的工程、PB 只有 B；mgr 是 A 的營造廠主管。
    """

    def _timeline(self, user, project_id):
        self.env.invalidate_all()
        return self._as(user, self.env['project.project']).get_dash_project_timeline(project_id)

    def test_new_methods_are_in_the_method_gate(self):
        self.assertIn(('project.project', 'get_dash_project_timeline'), DASHBOARD_METHODS)
        self.assertIn(('project.project', 'get_progress_bar_data'), DASHBOARD_METHODS)

    @freeze_time(FROZEN_NOW)
    def test_timeline_page_read_returns_workday_numbers(self):
        """照工程時程頁的讀法（web_search_read＋頁面的規格）讀 PA：工作天三個數字就是總覽頁那一份（4／21，剩 17）。"""
        names = SPEC_KEY.findall(SPEC_BLOCK.search(_read(MODULE, PAGE_DIR, 'timeline.js')).group(1))
        self.env.invalidate_all()
        result = self._as(self.sup, self.env['project.project']).web_search_read(
            [('id', '=', self.pa.id)], specification={name: {} for name in names})
        self.assertEqual(len(result['records']), 1)
        record = result['records'][0]
        self.assertEqual(
            (record['dash_workday_elapsed'], record['dash_workday_total'], record['dash_workday_remaining'],
             record['dash_workday_state']), (4, 21, 17, 'ok'))

    def _page_row(self, user, project):
        """照工程時程頁的讀法讀一個工程（web_search_read＋頁面自己的規格）。"""
        names = SPEC_KEY.findall(SPEC_BLOCK.search(_read(MODULE, PAGE_DIR, 'timeline.js')).group(1))
        self.env.invalidate_all()
        result = self._as(user, self.env['project.project']).web_search_read(
            [('id', '=', project.id)], specification={name: {} for name in names})
        self.assertEqual(len(result['records']), 1)
        return result['records'][0]

    @freeze_time(FROZEN_NOW)
    def test_timeline_page_read_returns_estimate_percent(self):
        """已估驗＝累計估驗金額（草稿以外，與總覽頁同一份）÷ 契約金額。PA：10/15、11/03 兩期算，11/04 草稿不算。"""
        self.pa.sudo().write({'contract_amount': TEST_CONTRACT_AMOUNT})
        self.assertAlmostEqual(self.pa.contract_amount, TEST_CONTRACT_AMOUNT, msg='前提：契約金額寫得進去')
        cumulative = self.est['oct'].subtotal + self.est['nov3'].subtotal
        self.assertGreater(cumulative, 0, '前提：有估驗金額（防恆真）')
        self.assertGreater(self.est['nov4'].subtotal, 0, '前提：草稿那期也有金額，算進去數字會不一樣')
        record = self._page_row(self.sup, self.pa)
        self.assertAlmostEqual(record['dash_estimate_cum_amount'], cumulative)
        self.assertAlmostEqual(record['dash_estimate_cum_percent'], cumulative / TEST_CONTRACT_AMOUNT * FULL_PERCENT, places=2)
        self.assertNotIn('estimate', (record['dash_denied_keys'] or '').split(','))

    @freeze_time(FROZEN_NOW)
    def test_timeline_page_estimate_no_access_reads_zero_and_is_marked(self):
        """估驗讀不到的帳號：這一頁照樣讀得出來（不整頁掛掉），占比是 0 而且標在無權限裡——畫面據此不顯示那一點。"""
        self.pa.sudo().write({'contract_amount': TEST_CONTRACT_AMOUNT})
        self.env['ir.model.access'].sudo().search([('model_id.model', '=', 'payment.estimate')]).unlink()
        self.env.registry.clear_cache()
        record = self._page_row(self.sup, self.pa)
        self.assertIn('estimate', (record['dash_denied_keys'] or '').split(','))
        self.assertEqual((record['dash_estimate_cum_amount'], record['dash_estimate_cum_percent']), (0.0, 0.0))
        self.assertEqual(record['dash_workday_state'], 'ok', '別的指標照常')

    @freeze_time(FROZEN_NOW)
    def test_supervisor_gets_lanes_with_contract_duration(self):
        data = self._timeline(self.sup, self.pa.id)
        self.assertEqual((data['status'], data['today'], data['project']['id']), ('ok', '2026-11-05', self.pa.id))
        lanes = {lane['key']: lane for lane in data['lanes']}
        # PA 契約 2026-11-02～11-30（夾具）：工期泳道一條契約橫條
        contract = lanes['duration']['rows'][0]
        self.assertEqual([(bar['key'], bar['start'], bar['end']) for bar in contract['bars']],
                         [('contract', '2026-11-02', '2026-11-30')])
        if ACCEPTANCE_MODEL in self.env:
            self.assertIn(STAFF_ONLY_LANE, lanes, '監造方看得到驗收與保固泳道')

    @freeze_time(FROZEN_NOW)
    def test_restricted_manager_own_project_has_no_acceptance_lane(self):
        data = self._timeline(self.mgr, self.pa.id)
        self.assertEqual(data['status'], 'ok')
        keys = [lane['key'] for lane in data['lanes']]
        self.assertIn('duration', keys)
        self.assertNotIn(STAFF_ONLY_LANE, keys)

    @freeze_time(FROZEN_NOW)
    def test_foreign_or_missing_project_is_no_access_not_empty(self):
        for project_id in (self.pb.id, MISSING_PROJECT_ID):
            data = self._timeline(self.mgr, project_id)
            self.assertEqual((data['status'], data['lanes'], data['project']), ('no_access', None, None), project_id)
        self.assertEqual(self._timeline(self.sup, 'abc')['status'], 'error')


TASK_SCHEDULE_MENU = 'construction_progress.menu_progress_task_schedule'
TASK_SCHEDULE_TAG = 'progress_task_schedule'


@tagged('post_install', '-at_install', MODULE)
class TestDashboardTaskSchedule(DashIndicatorCase):
    """契約工項施工時程（甘特圖第三段，2026-12-01）在受限帳號這一側：看得到、不能改。

    畫面與資料在 construction_progress（tests/test_task_schedule_20261201.py）；這裡鎖住公司儀表板管的三件事：
    讀資料的方法在閘門清單、新選單在後台角色帳號的選單白名單、營造廠主管讀得到自己工程的資料但 can_edit 是 False，
    而且繞過畫面直接改預定日期會被拒絕。
    """

    def test_method_is_gated_and_menu_is_in_role_allowlist(self):
        from ..models.ir_ui_menu import ROLE_MENU_XMLIDS
        self.assertIn(('project.project', 'get_task_schedule_data'), DASHBOARD_METHODS)
        self.assertNotIn(('project.task', 'set_planned_dates'), DASHBOARD_METHODS, '寫入的方法不放行給受限帳號')
        self.assertIn(TASK_SCHEDULE_MENU, ROLE_MENU_XMLIDS)
        menu = self.env.ref(TASK_SCHEDULE_MENU)
        self.assertEqual((menu.action._name, menu.action.tag), ('ir.actions.client', TASK_SCHEDULE_TAG))

    def test_restricted_manager_reads_but_cannot_edit(self):
        from odoo.exceptions import AccessError
        task = self.env['project.task'].create({'name': 'DASHB 施工時程工項', 'project_id': self.pa.id, 'item_no': '9'})
        self.env.flush_all()
        self.env.invalidate_all()
        data = self._as(self.mgr, self.pa).get_task_schedule_data()
        self.assertIs(data['can_edit'], False)
        self.assertIn(task.id, [row['id'] for row in data['tasks']], '自己工程的工項讀得到')
        with self.assertRaises(AccessError):
            task.with_user(self.mgr).set_planned_dates('2026-12-01', '2026-12-10')
        self.env.invalidate_all()
        self.assertFalse(task.planned_date_start, '被拒絕之後資料沒有被改')

