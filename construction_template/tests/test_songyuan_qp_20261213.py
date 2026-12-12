# -*- coding: utf-8 -*-
"""淞源兩案照品質計畫做的案件專用樣板（2026-12-13）要的程式部分。

使用者 12-12：範本要跟「實際交出去的文件」一樣、程式可以補資料、各案用各案自己的表。
樣板本身在 odoo18-docker/tools/songyuan_forms/（不在模組裡）；這裡只測模組這邊補的東西：

1. 第二聯每天一頁、列出全部契約工項（daily_log_c2.contract_items）。
2. 樣板沒有要分頁的明細表時不分頁（template_render）——修前，日誌有 31 筆明細，
   淞源第二聯整張會被複製成兩張。
3. 檢(試)驗管制總表的「規定抽樣頻率」合併：表頭幾列、哪一欄照樣板找——修前寫死
   「表頭 4 列、第 6 格」，淞源表 5-2（表頭 2 列）完全沒合併到。系統預設樣板結果不變。
4. 自主檢查表：品質計畫的表號（QP7-01 → 7-1）、八里一個階段一張 (A)(B)(C)。
"""

import io
import os
import tempfile
from datetime import timedelta
from types import SimpleNamespace

from odoo import fields
from odoo.modules.module import get_module_path
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_template.mappings import daily_log_c2, self_inspection_form, test_control
from odoo.addons.construction_template.utils import template_render


def _xlsx(cells):
    """{儲存格: 文字} → xlsx bytes（openpyxl 是 Odoo 的相依套件）"""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for ref, text in cells.items():
        ws[ref] = text
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _sheet_count(content):
    import zipfile
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return len([n for n in zf.namelist() if n.startswith('xl/worksheets/sheet')])


@tagged('post_install', '-at_install', 'construction_template')
class TestPaginateOnlyWhenUsed(TransactionCase):
    """對照表宣告 PAGINATE，但這份樣板沒有用那個明細 → 不分頁"""

    MAPPING = SimpleNamespace(
        __name__='fake_c2',
        PAGINATE={'source': 'payItems', 'page_size': 30, 'pad': {'description': ' '}},
        build_context=lambda record: {
            'payItems': [{'description': '明細%d' % n} for n in range(31)],     # 31 筆 → 兩頁
            'contractItems': [{'name': '甲'}, {'name': '乙'}],
        },
    )

    def _render(self, cells):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, 'src.xlsx'), os.path.join(tmp, 'dst.xlsx')
            with open(src, 'wb') as fh:
                fh.write(_xlsx(cells))
            return template_render._render_placeholder(src, dst, self.MAPPING, None)

    def test_template_without_source_is_not_paginated(self):
        content = self._render({'A1': '${table:contractItems.name}'})
        self.assertEqual(_sheet_count(content), 1, '淞源第二聯不列 payItems，不該被複製成兩張')

    def test_default_templates_still_paginate(self):
        """系統預設樣板凡是對照表宣告 PAGINATE 的，都要認得出「有用到」（審查 2026-12-13：
        自主檢查總表寫 ${table:inspections.left.x}，集合名帶子路徑，第一版認不出來、整份不分頁）"""
        import importlib
        import zipfile
        from odoo.addons.construction_template.utils import xlsx_placeholder
        blank = os.path.join(get_module_path('construction_template'), 'data', 'templates_blank')
        checked = []
        for name in sorted(os.listdir(os.path.join(get_module_path('construction_template'), 'mappings'))):
            if not name.endswith('.py') or name.startswith('_'):
                continue
            mapping = importlib.import_module('odoo.addons.construction_template.mappings.' + name[:-3])
            paginate = getattr(mapping, 'PAGINATE', None)
            path = os.path.join(blank, name[:-3] + '.xlsx')
            if not paginate or not os.path.exists(path):
                continue
            with zipfile.ZipFile(path) as zf:
                shared = xlsx_placeholder.parse_shared_strings(zf.read('xl/sharedStrings.xml').decode('utf-8'))
                sheets = sorted(n for n in zf.namelist() if n.startswith('xl/worksheets/sheet'))
                sheet = zf.read(paginate.get('sheet') or sheets[0]).decode('utf-8')
            self.assertTrue(xlsx_placeholder.uses_collection(sheet, shared, paginate['source']), name)
            checked.append(name)
        self.assertIn('self_inspection.py', checked)
        self.assertIn('daily_log_c2.py', checked)

    def test_template_with_source_still_paginates(self):
        """系統預設第二聯（有 payItems）照舊每 30 筆一頁"""
        content = self._render({'A1': '${table:payItems.description}'})
        self.assertEqual(_sheet_count(content), 2)


