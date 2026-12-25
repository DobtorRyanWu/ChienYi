# -*- coding: utf-8 -*-
"""統計圖表放進查核簡報、底版分業主（0.6.0；1223 會議老闆交辦）。修改前沒有這兩個功能，每一支都會失敗。

鎖住：圖與表是 PowerPoint 原生元件而且數字＝儀表板那一份；已經上傳的底版（沒有 extra:chart 那一張）也放得進去、別張不受影響；
期間算到資料截止日為止；誰能放、看得到誰的；自動帶業主對得上的底版。
"""
import base64
import io
import os
import re
from datetime import date
from unittest.mock import patch

from freezegun import freeze_time
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml.ns import qn
from pptx.util import Inches

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import Form, tagged
from odoo.tests.common import BaseCase

from odoo.addons.construction_company_dashboard.tests.test_dashboard_indicators import FROZEN_NOW, TODAY, DashIndicatorCase

from ..models.briefing_chart import MAX_CHARTS_PER_PROJECT
from ..models.project_briefing import RADAR_MIN_CATEGORIES
from ..utils import pptx_charts
from ..utils.pptx_fill import EXTRA_CHART_SLOT, fill_presentation, scan_template
from .common import BLANK_LAYOUT, ENDING_TEXT, _add_chart, _save, make_stage_template, make_template
from .test_briefing_export import MANAGER_GROUP, OPERATOR_GROUP, STAFF_GROUP, TEMPLATE, WIZARD

CHART = 'construction.briefing.chart'
NO_STYLE = '{2D5ABB26-0587-4C30-8999-92F81FD0307C}'
PIE_DATA = {'unit': '件', 'categories': [{'key': 'a', 'label': '合格', 'role': 'good'}, {'key': 'b', 'label': '不合格', 'role': 'critical'},
                                        {'key': 'c', 'label': '待判定', 'role': 'neutral'}],
            'series': [{'key': 'count', 'label': '件數', 'values': [6, 0, 2]}]}


def _pie(title='檢試驗結果', data=None):
    return {'title': title, 'subtitle': '實際進場日期　最早 ～ 115.11.05　合計 8 件', 'type': 'pie', 'data': data or PIE_DATA}


def _bar(count, label='第%d類'):
    return {'title': '自主檢查次數', 'subtitle': '期間', 'type': 'bar', 'data': {
        'unit': '件', 'categories': [{'key': str(n), 'label': label % n, 'role': 'series'} for n in range(count)],
        'series': [{'key': 'count', 'label': '件數', 'values': list(range(1, count + 1))}]}}


def make_deck_with_chart_page():
    """現在用的底版的樣子：一張圖表頁（標題、說明、寬的圖、圖下方的註記）＋結尾頁。"""
    presentation = Presentation()
    title_only = presentation.slide_layouts[5]
    slide = presentation.slides.add_slide(title_only)
    slide.shapes.title.text = '降雨天數統計'
    slide.shapes.add_textbox(Inches(0.5), Inches(1.1), Inches(9), Inches(0.4)).text_frame.text = '共 {{rain.total}} 天'
    chart = _add_chart(slide, 'rain_monthly')
    chart.left, chart.top, chart.width, chart.height = Inches(0.5), Inches(1.8), Inches(9), Inches(4.5)
    slide.shapes.add_textbox(Inches(0.5), Inches(6.6), Inches(9), Inches(0.4)).text_frame.text = '～註記～'
    ending = presentation.slides.add_slide(presentation.slide_layouts[BLANK_LAYOUT])
    ending.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.text = ENDING_TEXT
    return _save(presentation)


