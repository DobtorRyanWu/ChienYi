# -*- coding: utf-8 -*-
"""工程預定進度表自動帶工作項目與長條（甘特圖第五段，使用者 2026-12-02）。

使用者的決定：主要工作項目＝第一層大項、全部都列（沒有預定日期的只寫項次與名稱）；日數與表頭的預定工期用工作天；
時間欄寫每一欄的起始日期、上面寫民國年度；長條以半格為單位；超過 9 個大項往下加列。
同一天實看後追加的三個決定：長條用明確的深灰色（瀏覽器預覽會略過原表的主題黑色）；表頭的工期數字往右挪一格
（「預定工期」四個字原本被它擋住）；每個項目位置的項次、名稱、日數統一用第三個位置的格式。

期望值都是照日曆與 2026 年政府辦公日曆（construction_company_dashboard/data/…-2026.csv）手算的，不是拿實作再算一次：
  契約 2026-09-01（二）～12-31（四）共 122 天 → 一欄 10 天（16 欄 160 天裝得下）、一格 5 天。
  平日 88 天，扣中秋 9/25、教師節 9/28、國慶補假 10/9、光復節補假 10/26、行憲紀念日 12/25 → 83 工作天。
  假設工程 09-01～09-10：平日 8 天，沒有假日 → 8 工作天；塗第 0、1 格（F、G）。
  結構工程（子項彙總）09-14（一）～11-13（五）：平日 45 天，扣 9/25、9/28、10/9、10/26 → 41 工作天；
    從開工起第 13～73 天，蓋到一半以上的是第 3～14 格（I～T）。
"""
import base64
import io
import zipfile
from collections import defaultdict
from datetime import date
from unittest.mock import patch

import openpyxl

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from ..mappings import progress_schedule as ps
from ..utils import template_render
from .common import blank_template, leftovers_xlsx, xlsx_cells

SHEET = 'xl/worksheets/sheet1.xml'
SHEET_TITLE = '工期'
BLANK_NAME = 'progress_schedule.xlsx'
CONTRACT_START, CONTRACT_END = date(2026, 9, 1), date(2026, 12, 31)
CONTRACT_WORKDAYS = 83
CONTRACT_CALENDAR_DAYS = 122
HEADERS = ['9/1', '9/11', '9/21', '10/1', '10/11', '10/21', '10/31', '11/10',
           '11/20', '11/30', '12/10', '12/20', '12/30', '1/9', '1/19', '1/29']
# 樣板的 16 個時間欄（每欄兩格合併）的第一格，與 32 個半格
TIME_COLUMNS = ['F', 'H', 'J', 'L', 'N', 'P', 'R', 'T', 'V', 'X', 'Z', 'AB', 'AD', 'AF', 'AH', 'AJ']
UNIT_COLUMNS = ['F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y',
                'Z', 'AA', 'AB', 'AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK']
FIRST_ROW, SLOT_HEIGHT, SLOTS, BAR_OFFSET = 13, 3, 9, 1
MISSING_CALENDAR = '缺 2026 年政府辦公日曆'
BAR_COLOR = 'FF262626'              # 長條：明確的深灰
STYLES = 'xl/styles.xml'
# 第三個項目位置的格式（樣板原本各位置不一樣）：項次 10pt、名稱標楷體 9pt、日數 8pt
REFERENCE_FONTS = {'B': 10.0, 'C': 9.0, 'E': 8.0}
REFERENCE_NAME_FONT = '標楷體'


def _solid(sheet, row):
    """這一列有實心填色的格子（欄名清單，照欄序）。"""
    return [column for column in UNIT_COLUMNS if sheet['%s%d' % (column, row)].fill.fill_type == 'solid']


