# -*- coding: utf-8 -*-
"""公司儀表板「工程時程」頁（2026-12-01，使用者：把甘特圖加進工程管理系統）。

這一頁沒有新的後端方法（用核心 web_search_read 讀工程欄位），所以斷言放在「頁面要用的東西真的都在」：
資源有登記而且檔案存在、要讀的欄位都在模型上、排序字串 ORM 收得下、總覽抬頭有入口。
漏任何一項，使用者看到的是整個後台白畫面（資源包編不起來）或按鈕點了沒反應。
"""
import os
import re

from odoo.modules.module import get_manifest, get_module_path
from odoo.tests import TransactionCase, tagged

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

    def test_overview_has_entry_and_page_is_registered(self):
        self.assertIn(f'TIMELINE_PAGE_TAG = "{PAGE_TAG}"', _read(MODULE, PAGE_DIR, 'dash_common.js'))
        self.assertIn('t-on-click="openTimeline"', _read(MODULE, PAGE_DIR, 'overview.xml'), '總覽抬頭要有「工程時程」按鈕')
        self.assertIn('tag: TIMELINE_PAGE_TAG', _read(MODULE, PAGE_DIR, 'overview.js'))
        self.assertRegex(_read(MODULE, PAGE_DIR, 'timeline.js'),
                         r'registry\.category\("actions"\)\.add\(TIMELINE_PAGE_TAG,')
