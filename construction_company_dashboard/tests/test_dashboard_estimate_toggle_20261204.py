# -*- coding: utf-8 -*-
"""總覽頁估驗金額「本月｜累計」切換（2026-12-04，淞源 1126 清單 m1126-30：兩個都要看，用切換的）。

切換本身在瀏覽器裡（overview.js／overview.xml），這裡鎖住它靠的三件事：
* 切換的兩種各對到一個後端合計鍵，後端真的回這兩個鍵、而且都帶金額（鍵改名或拿掉時這裡先紅）。
* 合計那一行只剩一項「估驗」（原本本月、累計各一項同時顯示），工程列表那一格的第二個數字跟著切換。
* 不動的：工程列讀的欄位兩個都還在；單一工程頁照舊兩個都列。
畫面實際切換的結果用瀏覽器實測（合計數字、工程列表那一格、重新整理後記得上次選的）。
"""
import os
import re

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

MODULE = 'construction_company_dashboard'
PAGE_DIR = os.path.join('static', 'src', 'dashboard_page')
EXPECTED_MODES = {'month': 'month_estimate', 'cum': 'estimate_cum'}   # 切換鍵 → 後端合計鍵
DEFAULT_MODE_CONST = 'EST_MODE_CUM'                                    # 預設累計（使用者 12-04 點頭的提案）
OLD_FIXED_CUM_CELL = '累計 <t t-esc="formatAmount(row.estimate.cum)"/>'  # 改版前工程列表那一格寫死累計


def read_page(name):
    with open(os.path.join(get_module_path(MODULE), PAGE_DIR, name), encoding='utf-8') as handle:
        return handle.read()


def js_block(text, opening):
    """從 `const X = [` 到對應的 `];`（常數陣列）。找不到就報錯，不回空字串。"""
    start = text.index(opening)
    return text[start:text.index('];', start)]


@tagged('post_install', '-at_install', MODULE)
class TestEstimateModeToggle(TransactionCase):

    def test_modes_map_to_backend_kpis_with_amount(self):
        js = read_page('overview.js')
        const = dict(re.findall(r'const (EST_MODE_(?:MONTH|CUM)) = "([a-z]+)";', js))
        pairs = re.findall(r'\{ key: (EST_MODE_[A-Z]+), label: "([^"]+)", kpi: "([a-z_]+)" \}', js_block(js, 'const EST_MODES = ['))
        self.assertEqual({const[name]: kpi for name, _label, kpi in pairs}, EXPECTED_MODES)
        self.assertEqual([label for _name, label, _kpi in pairs], ['本月', '累計'])
        kpis = self.env['project.project'].with_context(active_test=False).get_dash_company_kpis()['kpis']
        for kpi_key in EXPECTED_MODES.values():
            self.assertIn(kpi_key, kpis, '後端合計少了 %s：切換的一邊會整項消失' % kpi_key)
            self.assertIn('amount', kpis[kpi_key], '%s 沒帶金額' % kpi_key)
            self.assertEqual(kpis[kpi_key]['key'], kpi_key)

    def test_default_mode_is_cumulative_and_choice_is_remembered(self):
        js = read_page('overview.js')
        self.assertIn('const EST_MODE_DEFAULT = %s;' % DEFAULT_MODE_CONST, js)
        self.assertIn('browser.localStorage.getItem(EST_MODE_STORAGE_KEY)', js)
        self.assertIn('browser.localStorage.setItem(EST_MODE_STORAGE_KEY, key)', js)

    def test_summary_line_has_one_estimate_item_with_toggle(self):
        js = read_page('overview.js')
        line = js_block(js, 'const LINE_KPIS = [')
        self.assertEqual(line.count('EST_LINE_SLOT'), 1, '合計那一行要剛好一項估驗')
        for kpi_key in EXPECTED_MODES.values():
            self.assertNotIn(kpi_key, line, '本月、累計不再各佔一項（同時顯示）')
        xml = read_page('overview.xml')
        start = xml.index('o_dash_kpi_line')
        block = xml[start:xml.index('DashTodoNews', start)]
        self.assertIn('t-foreach="estModes"', block)
        self.assertIn('t-on-click="() => this.setEstMode(mode.key)"', block)
        self.assertIn('t-att-aria-pressed', block, '切換鈕要讓報讀軟體知道哪一顆是選中的')

    def test_project_row_amount_follows_toggle(self):
        xml = read_page('overview.xml')
        start = xml.index('data-label="最近一期估驗"')
        cell = xml[start:xml.index('</div>', xml.index('o_dash_est_sum', start))]
        self.assertIn('formatAmount(estRowAmount(row))', cell)
        self.assertIn('t-esc="estMode.label"', cell, '數字前面要寫明是本月還是累計')
        self.assertNotIn(OLD_FIXED_CUM_CELL, xml)
        js = read_page('overview.js')
        self.assertIn('return this.est.mode === EST_MODE_MONTH ? row.estimate.month : row.estimate.cum;', js)

    def test_untouched_parts(self):
        """不動的：工程列兩個金額欄位都還在讀；單一工程頁（明細頁）照舊兩個都列。"""
        common = read_page('dash_common.js')
        for field in ('dash_estimate_cum_amount', 'dash_estimate_month_amount'):
            self.assertIn('%s: {}' % field, common)
        self.assertIn('cum: record.dash_estimate_cum_amount || 0', common)
        self.assertIn('month: record.dash_estimate_month_amount || 0', common)
        project_xml = read_page('project.xml')
        self.assertIn('<span>累計估驗</span>', project_xml)
        self.assertIn('<span>本月估驗</span>', project_xml)
        self.assertNotIn('setEstMode', project_xml)