@tagged('post_install', '-at_install', 'construction_template')
class TestProgressSchedulePlan(TransactionCase):
    """換算（不碰資料庫）：一欄幾天、項次、年度、塗哪幾格、改 XML 的小工具。"""

    def test_days_per_column_is_smallest_step_that_fits(self):
        cases = {1: 10, 122: 10, 160: 10, 161: 15, 240: 15, 241: 20, 360: 30, 740: 60, 5840: 365,
                 5841: 390}         # 5841÷16＝365.06 → 進位 366 → 30 的倍數 390
        self.assertEqual({span: ps.pick_days_per_column(span, 16) for span in cases}, cases)

    def test_chinese_item_numbers(self):
        cases = {1: '一', 9: '九', 10: '十', 11: '十一', 20: '二十', 25: '二十五', 99: '九十九', 100: '一百',
                 105: '一百零五', 110: '一百一十', 251: '二百五十一', 1000: '1000'}
        self.assertEqual({number: ps.chinese_number(number) for number in cases}, cases)

    def test_year_label_is_roc_year(self):
        self.assertEqual(ps.year_label(CONTRACT_START, CONTRACT_END), '115年度')
        self.assertEqual(ps.year_label(date(2025, 6, 4), date(2026, 5, 29)), '114年度-115年度')

    def test_bar_cells_half_cell_rule(self):
        def cells(start, end):
            return ps.bar_cells(start, end, CONTRACT_START, 10, 16, 2)
        self.assertEqual(cells(date(2026, 9, 1), date(2026, 9, 10)), ([0, 1], False))
        self.assertEqual(cells(date(2026, 9, 14), date(2026, 11, 13)), (list(range(3, 15)), False))
        # 只有一天：蓋不到半格，仍然塗它所在的那一格
        self.assertEqual(cells(date(2026, 9, 3), date(2026, 9, 3)), ([0], False))
        # 整段在開工日以前：不畫，算超出
        self.assertEqual(cells(date(2026, 8, 20), date(2026, 8, 25)), ([], True))
        # 尾巴超出第 16 欄（160 天＝到 2027-02-07）：畫到最後一格，算超出
        self.assertEqual(cells(date(2026, 12, 20), date(2027, 3, 1)), (list(range(22, 32)), True))

    def test_layout_headers_and_numbering(self):
        raw = {'has_dates': True, 'axis_start': CONTRACT_START, 'axis_end': CONTRACT_END, 'items': [
            {'name': '甲', 'start': date(2026, 9, 1), 'end': date(2026, 9, 10), 'days': 8},
            {'name': '乙', 'start': None, 'end': None, 'days': None}]}
        plan = ps.layout(raw, 16, 2)
        self.assertEqual((plan['days_per_column'], plan['headers'], plan['year'], plan['clipped']),
                         (10, HEADERS, '115年度', 0))
        self.assertEqual(plan['items'], [{'no': '一', 'name': '甲', 'days': 8, 'cells': [0, 1]},
                                         {'no': '二', 'name': '乙', 'days': None, 'cells': []}])
        # 整個工程沒有任何預定日期：工作項目區留白
        self.assertEqual(ps.layout(dict(raw, has_dates=False), 16, 2)['items'], [])

    def test_style_book_adds_the_bar_fill_and_reuses_what_exists(self):
        paired = ('<styleSheet><fills count="3"><fill><patternFill patternType="none"/></fill>'
                  '<fill><patternFill patternType="gray125"/></fill>'
                  '<fill><patternFill patternType="solid"><fgColor theme="1"/></patternFill></fill></fills>'
                  '<cellXfs count="3"><xf numFmtId="0" fontId="5" fillId="0" borderId="9" applyFill="1" applyBorder="1"/>'
                  '<xf numFmtId="0" fontId="5" fillId="2" borderId="9" applyFill="1" applyBorder="1"/>'
                  '<xf numFmtId="0" fontId="5" fillId="0" borderId="4" applyBorder="1"/></cellXfs></styleSheet>')
        # 只清長條（換成沒填色的）：成對的樣式本來就在，styles.xml 一個字都不動
        book = ps.StyleBook(paired)
        self.assertEqual((book.variant(1, False), book.variant(0, False)), (0, 0))
        self.assertIs(book.render(), paired)
        # 畫長條：樣板的實心填色是主題黑色，不是長條要的深灰 → 補一個填色（第 3 個）與一個樣式（第 3 個）
        self.assertEqual((book.variant(0, True), book.variant(1, True), book.variant(0, True)), (3, 3, 3))
        self.assertEqual(book.variant(2, True), 4)
        rendered = book.render()
        self.assertIn('<fills count="4">', rendered)
        self.assertIn('<fill><patternFill patternType="solid"><fgColor rgb="%s"/><bgColor indexed="64"/></patternFill></fill></fills>'
                      % BAR_COLOR, rendered)
        self.assertIn('<cellXfs count="5">', rendered)
        self.assertIn('<xf applyFill="1" numFmtId="0" fontId="5" fillId="3" borderId="9" applyBorder="1"/>'
                      '<xf applyFill="1" numFmtId="0" fontId="5" fillId="3" borderId="4" applyBorder="1"/></cellXfs>', rendered)
        # 既有的三個樣式原樣留在前面（編號不變）
        self.assertIn(paired[paired.index('<xf '):paired.index('</cellXfs>')], rendered)
        # 已經補過的檔再處理一次：都找得到，不再補
        again = ps.StyleBook(rendered)
        self.assertEqual((again.variant(0, True), again.variant(2, True), again.variant(3, False)), (3, 4, 0))
        self.assertIs(again.render(), rendered)

    def test_add_slots_copies_rows_and_moves_everything_below(self):
        sheet = ('<worksheet><dimension ref="A1:C5"/><sheetData>'
                 '<row r="1"><c r="A1"/></row>'
                 '<row r="2" ht="15"><c r="A2" s="1"/><c r="B2" s="2"/></row><row r="3" ht="3"><c r="A3" s="3"/></row>'
                 '<row r="4"><c r="A4" s="9"/></row><row r="5"/></sheetData>'
                 '<mergeCells count="3"><mergeCell ref="A2:A3"/><mergeCell ref="B4:C4"/><mergeCell ref="C1:C4"/></mergeCells>'
                 '<colBreaks count="1"><brk id="3" min="0" max="2" man="1"/></colBreaks></worksheet>')
        out = ps.add_slots(sheet, 2, 2, 2)      # 最後一個項目是第 2～3 列，再加兩份
        self.assertIn('<row r="4" ht="15"><c r="A4" s="1"/><c r="B4" s="2"/></row><row r="5" ht="3"><c r="A5" s="3"/></row>'
                      '<row r="6" ht="15"><c r="A6" s="1"/><c r="B6" s="2"/></row><row r="7" ht="3"><c r="A7" s="3"/></row>'
                      '<row r="8"><c r="A8" s="9"/></row><row r="9"/>', out)
        self.assertIn('<dimension ref="A1:C9"/>', out)
        self.assertIn('<mergeCells count="5"><mergeCell ref="A2:A3"/><mergeCell ref="A4:A5"/><mergeCell ref="A6:A7"/>'
                      '<mergeCell ref="B8:C8"/><mergeCell ref="C1:C8"/></mergeCells>', out)
        self.assertIn('<brk id="3" min="0" max="6" man="1"/>', out)

    def test_extend_print_area_only_for_that_sheet(self):
        workbook = ('<definedNames><definedName name="_xlnm.Print_Area" localSheetId="0">工期!$A$1:$AL$40</definedName>'
                    '<definedName name="_xlnm.Print_Area" localSheetId="1">Sheet2!$A$1:$C$40</definedName></definedNames>')
        out = ps.extend_print_area(workbook, 0, 39, 6)
        self.assertIn('localSheetId="0">工期!$A$1:$AL$46<', out)
        self.assertIn('localSheetId="1">Sheet2!$A$1:$C$40<', out)


