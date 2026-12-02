# -*- coding: utf-8 -*-
"""手機工程時程頁（甘特圖第四段，使用者 2026-12-01：把甘特圖加進工程管理系統）。

* 版面換算（utils/timeline_layout.py）：橫條位置的百分比、只有一天的橫條、標記點、今日線、刻度、
  打錯年份的日期、早就完工的工程一開始捲到哪。期望值是照日曆用手算的，不是拿實作再算一次。
* 路由 /construction/<工程>/timeline：真實前台帳號跑真實路由，模板實際渲染成 HTML。
  看不到的工程導回 /my；以本人身分讀（不是提權）；營造方沒有驗收泳道、監造方有；名稱裡的 HTML 不會被執行。
* 靜態守則：樣式檔不寫色碼、只用前台既有的顏色變數（不新增）；每一種橫條都有顏色；一天的橫條有最小寬度；
  排法照後台（左邊名稱欄固定、層級比橫條高）；檔案都登記在 manifest。
"""
import json
import re
from datetime import date
from pathlib import Path
from unittest.mock import patch

from freezegun import freeze_time

from odoo.addons.website.tools import MockRequest
from odoo.modules.module import get_manifest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.models import project_timeline as tl
from odoo.addons.construction_portal.tests.dash_fixtures import (
    SUPERVISION_USER_VALS, contractor_project_vals, contractor_user_vals, make_contractor)
from odoo.addons.construction_portal.utils import timeline_layout as layout

MODULE = 'construction_portal'
MODULE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_BUNDLE = 'web.assets_frontend'
FIELD = 'construction_supervision_base.group_portal_user'
LEADER = 'construction_supervision_base.group_portal_leader'
FROZEN_NOW = '2026-11-05 04:00:00'       # UTC；台灣 2026-11-05 12:00
TODAY = date(2026, 11, 5)
DEFECT_MODEL = 'general.defect.improvement'
ACCEPTANCE_MODELS = ('acceptance.preliminary', 'acceptance.final')     # construction_acceptance（選裝）
# 夾具的日期都在 2026-09-01～12-31、今天 11-05：前後各留 14 天再對齊月份 → 時間軸 2026-08-01～2027-01-31，共 184 天
RANGE = ('2026-08-01', '2027-01-31')
RANGE_DAYS = 184
HOSTILE_TEXT = '<img src=x onerror=alert(1)>"\''
LANE_ATTR = re.compile(r'data-lane="([a-z_]+)"')
CSS_COMMENT = re.compile(r'/\*.*?\*/', re.S)
COLOR_LITERAL = re.compile(r'#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(')
KIND_CLASS = re.compile(r'\.cy-tl-k-([a-z]+)\s*\{')


def _group(rows):
    return [{'key': 'g', 'label': '工期', 'rows': rows}]


def _bars(chart):
    return {mark['key']: mark for mark in chart['groups'][0]['rows'][0]['bars']}