@tagged('post_install', '-at_install', 'construction_template')
class TestContractItems(TransactionCase):
    """第二聯的全部工項：大項印金額、細項印數量，沒填的細項本日留白、累計 0"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.project = cls.env['project.project'].create({
            'name': '第二聯全部工項測試', 'code': 'TPL-C2ALL', 'project_type': 'general',
            'state': 'construction', 'company_id': company.id})
        Task = cls.env['project.task']
        base = {'project_id': cls.project.id}
        cls.root = Task.create(dict(base, name='直接工程費', item_no='壹'))
        cls.group = Task.create(dict(base, name='假設工程', item_no='一', parent_id=cls.root.id))
        cls.leaf1 = Task.create(dict(base, name='施工圍籬', item_no='1', parent_id=cls.group.id,
                                     unit='m', planned_qty=100.0, unit_price=10.0))
        cls.leaf2 = Task.create(dict(base, name='告示牌', item_no='2', parent_id=cls.group.id,
                                     unit='面', planned_qty=50.0, unit_price=4.0))
        cls.leaf3 = Task.create(dict(base, name='交通錐', item_no='3', parent_id=cls.group.id,
                                     unit='m', planned_qty=30.0, unit_price=1.0))
        # 標單最上層的「總價」：沒有子項、沒有上層 → 不列（他們的表上是藏起來的合計列）
        cls.total = Task.create(dict(base, name='總價(總計)', item_no='參', planned_qty=1.0, unit_price=999.0))
        employee = cls.env['hr.employee'].create({'name': '第二聯測試員工', 'company_id': company.id})
        day2 = fields.Date.today() - timedelta(days=3)
        day1 = day2 - timedelta(days=1)

        def sheet(day, qtys):
            rec = cls.env['daily.log.sheet'].create({
                'supervision_project_id': cls.project.id, 'company_id': company.id,
                'employee_id': employee.id, 'log_date': day})
            for task, qty in qtys:
                cls.env['daily.log.line'].create({'sheet_id': rec.id, 'work_item_id': task.id,
                                                  'daily_qty': qty, 'date': day, 'entry_type': 'contract'})
            return rec
        sheet(day1, [(cls.leaf1, 10.0)])
        cls.sheet2 = sheet(day2, [(cls.leaf1, 5.0), (cls.leaf2, 2.0)])

    def test_rows(self):
        rows = {r['name']: r for r in daily_log_c2.contract_items(self.sheet2)}
        self.assertNotIn('總價(總計)', rows)
        # 大項：本日 5×10＋2×4＝58、累計 15×10＋2×4＝158；單位與契約數量留白
        for name in ('直接工程費', '假設工程'):
            self.assertEqual((rows[name]['day'], rows[name]['total']), ('58.00', '158.00'), name)
            self.assertEqual((rows[name]['unit'], rows[name]['contractQty']), ('', ''), name)
        self.assertEqual((rows['施工圍籬']['day'], rows['施工圍籬']['total'], rows['施工圍籬']['contractQty']),
                         (5.0, 15.0, 100.0))
        self.assertEqual((rows['告示牌']['day'], rows['告示牌']['total']), (2.0, 2.0))
        # 沒填的細項：本日留白、累計 0（他們的表印 0.00）
        self.assertEqual((rows['交通錐']['day'], rows['交通錐']['total'], rows['交通錐']['unit']), ('', 0.0, 'm'))

    def test_order_follows_item_tree(self):
        names = [r['name'] for r in daily_log_c2.contract_items(self.sheet2)]
        self.assertLess(names.index('直接工程費'), names.index('假設工程'))
        self.assertLess(names.index('假設工程'), names.index('施工圍籬'))

    def test_zero_amount_prints_dash(self):
        self.assertEqual(daily_log_c2._amount_text(0), '-')
        self.assertEqual(daily_log_c2._amount_text(293205.4), '293,205.00')

    def test_context_keys(self):
        ctx = daily_log_c2.build_context(self.sheet2)
        self.assertIn('contractItems', ctx)
        self.assertRegex(ctx['fillInAtCn'], r'^\d+年\d+月\d+日$')


@tagged('post_install', '-at_install', 'construction_template')
class TestFreqMergeLayout(TransactionCase):
    """規定抽樣頻率的合併照樣板表頭找位置"""

    def _docx(self, header_rows_before, items):
        """表頭前面有幾列工程資訊、頻率欄放第 2 欄（系統預設是第 6 欄）"""
        from docx import Document
        doc = Document()
        cols = 6
        table = doc.add_table(rows=header_rows_before + 2 + items * 2, cols=cols)
        head = header_rows_before
        for c, text in enumerate(['項次', '契約詳細表項次', '規定抽樣頻率', '進場數量', '抽樣日期', '備註']):
            table.cell(head, c).text = text
        for j in range(items):
            table.cell(head + 2 + j * 2, 2).text = '頻率%d' % j
        out = io.BytesIO()
        doc.save(out)
        return out.getvalue()

    def _vmerge_continue(self, content, row, col):
        from docx import Document
        from docx.oxml.ns import qn
        rows = Document(io.BytesIO(content)).tables[0]._tbl.findall(qn('w:tr'))
        tc = rows[row].findall(qn('w:tc'))[col]
        vm = tc.find(qn('w:tcPr') + '/' + qn('w:vMerge'))
        return vm is not None and qn('w:val') not in vm.attrib

    def test_two_header_rows(self):
        """淞源表 5-2：沒有工程資訊列、表頭 2 列 → 第二筆的上列＝第 4 列（0 起算）"""
        out = test_control.POSTPROCESS(self._docx(0, 2), {'_merge': [[False, True]]})
        self.assertTrue(self._vmerge_continue(out, 4, 2))
        self.assertFalse(self._vmerge_continue(out, 2, 2), '第一筆不併')

    def test_default_template_layout_unchanged(self):
        """系統預設樣板：照表頭找出來的位置＝原本寫死的「表頭 4 列、第 6 格」"""
        from docx import Document
        from docx.oxml.ns import qn
        path = os.path.join(get_module_path('construction_template'), 'data', 'templates_blank', 'test_control.docx')
        rows = Document(path).tables[0]._tbl.findall(qn('w:tr'))
        first, grid_col = test_control._layout(rows)
        self.assertEqual(first, test_control.HEADER_ROWS)
        data = next(tr for tr in rows if 'item.' in ''.join(t.text or '' for t in tr.iter(qn('w:t')))
                    and len(tr.findall(qn('w:tc'))) > test_control.FREQ_COL)
        self.assertIs(test_control._tc_at_grid(data, grid_col), data.findall(qn('w:tc'))[test_control.FREQ_COL])


@tagged('post_install', '-at_install', 'construction_template')
class TestQualityPlanInspection(TransactionCase):

    def test_form_no(self):
        self.assertEqual(self_inspection_form.form_no('QP7-01'), ('7-1', '01'))
        self.assertEqual(self_inspection_form.form_no('qp7-12'), ('7-12', '12'))
        self.assertEqual(self_inspection_form.form_no('EA'), ('', ''))
        self.assertEqual(self_inspection_form.form_no(False), ('', ''))

    def test_form_caption_passes_export_guard(self):
        """淞源 7-x 樣板的表名寫 {{ inspection.formCaption }}：要過得了匯出前的欄位守門
        （第一版寫成 {{ "表" + inspection.formNo if … }}，守門當成拼錯的欄位擋下，後台匯出整張失敗）"""
        from odoo.addons.construction_template.utils import template_tokens
        # 八里那份：階段頁迴圈後面接施工相片表（用 page 走 photoSheetPages）。守門不分範圍，
        # 階段頁的迴圈變數若也叫 page，page.letter 會被當成 photoSheetPages 的欄位擋下——所以叫 stagePage
        ok = ('<w:t>{%p for stagePage in inspection.stagePages %}</w:t>'
              '<w:t>{{ inspection.formCaption }}{{ inspection.typeName }}({{ stagePage.letter }})</w:t>'
              '<w:t>{{ stagePage.timingBox.constructing }}{{ stagePage.stage.name }}</w:t>'
              '<w:t>{%tr for item in stagePage.stage.items %}</w:t><w:t>{{ item.name }}</w:t><w:t>{%tr endfor %}</w:t>'
              '<w:t>{%p endfor %}</w:t>'
              '<w:t>{%p for page in inspection.photoSheetPages %}</w:t><w:t>{%p endfor %}</w:t>')
        self.assertEqual(template_tokens.unknown_tokens(ok, self_inspection_form.TOKEN_SCHEMA), [])
        clash = ok.replace('stagePage', 'page')
        self.assertTrue(template_tokens.unknown_tokens(clash, self_inspection_form.TOKEN_SCHEMA))
        bad = '<w:t>{{ "表" + inspection.formNo if inspection.formNo else "" }}</w:t>'
        self.assertTrue(template_tokens.unknown_tokens(bad, self_inspection_form.TOKEN_SCHEMA))

    def _stages(self):
        return [SimpleNamespace(name=n, items=[SimpleNamespace(name=n + '項目')]) for n in ('施工前', '施工中', '施工後')]

    def test_only_checked_timing(self):
        codes = {self_inspection_form.TIMING_SLOTS['constructing']}
        pages = self_inspection_form.stage_pages(self._stages(), codes)
        self.assertEqual([(p.letter, p.stage.name) for p in pages], [('B', '施工中')])
        box = pages[0].timingBox
        self.assertEqual((box.beforeConstruction, box.constructing, box.afterConstruction), ('□', '■', '□'))

    def test_nothing_checked_prints_all(self):
        pages = self_inspection_form.stage_pages(self._stages(), set())
        self.assertEqual([p.letter for p in pages], ['A', 'B', 'C'])

    def test_unknown_stage_names_use_position(self):
        stages = [SimpleNamespace(name='檢查項目', items=[])]
        pages = self_inspection_form.stage_pages(stages, {self_inspection_form.TIMING_SLOTS['beforeConstruction']})
        self.assertEqual([p.letter for p in pages], ['A'], '對不上檢查時機就全部印，不能整張不見')