@tagged('post_install', '-at_install', 'construction_template')
class TestProgressScheduleExport(TransactionCase):
    """真的套印系統預設樣板，讀回 xlsx 看印出來的東西。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ready = (hasattr(env['project.project'], 'get_task_schedule_data')
                     and hasattr(env['project.task'], 'set_planned_dates')
                     and hasattr(env['project.project'], '_dash_count_workdays'))
        if not cls.ready:
            return
        with open(blank_template(BLANK_NAME), 'rb') as handle:
            cls.blank = handle.read()
        cls.project = cls._project('PS 甘特', 'PS-GANTT')
        first = cls._task(cls.project, '假設工程', '1')
        first.set_planned_dates('2026-09-01', '2026-09-10')
        structure = cls._task(cls.project, '結構工程', '2')
        cls._task(cls.project, '基礎', '2.1', structure).set_planned_dates('2026-09-14', '2026-09-30')
        cls._task(cls.project, '主體', '2.2', structure).set_planned_dates('2026-10-05', '2026-11-13')
        cls._task(cls.project, '稅什費', '3')
        cls.template = cls._template(cls.project, cls.blank)

    @classmethod
    def _project(cls, name, code):
        return cls.env['project.project'].create({
            'name': name, 'code': code, 'project_type': 'general', 'state': 'construction',
            'company_id': cls.env.company.id, 'contract_start_date': CONTRACT_START, 'contract_end_date': CONTRACT_END})

    @classmethod
    def _task(cls, project, name, item_no, parent=None):
        return cls.env['project.task'].create({
            'name': name, 'project_id': project.id, 'item_no': item_no, 'parent_id': parent.id if parent else False})

    @classmethod
    def _template(cls, project, data):
        # 用模組內的空白樣板建一份案件專屬樣板（庫裡既有預設樣板的檔不一定在 filestore）
        return cls.env['document.template'].create({
            'name': 'PS 樣板 %s' % project.code, 'template_type': ps.TEMPLATE_TYPE, 'project_id': project.id,
            'file_name': BLANK_NAME, 'file_data': base64.b64encode(data)})

    def setUp(self):
        super().setUp()
        if not self.ready:
            self.skipTest('要有 construction_progress（工項施工時程）與 construction_company_dashboard（工作天）')

    def _render(self, project=None, template=None):
        content, _name = template_render.render(template or self.template, project or self.project)
        # 沒有內容的格子一律當成空字串（格子不存在、只有樣式、空字串都算空的）
        cells = defaultdict(str, {ref: text or '' for ref, text in xlsx_cells(content)[SHEET].items()})
        return content, cells, openpyxl.load_workbook(io.BytesIO(content))[SHEET_TITLE]

    # ── 一般情況 ────────────────────────────────────────────────────────
    def test_export_fills_items_workdays_headers_and_bars(self):
        content, cells, sheet = self._render()
        # 表頭：預定工期改成工作天；數字從「預定工期」的隔壁格（B8）挪到單位字左邊（D8），四個字才不會被擋住
        self.assertEqual((cells['A8'], cells['B8'], cells['D8'], cells['E8']),
                         ('預定工期', '', str(CONTRACT_WORKDAYS), '工作天'))
        # 項次、主要工作項目、日數（工作天）；沒有預定日期的只有項次與名稱；第四個位置是空的
        self.assertEqual([(cells['B%d' % row], cells['C%d' % row], cells['E%d' % row]) for row in (13, 16, 19, 22)], [
            ('一', '假設工程', '8\n工作天'), ('二', '結構工程', '41\n工作天'), ('三', '稅什費', ''), ('', '', '')])
        # 時間欄：每一欄的起始日期；上面寫民國年度
        self.assertEqual([cells['%s12' % column] for column in TIME_COLUMNS], HEADERS)
        self.assertEqual(cells['E11'], '115年度')
        # 長條畫在每個項目中間那一列，半格為單位
        self.assertEqual(_solid(sheet, 14), ['F', 'G'])
        self.assertEqual(_solid(sheet, 17), ['I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'T'])
        for row in range(FIRST_ROW, FIRST_ROW + SLOTS * SLOT_HEIGHT):
            if row not in (14, 17):
                self.assertEqual(_solid(sheet, row), [], '第 %d 列不該有長條' % row)
        # 長條是明確的深灰色（不是樣板原本的主題黑色）
        self.assertEqual({sheet['%s%d' % (column, row)].fill.fgColor.rgb for row in (14, 17) for column in _solid(sheet, row)},
                         {BAR_COLOR})
        # 九個項目位置的項次、名稱、日數字型一致（樣板原本前兩個 12pt、最後一個是另一種字型）
        for slot in range(SLOTS):
            top = FIRST_ROW + slot * SLOT_HEIGHT
            self.assertEqual({column: sheet['%s%d' % (column, top)].font.size for column in REFERENCE_FONTS},
                             REFERENCE_FONTS, '第 %d 個位置' % (slot + 1))
            self.assertEqual(sheet['C%d' % top].font.name, REFERENCE_NAME_FONT)
        self.assertEqual(leftovers_xlsx(content), [], '沒有留下沒換掉的佔位符')
        # 沒超過 9 項：列數與列印範圍不變
        self.assertEqual(sheet.print_area, "'工期'!$A$1:$AL$40")
        self.assertEqual(ps.WARNINGS(self.project), [])

    def test_other_parts_of_the_file_are_untouched(self):
        """直接改工作表 XML、不重存整份檔：斜線圖形、印表機設定、活頁簿、其他工作表一個位元組都不變。
        樣式表只在最後面補長條要用的填色與樣式，原本的項目原樣留著。"""
        content, _cells, _sheet = self._render()
        with zipfile.ZipFile(io.BytesIO(self.blank)) as before, zipfile.ZipFile(io.BytesIO(content)) as after:
            self.assertEqual(sorted(before.namelist()), sorted(after.namelist()))
            changed = sorted(name for name in before.namelist() if before.read(name) != after.read(name))
            old_styles, new_styles = before.read(STYLES).decode(), after.read(STYLES).decode()
        self.assertEqual(changed, sorted([SHEET, STYLES]))
        old_xfs = old_styles[old_styles.index('<cellXfs'):old_styles.index('</cellXfs>')]
        self.assertIn(old_xfs[old_xfs.index('>') + 1:], new_styles, '原本的儲存格樣式原樣留著（編號不變）')
        self.assertIn('rgb="%s"' % BAR_COLOR, new_styles)

    def test_browser_preview_data_has_the_bars(self):
        """按匯出按鈕看到的是瀏覽器預覽（dobtor_spreadsheet_editor 把 xlsx 轉成畫面資料）：長條那幾格要有填色。

        修前（長條用樣板原本的主題黑色）：轉換程式會略過主題色與純黑，預覽上一條長條都沒有。
        """
        try:
            from odoo.addons.dobtor_spreadsheet_editor.models import xlsx_to_workbook
        except ImportError:
            self.skipTest('dobtor_spreadsheet_editor 沒裝：沒有瀏覽器預覽')
        content, _cells, _sheet = self._render()
        data = xlsx_to_workbook.xlsx_bytes_to_workbook_data(content, {})[0]       # 回傳的第一個是畫面資料
        cells, styles = data['sheets'][0]['cells'], data['styles']

        def fill_of(ref):
            return (styles.get(str(cells[ref].get('style'))) or {}).get('fillColor')
        self.assertEqual({ref: fill_of(ref) for ref in ('F14', 'G14', 'H14', 'I17', 'T17', 'U17', 'F13')},
                         {'F14': '#262626', 'G14': '#262626', 'H14': None, 'I17': '#262626', 'T17': '#262626',
                          'U17': None, 'F13': None})

    def test_without_the_hook_nothing_is_filled(self):
        """對照組（修前的樣子）：沒有後處理時，佔位符引擎只帶得出表頭——工作項目、日數、時間欄標題都是空的，
        長條是樣板裡殘留的那幾段（原表那一案的：第二項 H～K），和這個工程無關。"""
        with patch.object(ps, 'POSTPROCESS', None):
            _content, cells, sheet = self._render()
        self.assertEqual((cells['B13'], cells['C13'], cells['E13'], cells['F12'], cells['E8']), ('', '', '', '', '日曆天'))
        self.assertEqual((_solid(sheet, 14), _solid(sheet, 17)), (['F', 'G'], ['H', 'I', 'J', 'K']))
        # 工期的數字還在「預定工期」的隔壁格（擋住那四個字）；各位置的字型大小不一
        self.assertEqual((cells['B8'], cells['D8']), (str(CONTRACT_WORKDAYS), ''))
        self.assertEqual((sheet['C13'].font.size, sheet['C19'].font.size, sheet['C37'].font.size), (12.0, 9.0, 8.0))

    # ── 邊界情況 ────────────────────────────────────────────────────────
    def test_no_planned_dates_leaves_item_area_blank_and_warns(self):
        project = self._project('PS 沒填預定', 'PS-EMPTY')
        self._task(project, '假設工程', '1')
        _content, cells, sheet = self._render(project, self._template(project, self.blank))
        self.assertEqual((cells['B13'], cells['C13'], cells['E13'], cells['F12'], cells['E11']), ('', '', '', '', ''))
        # 樣板原本殘留在第一個項目的那一小段長條也清掉了
        self.assertEqual(_solid(sheet, 14), [])
        # 表頭照樣是工作天、數字照樣往右挪
        self.assertEqual((cells['B8'], cells['D8'], cells['E8']), ('', str(CONTRACT_WORKDAYS), '工作天'))
        self.assertEqual(ps.WARNINGS(project), [ps.MSG_NO_DATES])
        # 沒有長條要畫：樣式表不用補東西，一個位元組都不變
        with zipfile.ZipFile(io.BytesIO(self.blank)) as before, zipfile.ZipFile(io.BytesIO(_content)) as after:
            self.assertEqual(before.read(STYLES), after.read(STYLES))
        self.assertFalse(ps.has_plan(project))
        self.assertTrue(ps.has_plan(self.project))

    def test_more_items_than_slots_adds_rows(self):
        project = self._project('PS 十一項', 'PS-ELEVEN')
        for number in range(1, 12):
            # 每一項一週：第 n 項從開工後第 (n−1)×7 天起 5 天
            start = date.fromordinal(CONTRACT_START.toordinal() + (number - 1) * 7)
            end = date.fromordinal(start.toordinal() + 4)
            self._task(project, '第%02d項' % number, '%02d' % number).set_planned_dates(start.isoformat(), end.isoformat())
        content, cells, sheet = self._render(project, self._template(project, self.blank))
        # 第 10、11 項在新加的列：第 40～42、43～45 列
        self.assertEqual([(cells['B%d' % row], cells['C%d' % row]) for row in (37, 40, 43)],
                         [('九', '第09項'), ('十', '第10項'), ('十一', '第11項')])
        merged = {str(rng) for rng in sheet.merged_cells.ranges}
        self.assertTrue({'B40:B42', 'C40:C42', 'E40:E42', 'B43:B45', 'C43:C45', 'E43:E45'} <= merged)
        # 加的列和原本的項目一樣：中間那一列 3pt 高、畫長條
        self.assertEqual((sheet.row_dimensions[41].height, sheet.row_dimensions[44].height), (3.0, 3.0))
        # 第 10 項：開工後第 63～67 天 → 第 13 格（65～70 天那一格蓋到 3 天，超過一半）→ S
        self.assertEqual(_solid(sheet, 41), ['S'])
        self.assertEqual(len(_solid(sheet, 44)), 1)
        # 新加的列也是第三個位置的格式
        self.assertEqual((sheet['B43'].font.size, sheet['C43'].font.size, sheet['C43'].font.name, sheet['E43'].font.size),
                         (10.0, 9.0, REFERENCE_NAME_FONT, 8.0))
        # 原本表格下面那一列（第 40 列）往下移 6 列；列印範圍跟著延
        self.assertEqual(sheet.print_area, "'工期'!$A$1:$AL$46")
        self.assertEqual(sheet.row_dimensions[46].height, 12.0)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            xml = archive.read(SHEET).decode('utf-8')
        self.assertEqual(xml.count('<mergeCell '), int(xml.split('<mergeCells count="')[1].split('"')[0]))
        self.assertIn('<dimension ref="A2:AP47"/>', xml)

    def test_template_without_the_header_cells_is_left_alone_and_warned(self):
        """自訂樣板把「主要工作項目」改成別的字：找不到位置就不填，檔案照樣能開，提示說原因。"""
        project = self._project('PS 自訂樣板', 'PS-CUSTOM')
        self._task(project, '假設工程', '1').set_planned_dates('2026-09-01', '2026-09-10')
        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.blank)) as source, zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename == SHEET:
                    self.assertIn('主要工作項目'.encode(), data)
                    data = data.replace('主要工作項目'.encode(), '工作內容'.encode())
                target.writestr(info, data)
        _content, cells, sheet = self._render(project, self._template(project, buffer.getvalue()))
        self.assertEqual((cells['B13'], cells['C13'], cells['F12']), ('', '', ''))
        self.assertEqual(cells['C12'], '工作內容')
        # 表頭那一列找得到，照樣換成工作天、數字往右挪
        self.assertEqual((cells['B8'], cells['D8'], cells['E8']), ('', str(CONTRACT_WORKDAYS), '工作天'))
        self.assertEqual(ps.WARNINGS(project), [ps.MSG_NO_TABLE])

    def test_workdays_unavailable_leaves_days_blank_and_keeps_calendar_header(self):
        """缺政府辦公日曆（公司儀表板丟出來的錯）：日數留白、表頭維持日曆天，長條照畫，提示寫缺哪一年。"""
        Project = type(self.env['project.project'])
        with patch.object(Project, '_dash_count_workdays', side_effect=UserError(MISSING_CALENDAR)):
            _content, cells, sheet = self._render()
            warnings = ps.WARNINGS(self.project)
        self.assertEqual((cells['D8'], cells['E8']), (str(CONTRACT_CALENDAR_DAYS), '日曆天'))
        self.assertEqual((cells['C13'], cells['E13'], cells['E16']), ('假設工程', '', ''))
        self.assertEqual(_solid(sheet, 14), ['F', 'G'])
        self.assertEqual(warnings, ['工作天算不出來（%s）：算不出來的「日數」留白，表頭的預定工期維持日曆天。' % MISSING_CALENDAR])

    def test_dates_outside_the_time_columns_are_clipped_and_warned(self):
        project = self._project('PS 超出', 'PS-CLIP')
        self._task(project, '提前備料', '1').set_planned_dates('2026-08-20', '2026-08-25')
        self._task(project, '假設工程', '2').set_planned_dates('2026-09-01', '2026-09-10')
        _content, cells, sheet = self._render(project, self._template(project, self.blank))
        self.assertEqual((cells['C13'], _solid(sheet, 14)), ('提前備料', []))
        self.assertEqual((cells['C16'], _solid(sheet, 17)), ('假設工程', ['F', 'G']))
        self.assertEqual(ps.WARNINGS(project), ['有 1 個項目的預定日期超出表上的時間範圍（2026/09/01 起 160 天），超出的部分沒有畫。'])