def make_deck_with_slot():
    """自己畫了 extra:chart 那一張的底版（放在最前面）。"""
    presentation = Presentation()
    blank = presentation.slide_layouts[BLANK_LAYOUT]
    slide = presentation.slides.add_slide(blank)
    slide.shapes.add_textbox(Inches(0.5), Inches(0.2), Inches(9), Inches(0.5)).text_frame.text = '統計：{{extra.title}}'
    slide.shapes.add_textbox(Inches(0.5), Inches(0.8), Inches(9), Inches(0.5)).text_frame.text = '{{extra.subtitle}}｜{{project.name}}'
    slot = slide.shapes.add_textbox(Inches(1), Inches(1.5), Inches(8), Inches(5))
    slot.name = EXTRA_CHART_SLOT
    presentation.slides.add_slide(blank).shapes.add_textbox(
        Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.text = '工程：{{project.name}}'
    return _save(presentation)


def _read(content):
    return list(Presentation(io.BytesIO(content)).slides)


def _texts(slide):
    return [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame]


def _charts(slide):
    return [shape.chart for shape in slide.shapes if getattr(shape, 'has_chart', False) and shape.has_chart]


def _tables(slide):
    return [shape.table for shape in slide.shapes if getattr(shape, 'has_table', False) and shape.has_table]


VALUES = {'project.name': '甲工程', 'rain.total': '3'}
SCHEDULE_EXTRA = {'title': '施工進度表', 'subtitle': '算到 115.11.05', 'type': 'schedule', 'data': {
    'bars': [{'key': 'elapsed', 'label': '已過工期', 'value': 19.0}, {'key': 'planned', 'label': '預定進度', 'value': 12.0},
             {'key': 'actual', 'label': '實際進度', 'value': 5.0}, {'key': 'estimate', 'label': '已估驗', 'value': 110.0}],
    'rows': [('工期', '第 4／21 工作天，剩 17 工作天'), ('進度', '落後 7.0%'), ('估驗', '累計估驗 1,100 元，占契約金額 110.0%（共 2 期）')]}}
RAIN = {'rain_monthly': {'categories': ['115/11'], 'series': [('降雨天數', [3])]}}


@tagged('post_install', '-at_install', 'construction_briefing')
class TestExtraChartSlides(BaseCase):
    """加放的統計圖怎麼畫進簡報（只碰 pptx，不碰資料庫）。"""

    def test_existing_deck_gets_a_page_before_the_ending(self):
        """已經上傳的底版沒有 extra:chart：借圖表頁的標題與版面做一張，放在結尾頁前面；原本那幾張跟沒加放時一樣。"""
        plain, _report = fill_presentation(make_deck_with_chart_page(), VALUES, charts=RAIN)
        content, report = fill_presentation(make_deck_with_chart_page(), VALUES, charts=RAIN, extras=[_pie(), _bar(3)])
        slides = _read(content)
        self.assertEqual((report['extras'], report['slides'], len(slides)), (2, 4, 4))
        self.assertEqual(_texts(slides[0]), _texts(_read(plain)[0]), '原本的圖表頁不受影響')
        self.assertEqual(_texts(slides[1]), ['檢試驗結果', _pie()['subtitle']], '標題換掉、圖下方的註記不帶過來')
        self.assertEqual(_texts(slides[2])[0], '自主檢查次數')
        self.assertEqual(_texts(slides[3]), [ENDING_TEXT], '結尾頁還是最後一張')
        self.assertEqual(slides[1].slide_layout.name, slides[0].slide_layout.name, '版面配置（底圖、頁首）跟底版一樣')
        self.assertNotIn(EXTRA_CHART_SLOT, [shape.name for slide in slides for shape in slide.shapes])

    def test_grouped_chart_is_not_borrowed(self):
        """底版把圖表群組起來：借頁時整個群組不帶（修前複製出沒有內容的圖表，PowerPoint 說檔案要修復）。"""
        presentation = Presentation(io.BytesIO(make_deck_with_chart_page()))
        slide = presentation.slides[0]
        frame = next(shape for shape in slide.shapes if getattr(shape, 'has_chart', False) and shape.has_chart)
        group = slide.shapes.add_group_shape()
        group.name = '圖表群組'
        group._element.append(frame._element)
        content, report = fill_presentation(_save(presentation), VALUES, charts=RAIN, extras=[_pie()])
        self.assertEqual(report['extras'], 1)
        slides = _read(content)
        for page in slides:
            rids = {rel.rId for rel in page.part.rels.values()}
            used = {node.get(qn('r:id')) for node in page.shapes._spTree.iter(qn('c:chart'))}
            self.assertLessEqual(used, rids, '每一張圖都找得到它的內容')
        self.assertEqual(sum(len(_charts(page)) for page in slides), 1, '加放的那一張畫得出來')

    def test_no_extras_means_no_extra_page(self):
        content, report = fill_presentation(make_deck_with_chart_page(), VALUES, charts=RAIN)
        self.assertEqual((report['extras'], len(_read(content))), (0, 2))
        content, report = fill_presentation(make_deck_with_slot(), VALUES)
        self.assertEqual((report['extras'], len(_read(content))), (0, 1), '底版自己畫的那一張，沒有加放就不出')

    def test_own_slot_page_is_repeated_in_place(self):
        content, report = fill_presentation(make_deck_with_slot(), VALUES, extras=[_pie('甲'), _pie('乙')])
        slides = _read(content)
        self.assertEqual([_texts(slide)[0] for slide in slides], ['統計：甲', '統計：乙', '工程：甲工程'])
        self.assertTrue(_texts(slides[0])[1].endswith('｜甲工程'), '同一張上的其他代號照樣換')
        self.assertEqual(report['extras'], 2)
        self.assertEqual(scan_template(make_deck_with_slot())['tokens'], ['extra.subtitle', 'extra.title', 'project.name'])

    def test_deck_without_any_chart_still_works(self):
        presentation = Presentation()
        presentation.slides.add_slide(presentation.slide_layouts[BLANK_LAYOUT])
        content, report = fill_presentation(_save(presentation), {}, extras=[_pie()])
        slides = _read(content)
        self.assertEqual(report['extras'], 1)
        page = next(slide for slide in slides if _charts(slide))
        self.assertEqual(_texts(page), ['檢試驗結果', _pie()['subtitle']])

    def test_pie_is_native_with_borderless_aligned_table(self):
        """圓餅：原生圖表＋旁邊沒有框線的表；0 的那一塊不畫；合計對得上。"""
        slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[_pie()])[0])[0]
        chart, = _charts(slide)
        self.assertEqual(chart.chart_type, XL_CHART_TYPE.PIE)
        self.assertEqual(list(chart.plots[0].categories), ['合格', '待判定'])
        self.assertEqual(list(chart.plots[0].series[0].values), [6.0, 2.0])
        self.assertTrue(chart.part.chart_workbook.xlsx_part, '帶著資料表：在 PowerPoint 可以按「編輯資料」')
        table, = _tables(slide)
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        self.assertEqual(rows, [['', '項目', '數量（件）', '占比'], ['■', '合格', '6', '75.0%'], ['■', '待判定', '2', '25.0%'],
                                ['', '合計', '8', '100.0%']])
        properties = table._tbl.tblPr
        self.assertEqual(properties.find(qn('a:tableStyleId')).text, NO_STYLE, '沒有框線的樣式')
        self.assertEqual((properties.get('firstRow'), properties.get('bandRow')), ('0', '0'))

    def test_share_rounds_like_the_chart(self):
        """表上的占比跟圓餅上的同一個進位法（61／80＝76.25% → 76.3%，不是 76.2%）。"""
        self.assertEqual([pptx_charts.share_text(*pair) for pair in ((61, 80), (1, 3), (5, 5), (3, 0))],
                         ['76.3%', '33.3%', '100.0%', ''])

    def test_pie_leaves_room_for_the_shares(self):
        """圓餅四周留位置寫占比（修前沒設繪圖區，真資料 6 塊時左右兩側的占比壓在圓上）。"""
        slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[_pie()])[0])[0]
        layouts = _charts(slide)[0]._chartSpace.chart.plotArea.findall(qn('c:layout'))
        self.assertEqual(len(layouts), 1)
        values = [float(layouts[0].find('.//' + qn('c:' + key)).get('val')) for key in ('x', 'y', 'w', 'h')]
        self.assertEqual(tuple(values), pptx_charts.PIE_PLOT_AREA)
        self.assertGreaterEqual(min(values[0], 1 - values[0] - values[2]), 0.15, '左右各留 15% 以上')

    def test_shapes_stay_inside_the_slot(self):
        """圖跟表都不超出底版畫的方框（類別很多、名稱很長也一樣）。"""
        many = {'unit': '件', 'categories': [{'key': str(n), 'label': '名稱很長的檢查類型第 %d 種' % n, 'role': 'series'} for n in range(9)],
                'series': [{'key': 'count', 'label': '件數', 'values': [9 - n for n in range(9)]}]}
        for extra in (_pie(data=many), _bar(10, '名稱很長的類別%d'), dict(_bar(4), type='radar'), SCHEDULE_EXTRA):
            slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[extra])[0])[0]
            for shape in slide.shapes:
                if shape.has_text_frame:
                    continue
                self.assertGreaterEqual((shape.left, shape.top), (Inches(1), Inches(1.5)), shape.name)
                self.assertLessEqual(shape.left + shape.width, Inches(9), shape.name)
                self.assertLessEqual(shape.top + shape.height, Inches(6.5), shape.name)

    def test_schedule_slide_is_native_on_a_fixed_percent_scale(self):
        """施工進度表那一張：原生橫條圖，尺固定從 0 開始、至少到 100%（30% 看起來就是三成），旁邊是沒有框線的數字表。"""
        slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[SCHEDULE_EXTRA])[0])[0]
        self.assertEqual(_texts(slide)[0], '統計：施工進度表')
        chart, = _charts(slide)
        self.assertEqual(chart.chart_type, XL_CHART_TYPE.BAR_CLUSTERED)
        self.assertEqual(list(chart.plots[0].categories), ['已過工期', '預定進度', '實際進度', '已估驗'])
        self.assertEqual(list(chart.plots[0].series[0].values), [19.0, 12.0, 5.0, 110.0])
        self.assertEqual((chart.value_axis.minimum_scale, chart.value_axis.maximum_scale), (0, 125), '超過 100 的往上加一格')
        small = dict(SCHEDULE_EXTRA, data=dict(SCHEDULE_EXTRA['data'], bars=SCHEDULE_EXTRA['data']['bars'][:2]))
        slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[small])[0])[0]
        self.assertEqual(_charts(slide)[0].value_axis.maximum_scale, 100)
        table, = _tables(slide)
        self.assertEqual([[cell.text for cell in row.cells] for row in table.rows], [list(row) for row in SCHEDULE_EXTRA['data']['rows']])
        self.assertEqual(table._tbl.tblPr.find(qn('a:tableStyleId')).text, NO_STYLE)

    def test_schedule_scale_leaves_room_for_the_number(self):
        for value, expected in ((99.1, 125), (123.5, 150), (110.0, 125), (80.0, 100)):
            bars = [{'key': 'planned', 'label': '預定進度', 'value': value}]
            extra = dict(SCHEDULE_EXTRA, data=dict(SCHEDULE_EXTRA['data'], bars=bars))
            slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[extra])[0])[0]
            self.assertEqual(_charts(slide)[0].value_axis.maximum_scale, expected, value)

    def test_zero_labels_are_hidden_only_with_several_series(self):
        several = _bar(3)
        several['data']['series'].append({'key': 'more', 'label': '缺失', 'values': [0, 2, 0]})
        for extra, expected in ((_bar(3), '#,##0'), (several, '#,##0;-#,##0;;')):
            slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[extra])[0])[0]
            self.assertEqual(_charts(slide)[0].plots[0].data_labels.number_format, expected)

    def test_pie_merges_small_slices_like_the_dashboard(self):
        categories = [{'key': str(n), 'label': '類%d' % n, 'role': 'series'} for n in range(8)]
        slices = pptx_charts.pie_slices(categories, [8, 7, 6, 5, 4, 3, 2, 1])
        self.assertEqual([(item['label'], item['value']) for item in slices],
                         [('類0', 8), ('類1', 7), ('類2', 6), ('類3', 5), ('類4', 4), ('其他', 6)])

    def test_bar_turns_horizontal_for_long_names(self):
        for extra, expected in ((_bar(3), XL_CHART_TYPE.COLUMN_CLUSTERED), (_bar(3, '名稱超過六個字的%d'), XL_CHART_TYPE.BAR_CLUSTERED),
                                (_bar(9), XL_CHART_TYPE.BAR_CLUSTERED)):
            slide = _read(fill_presentation(make_deck_with_slot(), VALUES, extras=[extra])[0])[0]
            self.assertEqual(_charts(slide)[0].chart_type, expected)

    def test_colors_and_thresholds_match_the_dashboard_script(self):
        """簡報上的顏色、塊數、改橫條的門檻要跟畫面一樣：直接跟 charts.js 的常數比。"""
        with open(os.path.join(get_module_path('construction_company_dashboard'), 'static', 'src', 'dashboard_page', 'charts.js'),
                  encoding='utf-8') as handle:
            script = handle.read()
        series = re.search(r'const SERIES_COLORS = \[(.*?)\]', script).group(1)
        self.assertEqual(tuple(re.findall(r'#([0-9a-f]{6})', series)), pptx_charts.SERIES_COLORS)
        roles = re.search(r'const ROLE_COLORS = \{(.*?)\}', script).group(1)
        self.assertEqual(dict(re.findall(r'(\w+): "#([0-9a-f]{6})"', roles)), pptx_charts.ROLE_COLORS)
        for name in ('PIE_MAX_SLICES', 'HORIZONTAL_LABEL_LENGTH', 'HORIZONTAL_CATEGORY_COUNT'):
            self.assertEqual(int(re.search(r'const %s = (\d+);' % name, script).group(1)), getattr(pptx_charts, name), name)
        self.assertEqual(int(re.search(r'const RADAR_MIN_CATEGORIES = (\d+);', script).group(1)), RADAR_MIN_CATEGORIES)