@tagged('post_install', '-at_install', 'construction_portal')
class TestTimelineLayout(TransactionCase):
    """版面換算：純函式，不碰資料。"""

    ROWS = [{'id': 'r', 'label': '契約', 'tracks': 2, 'bars': [
        {'key': 'contract', 'start': '2026-09-01', 'end': '2026-11-30', 'kind': 'planned',
         'tip': {'title': '契約工期', 'lines': [['契約開工', '2026/09/01'], ['工期', '122 天']]}},
        {'key': 'extension', 'start': '2026-12-01', 'end': '2026-12-31', 'kind': 'extension'},
        {'key': 'one_day', 'start': '2026-10-10', 'end': '2026-10-10', 'kind': 'actual', 'track': 1},
        {'key': 'backwards', 'start': '2026-10-10', 'end': '2026-10-01', 'kind': 'actual'},
        {'key': 'no_end', 'start': '2026-10-10', 'end': False, 'kind': 'actual'},
    ], 'markers': [{'key': 'done', 'date': '2026-10-18', 'kind': 'good'}]}]

    def test_bar_positions_are_percentages_of_the_whole_axis(self):
        chart = layout.layout_chart(_group(self.ROWS), TODAY, layout.ZOOM_MONTH)
        self.assertEqual((chart['range_start'], chart['range_end']), RANGE)
        # 月刻度一天 5 像素：184 天 → 920
        self.assertEqual(chart['width_px'], 920)
        bars = _bars(chart)
        # 09-01 是第 31 天（8 月 31 天之後）：31/184；09-01～11-30 共 91 天：91/184
        self.assertEqual((bars['contract']['left'], bars['contract']['width']), (16.8478, 49.4565))
        self.assertEqual(bars['contract']['style'], 'left:16.8478%;width:49.4565%')
        # 12-01 是第 122 天：122/184；12 月 31 天：31/184
        self.assertEqual((bars['extension']['left'], bars['extension']['width']), (66.3043, 16.8478))
        # 起訖含當天：只有一天的橫條寬度是 1/184，不是 0
        self.assertEqual((bars['one_day']['left'], bars['one_day']['width'], bars['one_day']['track']),
                         (38.0435, 0.5435, 1))
        # 結束早於開始、沒有結束日：畫不出來，不列
        self.assertNotIn('backwards', bars)
        self.assertNotIn('no_end', bars)
        # 標記點在那一天的正中間：10-18 是第 78 天 →（78＋0.5）/184
        self.assertEqual(chart['groups'][0]['rows'][0]['markers'][0]['left'], 42.663)
        # 今日線：11-05 是第 96 天 →（96＋0.5）/184；一開始就捲到今天（那一天的右緣 97/184）
        self.assertEqual((chart['today']['left'], chart['today']['label']), (52.4457, '2026/11/05'))
        self.assertEqual(chart['focus'], 52.7174)

    def test_tip_is_text_for_title_and_json_for_the_tap_panel(self):
        bars = _bars(layout.layout_chart(_group(self.ROWS), TODAY))
        self.assertEqual(bars['contract']['title'], '契約工期，契約開工 2026/09/01，工期 122 天')
        self.assertEqual(json.loads(bars['contract']['tip']),
                         {'title': '契約工期', 'lines': [['契約開工', '2026/09/01'], ['工期', '122 天']]})
        self.assertEqual((bars['extension']['title'], bars['extension']['tip']), ('', False))

    def test_zoom_changes_width_and_header_not_positions(self):
        by_zoom = {zoom: layout.layout_chart(_group(self.ROWS), TODAY, zoom) for zoom in layout.ZOOM_ORDER}
        self.assertEqual({zoom: chart['width_px'] for zoom, chart in by_zoom.items()},
                         {'week': 2576, 'month': 920, 'quarter': 331})       # 184 天 × 14／5／1.8
        self.assertEqual({_bars(chart)['contract']['style'] for chart in by_zoom.values()},
                         {'left:16.8478%;width:49.4565%'}, '換刻度只改整條時間軸的寬度，橫條的百分比不變')
        week, month, quarter = (by_zoom[zoom]['header'] for zoom in layout.ZOOM_ORDER)
        self.assertEqual([cell['label'] for cell in week['top']],
                         ['2026年8月', '2026年9月', '2026年10月', '2026年11月', '2026年12月', '2027年1月'])
        # 2026-08-01 是星期六：第一格只有 2 天（太窄不寫字），第一個星期一是 8/3
        self.assertEqual([cell['label'] for cell in week['bottom']][:3], ['', '8/3', '8/10'])
        self.assertEqual([cell['label'] for cell in month['top']], ['2026', '2027'])
        self.assertEqual([cell['label'] for cell in month['bottom']], ['8月', '9月', '10月', '11月', '12月', '1月'])
        self.assertEqual([cell['label'] for cell in quarter['bottom']], ['Q3', 'Q4', 'Q1'])
        # 下層每一格一條格線；和上層對齊的那幾條是粗線（月刻度：8 月的開頭、2027 的開頭）
        self.assertEqual([line['major'] for line in by_zoom['month']['gridlines']],
                         [True, False, False, False, False, True])

    def test_unknown_zoom_falls_back(self):
        self.assertEqual(layout.normalize_zoom('year'), 'month')
        self.assertEqual(layout.normalize_zoom(None, layout.ZOOM_QUARTER), 'quarter')
        self.assertEqual(layout.layout_chart([], TODAY, '<script>')['zoom'], 'month')

    def test_no_rows_still_gives_a_range_around_today(self):
        chart = layout.layout_chart([], TODAY)
        self.assertEqual((chart['range_start'], chart['range_end'], chart['row_count'], chart['groups']),
                         ('2026-10-01', '2026-11-30', 0, []))

    def test_wrong_year_cannot_blow_up_the_axis(self):
        """修前（沒有上下限）：9999 年的日期加留白天數直接 OverflowError；就算不溢位，時間軸會有幾十萬格。"""
        rows = [{'id': 'r', 'bars': [
            {'key': 'typo', 'start': '2026-01-01', 'end': '9999-12-31', 'kind': 'neutral'},
            {'key': 'ancient', 'start': '1900-01-01', 'end': '1900-02-01', 'kind': 'neutral'}]}]
        chart = layout.layout_chart(_group(rows), TODAY, layout.ZOOM_WEEK)
        # 今天前後各 20 年
        self.assertEqual((chart['range_start'], chart['range_end']), ('2006-01-01', '2046-12-31'))
        bars = _bars(chart)
        self.assertNotIn('ancient', bars, '整條在範圍外：不畫')
        self.assertEqual(round(bars['typo']['left'] + bars['typo']['width'], 2), 100.0, '超出的那一段裁掉，畫到時間軸右端')

    def test_long_finished_project_opens_on_its_last_bar(self):
        rows = [{'id': 'r', 'bars': [{'key': 'c', 'start': '2022-01-01', 'end': '2022-06-30', 'kind': 'planned'}]}]
        chart = layout.layout_chart(_group(rows), TODAY)
        self.assertEqual(chart['range_start'], '2021-12-01')
        # 時間軸 2021-12-01～2026-11-30 共 1826 天；2022-06-30 是第 211 天 → 右緣 212/1826
        self.assertEqual(chart['focus'], 11.6101)
        self.assertGreater(chart['today']['left'], 98.0, '今天在很右邊：一開始不捲到那裡，不然整個畫面是空的')


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalTimelinePage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ctrl = ConstructionPortal()
        cls.contractor = make_contractor(env, '時程頁測試營造')
        cls.other_contractor = make_contractor(env, '時程頁別家營造')

        def project(code, contractor):
            record = env['project.project'].create({
                'name': code, 'code': code, 'project_type': 'general', 'state': 'construction',
                'company_id': env.company.id, 'contract_start_date': date(2026, 9, 1),
                'contract_end_date': date(2026, 12, 31), 'original_contract_end_date': date(2026, 11, 30),
                'actual_start_date': date(2026, 9, 3), **contractor_project_vals(contractor)})
            env['defect.improvement.prefix.config'].create({
                'project_id': record.id, 'supervision_prefix': code.replace('-', '') + 'S',
                'contractor_prefix': code.replace('-', '') + 'C'})
            return record
        cls.project = project('PM-TLPAGE', cls.contractor)
        cls.other_project = project('PM-TLPAGE2', cls.other_contractor)

        def front(login, group, vals):
            user = env['res.users'].with_context(no_reset_password=True).create({
                'name': login, 'login': login, 'groups_id': [(6, 0, [env.ref(group).id])], **vals})
            env['supervision.project.member'].create({'project_id': cls.project.id, 'user_id': user.id})
            return user
        cls.worker = front('tlpage_worker', FIELD, contractor_user_vals(cls.contractor))      # 營造方現場
        cls.their_worker = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'tlpage_their', 'login': 'tlpage_their', 'groups_id': [(6, 0, [env.ref(FIELD).id])],
            **contractor_user_vals(cls.other_contractor)})
        env['supervision.project.member'].create({'project_id': cls.other_project.id, 'user_id': cls.their_worker.id})
        cls.supervisor = front('tlpage_sup', LEADER, SUPERVISION_USER_VALS)                    # 監造方前台主管
        cls.defect = env[DEFECT_MODEL].create({
            'project_id': cls.project.id, 'record_type': 'supervision', 'check_type': 'construction',
            'defect_category': 'workmanship', 'defect_description': HOSTILE_TEXT, 'defect_location': 'B1',
            'source_type': 'daily_check', 'state': 'notified', 'deadline': date(2026, 11, 1),
            'found_date': date(2026, 10, 1), 'notification_date': date(2026, 10, 1)})

    def _drive(self, user, project, **params):
        """user 跑真實路由。回傳 (values, html)；路由回 redirect 時 values 為 None、html 為 Location。"""
        self.env.flush_all()
        self.env.invalidate_all()
        env = self.env(user=user)
        seen = {}
        with MockRequest(env) as req:
            req.httprequest.files.getlist.return_value = []
            req.httprequest.args = params
            req.params = params
            req.render = lambda tpl, vals=None, **k: seen.update(tpl=tpl, vals=vals) or '<render>'
            res = self.ctrl.portal_construction_timeline(project.id, **params)
            if 'tpl' not in seen:
                return None, res.headers.get('Location', '')
            html = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
        return seen['vals'], html.decode() if isinstance(html, bytes) else html

    def _lane(self, values, key):
        return next(group for group in values['chart']['groups'] if group['key'] == key)

    # ── 畫面 ────────────────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_page_draws_the_project_lanes_with_percent_positions(self):
        values, html = self._drive(self.worker, self.project)
        chart = values['chart']
        self.assertEqual((chart['zoom'], chart['range_start'], chart['range_end']), ('month',) + RANGE)
        duration = self._lane(values, 'duration')
        contract, actual = duration['rows']
        bars = {mark['key']: (mark['left'], mark['width'], mark['kind']) for mark in contract['bars']}
        # 契約 09-01～12-31、原完工 11-30：契約橫條 31/184 起、91 天；展延 122/184 起、31 天
        self.assertEqual(bars, {'contract': (16.8478, 49.4565, 'planned'), 'extension': (66.3043, 16.8478, 'extension')})
        # 實際 09-03 開工、施工中：畫到今天 11-05（第 33 天起、64 天）
        self.assertEqual([(mark['left'], mark['width']) for mark in actual['bars']], [(17.9348, 34.7826)])
        # 畫面上真的有這些位置，日期也用文字寫出來
        self.assertIn('left:16.8478%;width:49.4565%', html)
        self.assertIn('left:66.3043%;width:16.8478%', html)
        self.assertIn('2026/09/01～2026/12/31（122 天）｜展延 31 天', html)
        self.assertIn('--wb-tl-axis-w:%dpx' % chart['width_px'], html)
        self.assertEqual(chart['width_px'], RANGE_DAYS * 5)
        # 泳道的順序照資料；每條泳道都有標題
        self.assertEqual(LANE_ATTR.findall(html), [group['key'] for group in chart['groups']])
        self.assertEqual(LANE_ATTR.findall(html)[0], 'duration')
        # 缺失：期限 11-01、還沒改善 → 逾期 4 天，紅色那一段 11-02～11-05
        defect = self._lane(values, 'defects')['rows'][0]
        self.assertEqual(defect['badge'], {'text': '逾期 4 天', 'tone': 'critical'})
        self.assertIn('逾期 4 天', html)
        self.assertIn('cy-tl-k-critical', html)
        # 排法照後台：表頭左邊是名稱欄的標題、下緣有「今天」的文字標籤；缺失沒超過 20 筆，標題列不寫「列出…共…」
        self.assertIn('<div class="cy-tl-label">項目</div>', html)
        self.assertIn('>今天</span>', html)
        self.assertNotIn('筆，共', html)
        # 抽屜有入口、三個刻度的連結都在
        self.assertIn(f'href="/construction/{self.project.id}/timeline"', html)
        for zoom in ('week', 'month', 'quarter'):
            self.assertIn(f'href="/construction/{self.project.id}/timeline?zoom={zoom}"', html)

    @freeze_time(FROZEN_NOW)
    def test_zoom_comes_from_the_url_and_bad_values_fall_back(self):
        self.assertEqual(self._drive(self.worker, self.project, zoom='week')[0]['chart']['width_px'], RANGE_DAYS * 14)
        values, html = self._drive(self.worker, self.project, zoom='"><script>alert(1)</script>')
        self.assertEqual(values['chart']['zoom'], 'month')
        self.assertNotIn('<script>alert(1)', html)

    @freeze_time(FROZEN_NOW)
    def test_names_typed_by_users_are_escaped(self):
        """缺失內容是使用者打的字：畫面上、title、點了以後顯示的資料（data-tip 的 JSON）都不能變成標籤。"""
        values, html = self._drive(self.worker, self.project)
        label = self._lane(values, 'defects')['rows'][0]['label']
        self.assertIn('<img src=x onerror=alert(1)>', label, '前提：名稱裡真的有這串字')
        self.assertNotIn('<img src=x', html)
        self.assertIn('&lt;img src=x onerror=alert(1)&gt;', html)

    # ── 權限 ────────────────────────────────────────────────────────────
    def test_project_not_visible_redirects_home(self):
        """營造廠 A 的人開營造廠 B 的工程：導回 /my（兩個方向都驗）。"""
        self.assertEqual(self._drive(self.worker, self.other_project), (None, '/my'))
        self.assertEqual(self._drive(self.their_worker, self.project), (None, '/my'))
        self.assertIsNotNone(self._drive(self.their_worker, self.other_project)[0], '自己的工程照常看得到')

    def test_data_is_read_as_the_viewer_not_elevated(self):
        """_document_check_access 回的是提權過的工程紀錄；拿它算時程會繞過讀取規則。算的時候一定是登入者本人。"""
        seen = []
        original = type(self.env['project.project'])._cy_timeline_data

        def spy(records):
            seen.append((records.env.uid, records.env.su))
            return original(records)
        with patch.object(type(self.env['project.project']), '_cy_timeline_data', spy):
            self._drive(self.worker, self.project)
        self.assertEqual(seen, [(self.worker.id, False)])

    def test_acceptance_lane_only_for_supervision_side(self):
        """驗收與保固：營造方的頁面沒有這條泳道；監造方前台帳號有（修前若用提權紀錄算，營造方也會看到）。"""
        staff_only = [spec['key'] for spec in tl.TIMELINE_LANES if spec.get('staff_only')]
        self.assertEqual(staff_only, ['acceptance'])
        self.assertTrue(self.worker._dash_is_restricted(), '前提：營造方前台帳號是受限帳號')
        self.assertFalse(self.supervisor._dash_is_restricted(), '前提：監造方前台帳號不是受限帳號')
        values, html = self._drive(self.worker, self.project)
        self.assertNotIn('acceptance', [group['key'] for group in values['chart']['groups']])
        self.assertNotIn('驗收與保固', html)
        if not any(name in self.env for name in ACCEPTANCE_MODELS):
            self.skipTest('construction_acceptance 沒裝：誰都沒有這條泳道')
        values, html = self._drive(self.supervisor, self.project)
        self.assertIn('acceptance', [group['key'] for group in values['chart']['groups']])
        self.assertIn('驗收與保固', html)

    def test_unreadable_lane_says_so_instead_of_looking_empty(self):
        Defect = type(self.env[DEFECT_MODEL])
        Reservation = type(self.env['reservation.defect.improvement'])
        with patch.object(Defect, 'has_access', return_value=False), \
                patch.object(Reservation, 'has_access', return_value=False):
            values, html = self._drive(self.worker, self.project)
        lane = self._lane(values, 'defects')
        self.assertEqual((lane['status'], lane['rows']), ('no_access', []))
        self.assertIn('無權限查看', html)
        self.assertNotIn('沒有缺失', html)

    def test_whole_page_failure_is_reported_not_blank(self):
        Project = type(self.env['project.project'])
        with patch.object(Project, '_cy_timeline_data', side_effect=ValueError('boom')), \
                self.assertLogs('odoo.addons.construction_portal.controllers.portal_misc', level='ERROR'):
            values, html = self._drive(self.worker, self.project)
        self.assertTrue(values['load_failed'])
        self.assertIn('時程讀取失敗', html)


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalTimelineStatic(TransactionCase):
    """前台守則：樣式不寫色碼、只用 wb- 變數；模板與 JS 不用框架；檔案都有登記。"""

    @staticmethod
    def _read(*parts):
        return MODULE_DIR.joinpath(*parts).read_text(encoding='utf-8')

    def _timeline_css(self):
        return CSS_COMMENT.sub('', self._read('static', 'src', 'css', 'portal_timeline.css'))

    def test_css_has_no_colour_literals_only_wb_variables(self):
        css = self._timeline_css()
        self.assertGreater(len(css), 2000, '前提：真的讀到樣式檔')
        self.assertEqual(COLOR_LITERAL.findall(css), [], '時程樣式檔不可以寫色碼')
        self.assertNotIn('--cy-', css)
        self.assertGreater(css.count('var(--wb-'), 40)
        # 修前的對照：掃描器真的抓得到色碼
        self.assertEqual(COLOR_LITERAL.findall('a { color: #1baf7a; background: rgba(0,0,0,.2); }'), ['#1baf7a', 'rgba('])

    def test_colours_come_from_existing_portal_variables(self):
        """顏色只用前台既有的變數，不替時程圖新增顏色（使用者 2026-12-01：偏離計畫的要回正）。

        修前：樣式檔用 --wb-tl-planned／extension／actual 三個另外加在 portal_mobile.css 的顏色。
        樣式檔裡每一個 var(--wb-…) 都要找得到定義：顏色、圓角、陰影這類定義在 portal_mobile.css 的 :root，
        時程圖自己的尺寸定義在樣式檔的 .cy-tl，--wb-tl-n／--wb-tl-i／--wb-tl-axis-w 由模板寫在 style 裡。
        """
        base = self._read('static', 'src', 'css', 'portal_mobile.css')
        self.assertNotIn('--wb-tl-', base, 'portal_mobile.css 不可以有時程專用的變數')
        root = base[base.index(':root {'):base.index('}', base.index(':root {'))]
        defined_in_root = set(re.findall(r'(--wb-[a-z0-9-]+)\s*:', root))
        css = self._timeline_css()
        used = set(re.findall(r'var\((--wb-[a-z0-9-]+)', css))
        local = set(re.findall(r'(--wb-tl-[a-z0-9-]+)\s*:', css))
        template = self._read('views', 'portal_timeline_templates.xml')
        inline = set(re.findall(r'(--wb-tl-[a-z0-9-]+):', template))
        self.assertEqual(inline, {'--wb-tl-n', '--wb-tl-i', '--wb-tl-axis-w'}, '前提：模板寫在 style 裡的變數')
        missing = sorted(used - defined_in_root - local - inline)
        self.assertEqual(missing, [], '樣式檔用到、卻沒有定義的變數')
        # 橫條與狀態的顏色都是既有的那幾個
        colours = set(re.findall(r'\.cy-tl-k-[a-z]+\s*\{\s*background:\s*var\((--wb-[a-z0-9-]+)\)', css))
        self.assertEqual(colours, {'--wb-blue', '--wb-warn', '--wb-green', '--wb-red', '--wb-t3', '--wb-t1'})
        self.assertTrue(colours <= defined_in_root)

    def test_every_bar_kind_has_a_colour(self):
        styled = set(KIND_CLASS.findall(self._timeline_css()))
        kinds = {value for name, value in vars(tl).items() if name.startswith('KIND_')}
        self.assertEqual(kinds, {'planned', 'extension', 'actual', 'good', 'critical', 'neutral'},
                         '前提：時程資料會給的橫條種類')
        # 另外兩種：多工程時程的實際進度細線、狀態標籤的警告色
        self.assertEqual(styled, kinds | {'progress', 'warning'})

    def test_name_column_is_sticky_and_above_the_bars(self):
        """排法照後台：名稱欄固定在左邊；圖往左捲時橫條從它底下經過，所以它的層級要比橫條、圓點、箭頭都高。"""
        css = self._timeline_css()

        def rule(selector):
            found = re.search(r'(?m)^%s\s*\{([^}]*)\}' % re.escape(selector), css)
            self.assertTrue(found, f'找不到 {selector} 的樣式')
            return found.group(1)

        def layer(selector):
            return int(re.search(r'z-index:\s*(\d+)', rule(selector)).group(1))
        label = rule('.cy-tl-label')
        self.assertIn('position: sticky', label)
        self.assertIn('left: 0', label)
        self.assertIn('width: var(--wb-tl-label-w)', label)
        for selector in ('.cy-tl-bar', '.cy-tl-bar.cy-tl-thin', '.cy-tl-marker', '.cy-tl-off'):
            self.assertGreater(layer('.cy-tl-label'), layer(selector), selector)
        # 名稱欄寬度與後台相同：窄螢幕 150、其餘 300
        self.assertRegex(css, r'--wb-tl-label-w:\s*150px')
        self.assertRegex(css, r'@media \(min-width: 640px\)\s*\{\s*\.cy-tl\s*\{\s*--wb-tl-label-w:\s*300px')

    def test_one_day_bar_has_a_minimum_width(self):
        css = self._timeline_css()
        bar_rule = re.search(r'\.cy-tl-bar\s*\{([^}]*)\}', css).group(1)
        self.assertIn('min-width: var(--wb-tl-bar-min)', bar_rule)
        minimum = re.search(r'--wb-tl-bar-min:\s*(\d+)px', css)
        self.assertTrue(minimum, '最小寬度要有具名的值')
        self.assertGreaterEqual(int(minimum.group(1)), 3)

    def test_no_framework_in_template_or_script(self):
        xml = self._read('views', 'portal_timeline_templates.xml').lower()
        for banned in ('<script', 'owl', 'jquery', '--cy-', 't-raw', 't-out'):
            self.assertNotIn(banned, xml, banned)
        script = self._read('static', 'src', 'js', 'portal_timeline.js')
        for banned in ('innerHTML', 'jQuery', '$(', '@odoo/owl', 'odoo.define'):
            self.assertNotIn(banned, script, banned)

    def test_files_registered_in_manifest(self):
        manifest = get_manifest(MODULE)
        self.assertIn('views/portal_timeline_templates.xml', manifest['data'])
        bundle = manifest['assets'][FRONTEND_BUNDLE]
        base, style, script = (f'{MODULE}/static/src/css/portal_mobile.css', f'{MODULE}/static/src/css/portal_timeline.css',
                               f'{MODULE}/static/src/js/portal_timeline.js')
        self.assertIn(script, bundle)
        self.assertLess(bundle.index(base), bundle.index(style), '時程樣式用 portal_mobile.css 的變數，要排在它後面')
        for path in (style, script):
            self.assertTrue(MODULE_DIR.parent.joinpath(path).is_file(), path)