@tagged('post_install', '-at_install', 'construction_briefing')
class TestBriefingCharts(DashIndicatorCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = cls._user('brief6_manager', [MANAGER_GROUP], cls.co_s)
        cls.operator = cls._user('brief6_operator', [OPERATOR_GROUP], cls.co_s)
        cls.staff = cls._user('brief6_staff', [STAFF_GROUP], cls.co_s)
        cls.template = cls.env[TEMPLATE].create({
            'name': 'BRIEF6 底版', 'company_id': cls.co_s.id, 'pptx_filename': 'brief6.pptx',
            'pptx_file': base64.b64encode(make_stage_template())})

    def _add(self, user, *args, project=None):
        self.env.invalidate_all()
        return self.env[CHART].with_user(user).add_from_dashboard((project or self.pa).id, *args)

    def _wizard(self, user):
        self.env.invalidate_all()
        return self.env[WIZARD].with_user(user).with_context(default_project_id=self.pa.id).create({'date_to': TODAY})

    @freeze_time(FROZEN_NOW)
    def test_added_chart_ends_up_in_the_deck_with_dashboard_numbers(self):
        result = self._add(self.staff, 'defect_state', 'pie', False, False)
        self.assertEqual((result['added'], result['count'], result['project']), (True, 1, self.pa.name))
        self.assertEqual(self._add(self.staff, 'defect_state', 'pie', False, False)['added'], False, '同一張不重複加')
        self.assertEqual(self._add(self.staff, 'defect_state', 'bar', False, False)['count'], 2, '換一種圖型算另一張')
        wizard = self._wizard(self.staff)
        self.assertEqual(wizard.template_id, self.template)
        self.assertEqual(len(wizard.chart_ids), 2, '打開視窗就帶出這個工程加放的圖')
        wizard.action_export()
        slides = _read(base64.b64decode(wizard.with_context(bin_size=False).output_file))
        page = next(slide for slide in slides if _texts(slide)[:1] == ['缺失改善狀態'])
        expected = self.env['project.project'].with_user(self.staff).get_dash_chart_data('defect_state', [self.pa.id], False, str(TODAY))
        numbers = [value for value in expected['series'][0]['values'] if value]
        self.assertTrue(numbers, '前提：PA 有缺失')
        self.assertEqual(list(_charts(page)[0].plots[0].series[0].values), [float(value) for value in numbers])
        self.assertIn('合計 %s 件' % expected['total'], _texts(page)[1])
        self.assertNotIn('{{', ''.join(text for slide in slides for text in _texts(slide)))
        # 拿掉一張：清單少一張、下次產出就沒有
        wizard.chart_ids[0].action_remove()
        self.assertEqual(len(self._wizard(self.staff).chart_ids), 1)

    @freeze_time(FROZEN_NOW)
    def test_schedule_slide_has_only_this_project(self):
        """施工進度表放進簡報：只有這個工程的工期與進度，數字跟施工進度表頁（儀表板欄位）同一份、算到資料截止日。"""
        result = self._add(self.staff, 'schedule', 'bar')
        self.assertEqual((result['added'], result['name']), (True, '施工進度表（到資料截止日）'))
        self.assertFalse(self._add(self.staff, 'schedule', 'bar')['added'], '同一個工程只放一張')
        wizard = self._wizard(self.staff)
        wizard.action_export()
        slides = _read(base64.b64decode(wizard.with_context(bin_size=False).output_file))
        page = next(slide for slide in slides if _texts(slide)[:1] == ['施工進度表'])
        project = self._as(self.staff, self.pa)
        values = dict(zip(_charts(page)[0].plots[0].categories, _charts(page)[0].plots[0].series[0].values))
        self.assertEqual((project.dash_workday_elapsed, project.dash_workday_total), (4, 21), '前提')
        self.assertEqual(values['已過工期'], 19.0)
        self.assertEqual((values['預定進度'], values['實際進度']), (project.dash_progress_planned, project.dash_progress_actual))
        rows = dict([cell.text for cell in row.cells] for row in _tables(page)[0].rows)
        self.assertEqual(rows['工期'], '第 4／21 工作天，剩 17 工作天')
        self.assertEqual(rows['契約工期'], '115.11.02 ～ 115.11.30')
        text = ''.join(_texts(page)) + ''.join(rows.values())
        self.assertIn('算到 115.11.05', text)
        for other in (self.pb, self.ps):
            self.assertNotIn(other.name, text, '不列別的工程')
        # 截止日往前一天：工作天也只算到那一天
        extra = project._briefing_schedule_extra(date(2026, 11, 4))
        self.assertEqual(extra['data']['rows'][0][1], '第 3／21 工作天，剩 18 工作天')

    @freeze_time(FROZEN_NOW)
    def test_schedule_slide_skips_what_cannot_be_computed(self):
        """沒有進度表、沒有估驗的：那一條不畫，表裡寫原因，不用 0% 冒充；全部都沒有就講清楚，不出一張空白的。"""
        bare = self.env['project.project'].create({
            'name': 'BRIEF6 空工程', 'code': 'BRIEF6-0', 'project_type': 'general', 'state': 'construction', 'company_id': self.co_s.id,
            'contract_start_date': date(2026, 11, 2), 'contract_end_date': date(2026, 11, 30)})
        extra = self._as(self.manager, bare)._briefing_schedule_extra(TODAY)
        self.assertEqual([item['key'] for item in extra['data']['bars']], ['elapsed'])
        self.assertEqual(dict(extra['data']['rows'])['進度'], '未建進度表')
        bare.contract_amount = 1000000
        extra = self._as(self.manager, bare)._briefing_schedule_extra(TODAY)
        self.assertEqual([item['key'] for item in extra['data']['bars']], ['elapsed'], '有契約金額但還沒有估驗：不畫 0%')
        self.assertEqual(dict(extra['data']['rows'])['估驗'], '尚無估驗')
        bare.write({'contract_start_date': False, 'contract_end_date': False})
        with self.assertRaisesRegex(UserError, '施工進度表'):
            self._as(self.manager, bare)._briefing_schedule_extra(TODAY)

    @freeze_time(FROZEN_NOW)
    def test_period_never_passes_the_cutoff(self):
        """選的期間超過資料截止日：只算到截止日（同一份簡報的數字要算到同一天）；整段都在截止日之後就講清楚是哪一張。"""
        project = self._as(self.manager, self.pa)
        Chart = self.env[CHART]
        late = Chart.create({'project_id': self.pa.id, 'dataset': 'defect_state', 'chart_type': 'bar', 'date_to': date(2027, 12, 31)})
        extra, = project._briefing_extra_charts(late, TODAY)
        self.assertEqual((extra['data']['date_to'], extra['title']), (str(TODAY), '缺失改善狀態'))
        self.assertIn('最早 ～ 115.11.05', extra['subtitle'])
        after = Chart.create({'project_id': self.pa.id, 'dataset': 'defect_state', 'chart_type': 'bar',
                              'date_from': date(2027, 1, 1), 'date_to': date(2027, 12, 31)})
        with self.assertRaisesRegex(UserError, '缺失改善狀態'):
            project._briefing_extra_charts(after, TODAY)
        empty = Chart.create({'project_id': self.pa.id, 'dataset': 'defect_state', 'chart_type': 'bar', 'date_to': date(2000, 1, 1)})
        with self.assertRaisesRegex(UserError, '沒有資料'):
            project._briefing_extra_charts(empty, TODAY)

    def _extra(self, dataset, chart_type='bar', **vals):
        chart = self.env[CHART].create(dict({'project_id': self.pa.id, 'dataset': dataset, 'chart_type': chart_type}, **vals))
        extra, = self._as(self.manager, self.pa)._briefing_extra_charts(chart, TODAY)
        return extra

    @freeze_time(FROZEN_NOW)
    def test_whole_period_counts_records_without_a_date(self):
        """「全部期間」：沒填日期的也算，跟統計圖表頁同一個數字（修前會漏，全部都沒填時整份簡報產不出來）。
        有選期間的照舊只算有日期的；截止日之後的不算。"""
        Test = self.env['supervision.test.record']
        Test.search([('project_id', '=', self.pa.id)]).unlink()
        standard = self.env['supervision.test.standard'].create({'name': 'BRIEF6 試驗', 'material': 'BRIEF6', 'project_id': self.pa.id})
        for _index in range(2):
            Test.create({'project_id': self.pa.id, 'standard_id': standard.id, 'in_site_date': False})
        self.assertEqual(self._extra('test_result')['data']['total'], 2, '全部都沒填進場日')
        Test.create({'project_id': self.pa.id, 'standard_id': standard.id, 'in_site_date': TODAY})
        Test.create({'project_id': self.pa.id, 'standard_id': standard.id, 'in_site_date': date(2027, 1, 1)})
        self.assertEqual(self._extra('test_result')['data']['total'], 3, '資料截止日之後的不算')
        self.assertEqual(self._extra('test_result', date_from=date(2026, 1, 1))['data']['total'], 1, '有選開始日：沒日期的不算')
        self.assertEqual(self._extra('test_result', date_to=TODAY)['data']['total'], 1, '有選結束日：沒日期的不算')

    @freeze_time(FROZEN_NOW)
    def test_monthly_subtitle_shows_the_months_really_counted(self):
        """每月件數最多列 12 個月：副標題寫實際算的起迄，不寫選的期間（修前寫「最早」或選的開始日）。"""
        for vals in ({}, {'date_from': date(2020, 1, 1)}):
            extra = self._extra('monthly', **vals)
            self.assertEqual(len(extra['data']['categories']), 12)
            self.assertIn('114.12.01 ～ 115.11.05', extra['subtitle'], vals)

    @freeze_time(FROZEN_NOW)
    def test_zero_progress_is_a_number_and_small_radar_becomes_bar(self):
        """進度 0% 是有意義的值，照畫；類別不到 3 個的雷達圖退回柱狀圖（都跟統計圖表頁一樣）。"""
        Project = type(self.env['project.project'])
        data = {'status': 'ok', 'message': False, 'label': '各工程進度（預定／實際）', 'unit': '%', 'date_label': False, 'total': None,
                'date_from': False, 'date_to': False, 'categories': [{'key': '1', 'label': '甲', 'role': 'series'}],
                'series': [{'key': 'planned', 'label': '預定進度', 'values': [0]}, {'key': 'actual', 'label': '實際進度', 'values': [0]}]}
        with patch.object(Project, 'get_dash_chart_data', lambda *args, **kwargs: data):
            self.assertEqual(self._extra('progress', 'radar')['type'], 'bar')
            data['categories'] = data['categories'] * RADAR_MIN_CATEGORIES
            self.assertEqual(self._extra('progress', 'radar')['type'], 'radar')
            data['unit'] = '件'
            with self.assertRaisesRegex(UserError, '沒有資料'):
                self._extra('progress', 'bar')

    @freeze_time(FROZEN_NOW)
    def test_who_can_add_and_see(self):
        for user in (self.manager, self.operator, self.staff):
            self.assertTrue(self.env[CHART].with_user(user).has_access('read'), user.login)
        # 公司員工與代操作員不能直接寫這張表，只能走「放進查核簡報」「拿掉」兩個入口
        for user in (self.operator, self.staff):
            for mode in ('create', 'write', 'unlink'):
                self.assertFalse(self.env[CHART].with_user(user).has_access(mode), (user.login, mode))
            self.assertTrue(self._add(user, 'defect_state', 'bar', False, False)['count'])
        for user in (self.sup, self.plain, self.mgr):
            with self.subTest(user.login):
                self.assertFalse(self.env[CHART].with_user(user).has_access('read'))
                with self.assertRaises(AccessError):
                    self._add(user, 'defect_state', 'bar', False, False)
        # 另一家監造的員工：這個工程放不進去，別人放的也看不到、拿不掉
        company = self.env['res.company'].create({'name': 'BRIEF6 監造 X', 'company_type': 'supervision'})
        outsider = self._user('brief6_outsider', [STAFF_GROUP], company)
        mine = self.env[CHART].search([('project_id', '=', self.pa.id)])
        self.assertTrue(mine, '前提：上面已經放了')
        self.assertTrue(self.env[CHART].with_user(self.staff).search([('id', 'in', mine.ids)]), '前提：同公司的看得到')
        with self.assertRaises(AccessError):
            self._add(outsider, 'defect_state', 'bar', False, False)
        self.assertFalse(self.env[CHART].with_user(outsider).search([('id', 'in', mine.ids)]))
        with self.assertRaises(AccessError):
            mine.with_user(outsider).action_remove()
        self.assertEqual(mine.exists(), mine, '別家公司的拿不掉')
        rule = self.env.ref('construction_briefing.rule_briefing_chart_company')
        self.assertNotIn('False', rule.domain_force, '沒有公司的工程不能對每一家都放行（同底版的規則）')
        # 別的工程的圖塞不進這個工程的簡報
        other = self.env[CHART].create({'project_id': self.pb.id, 'dataset': 'defect_state', 'chart_type': 'bar'})
        wizard = self._wizard(self.manager)
        wizard.sudo().chart_ids = other
        with self.assertRaisesRegex(UserError, '別的工程'):
            wizard.action_export()

    @freeze_time(FROZEN_NOW)
    def test_long_name_moves_its_note_to_the_subtitle(self):
        """圖名有括號說明的（自主檢查次數（依檢查類型）、各工程進度（預定／實際））：標題只寫括號前面，
        括號裡的寫到下一行（修前標題折兩行、上半截跑出投影片）。"""
        chart = self.env[CHART].create({'project_id': self.pa.id, 'dataset': 'progress', 'chart_type': 'bar'})
        extra, = self._as(self.manager, self.pa)._briefing_extra_charts(chart, TODAY)
        self.assertEqual(extra['title'], '各工程進度')
        self.assertTrue(extra['subtitle'].startswith('預定／實際　'), extra['subtitle'])

    def test_wizard_action_opens_from_the_charts_page(self):
        """統計圖表頁的「產出查核簡報」用 orm.call 拿動作再 doAction：要自己帶 views（修前瀏覽器跳「哎唷！」）。"""
        action = self._as(self.staff, self.pa).action_open_briefing_wizard()
        self.assertEqual(action['views'], [(False, 'form')])
        self.assertEqual(action['context']['default_project_id'], self.pa.id)

    @freeze_time(FROZEN_NOW)
    def test_remove_works_without_a_template(self):
        """還沒選底版也能按「拿掉」（修前底版是必填，畫面按鈕會先存檔，跳「無效欄位：底版」拿不掉）；產出時才要求選底版。"""
        self._add(self.staff, 'schedule', 'bar')
        with Form(self.env[WIZARD].with_user(self.staff).with_context(default_project_id=self.pa.id)) as form:
            form.template_id = self.env[TEMPLATE]
        wizard = form.record
        self.assertFalse(wizard.template_id)
        with self.assertRaisesRegex(UserError, '請先選底版'):
            wizard.action_export()
        wizard.chart_ids.action_remove()
        self.assertFalse(self.env[CHART].search([('project_id', '=', self.pa.id)]))

    def test_chart_type_shows_its_name(self):
        """畫面上「圖型」要有字（修前選項寫成 tuple，中文介面讀到的選項是空的，那一欄空白）。"""
        chart = self.env[CHART].with_context(lang='zh_TW')
        self.assertEqual(dict(chart.fields_get(['chart_type'])['chart_type']['selection']), {'bar': '柱狀圖', 'pie': '圓餅圖', 'radar': '雷達圖'})
        self.assertIn('defect_state', dict(chart.fields_get(['dataset'])['dataset']['selection']))

    def test_rejects_unknown_or_unsuitable(self):
        with self.assertRaises(UserError):
            self._add(self.manager, 'no_such', 'bar', False, False)
        with self.assertRaises(ValidationError):
            self._add(self.manager, 'monthly', 'pie', False, False)
        with self.assertRaises(UserError):
            self.env[CHART].with_user(self.manager).add_from_dashboard(0, 'defect_state', 'bar')
        self.env[CHART].create([{'project_id': self.pa.id, 'dataset': 'defect_state', 'chart_type': 'bar',
                                 'date_to': date(2026, 1, day)} for day in range(1, MAX_CHARTS_PER_PROJECT + 1)])
        with self.assertRaises(UserError):
            self._add(self.manager, 'defect_state', 'pie', False, False)

    # ── 底版分業主 ──────────────────────────────────────────────────────
    def _template(self, name, keywords=False):
        return self.env[TEMPLATE].create({'name': name, 'company_id': self.co_s.id, 'pptx_filename': 'x.pptx',
                                          'authority_keywords': keywords, 'pptx_file': base64.b64encode(make_template())})

    def test_template_follows_the_authority(self):
        """1223 會議老闆：「新北的表達跟台北不一樣，到時候也是要換一個轉換」：工程的業主是誰，就自動帶誰的底版。"""
        ntpc = self._template('BRIEF6 新北', '新北市、高灘地')
        taipei = self._template('BRIEF6 臺北', '臺北市')
        Template = self.env[TEMPLATE]
        for authority, expected in (('新北市政府高灘地工程管理處', ntpc), ('台北市政府工務局水利工程處', taipei),
                                    ('桃園市政府', self.template), (False, self.template)):
            self.pa.sudo().write({'authority_name': authority})
            self.assertEqual(Template._pick_for_project(self.pa), expected, authority)
        self.pa.sudo().write({'authority_name': '新北市政府'})
        wizard = self._wizard(self.manager)
        self.assertEqual(wizard.template_id, ntpc)
        self.assertFalse(wizard.template_mismatch)
        wizard.template_id = taipei
        self.assertIn('臺北市', wizard.template_mismatch, '選了別的業主的：提醒，不擋')
        wizard.template_id = self.template
        self.assertFalse(wizard.template_mismatch, '沒填適用業主的，哪個業主都能用')
        self._template('BRIEF6 新北第二份', '新北市')
        self.assertFalse(Template._pick_for_project(self.pa), '兩份都對得上：不猜，留空讓人選')
