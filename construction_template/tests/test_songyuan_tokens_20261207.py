# -*- coding: utf-8 -*-
"""淞源版樣板要用的新欄位（2026-12-07，淞源 1126 清單 m1126-15、m1126-22）。

* 自主檢查表單張：「施工相片表」一頁三列——inspection.photoSheetPages（每頁 rows 三列，不足補空白列）、
  inspection.shortName（分項工程名稱去掉「自主檢查表／工程」字尾）。左欄：照片有填說明印說明，沒填印短名稱。
* 營造版施工日誌第一聯：契約編號 project.contractNo。
樣板本身是淞源兩案的案件專用樣板（odoo18-docker/tools/songyuan_forms/），這裡鎖對照表給的值，
另用一份小樣板走真的守門與套印。舊欄位（images、imagePages、evenImagesIndex、日誌其他 token）不變。
"""

import base64
import datetime
import io
import os
import tempfile
import zipfile

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_template.mappings import daily_log_c1, self_inspection_form
from odoo.addons.construction_template.utils import docx_render, template_probe, template_tokens
from odoo.addons.construction_template.utils.template_render import _render_placeholder

from .common import blank_template, docx_texts

TYPE_NAME = '混凝土工程自主檢查表'
SHORT = '混凝土'
# 依拍攝先後的四張照片的說明：空白與只有空格的都算「沒填」
CAPTIONS = ['', '模板內部清潔', '', '   ']
EXPECTED_LABELS = [SHORT, '模板內部清潔', SHORT, SHORT, '', '']   # 兩頁、第二頁補兩列空白
CONTRACT_NO = '高字第115061號'
SHOT_TIME_UTC = datetime.time(2, 0)
WP_INLINE = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline'


def _png(width):
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (width, 60), (30, 120, 200)).save(buf, format='PNG')
    return buf.getvalue()


def _sheet_template():
    """只有相片表那一段的小樣板（寫法同淞源樣板：段落迴圈包表格列迴圈）"""
    import docx
    doc = docx.Document()
    doc.add_paragraph('{%p for page in inspection.photoSheetPages %}')
    doc.add_paragraph('施工相片表 {{ inspection.shortName }}')
    table = doc.add_table(rows=3, cols=2)
    table.rows[0].cells[0].text = '{%tr for row in page.rows %}'
    table.rows[1].cells[0].text = '檢查項目：{{ row.label }}'
    table.rows[1].cells[1].text = '{{ row.image }}'
    table.rows[2].cells[0].text = '{%tr endfor %}'
    doc.add_paragraph('{%p endfor %}')
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


@tagged('post_install', '-at_install', 'construction_template')
class TestPhotoSheetPages(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({
            'name': '相片表測試', 'code': 'TPL-SHEET', 'project_type': 'general',
            'company_id': cls.env.company.id})
        cls.itype = cls.env['self.inspection.type'].create({'name': TYPE_NAME, 'project_id': cls.project.id})
        cls.insp = cls.env['general.self.inspection'].create({
            'name': 'SI-SHEET-1', 'sub_project_name': TYPE_NAME, 'project_id': cls.project.id,
            'inspection_type_id': cls.itype.id, 'inspection_date': fields.Date.today()})
        base_day = fields.Date.today() - datetime.timedelta(days=len(CAPTIONS))
        # 故意倒著建：印出來要照拍攝日期由舊到新，不是建立順序
        for index in reversed(range(len(CAPTIONS))):
            att = cls.env['ir.attachment'].create({
                'name': 'sheet_%d.png' % index, 'datas': base64.b64encode(_png(80 + index * 20)),
                'mimetype': 'image/png', 'public': False, 'res_model': 'supervision.photo'})
            cls.env['supervision.photo'].create({
                'project_id': cls.project.id, 'attachment_id': att.id, 'general_inspection_id': cls.insp.id,
                'description': CAPTIONS[index],
                # 拍攝日期由拍攝時間算（台灣日期），只填日期會被蓋掉；UTC 02:00＝台灣 10:00
                'shot_at': datetime.datetime.combine(base_day + datetime.timedelta(days=index), SHOT_TIME_UTC)})

    def test_three_rows_per_page_padded_with_blank_rows(self):
        pages = self_inspection_form.build_context(self.insp)['inspection'].photoSheetPages
        self.assertEqual([len(page.rows) for page in pages], [3, 3])
        rows = [row for page in pages for row in page.rows]
        self.assertEqual([row.label for row in rows], EXPECTED_LABELS)
        self.assertEqual([row.isEmpty for row in rows], [False] * 4 + [True] * 2)
        self.assertEqual([row.image['__image__'] is None for row in rows], [False] * 4 + [True] * 2)
        for row in rows[:4]:
            self.assertEqual(row.image['max_width_cm'], self_inspection_form.PHOTO_SHEET_MAX_WIDTH_CM)
            self.assertEqual(row.image['max_height_cm'], self_inspection_form.PHOTO_SHEET_MAX_HEIGHT_CM)
            self.assertTrue(row.date)

    def test_old_photo_tokens_unchanged(self):
        """一頁兩張的舊欄位照舊：說明沒填時仍退回檔名（11-30 使用者選維持）；只有空格的照舊原樣"""
        inspection = self_inspection_form.build_context(self.insp)['inspection']
        self.assertEqual(len(inspection.images), 4)
        self.assertEqual([image.description for image in inspection.images],
                         ['sheet_0.png', '模板內部清潔', 'sheet_2.png', CAPTIONS[3]])
        self.assertEqual(len(inspection.imagePages), 2)
        self.assertEqual(inspection.evenImagesIndex, [0, 2])

    def test_no_photos_no_sheet_page(self):
        insp = self.env['general.self.inspection'].create({
            'name': 'SI-SHEET-0', 'sub_project_name': TYPE_NAME, 'project_id': self.project.id,
            'inspection_type_id': self.itype.id, 'inspection_date': fields.Date.today()})
        self.assertEqual(self_inspection_form.build_context(insp)['inspection'].photoSheetPages, [])

    def test_short_name(self):
        cases = {
            '混凝土工程自主檢查表': '混凝土',
            '鋼筋工程': '鋼筋',
            '模板': '模板',
            '工地環境清潔及交通維持安全措施檢查表': '工地環境清潔及交通維持安全措施',
            '工程': '工程',              # 整個名稱就是字尾：不去掉，免得印空白
            '自主檢查表': '自主檢查表',     # 同一組的短字尾（檢查表）不再接著去
            '工程自主檢查表': '工程',
            '': '',
        }
        self.assertEqual({name: self_inspection_form.short_name(name) for name in cases}, cases)
        self.assertEqual(self_inspection_form.build_context(self.insp)['inspection'].shortName, SHORT)

    def test_sheet_template_passes_guard_and_renders(self):
        """用新欄位寫的樣板：守門認得、套印出來六列（四張照片＋兩列空白）、左欄印對的字"""
        raw = _sheet_template()
        xml = template_probe.probe(raw).xml
        self.assertEqual(template_tokens.unknown_tokens(xml, self_inspection_form.TOKEN_SCHEMA), [])
        data = docx_render.render(raw, self_inspection_form.build_context(self.insp))
        from lxml import etree
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            root = etree.fromstring(zf.read('word/document.xml'))
        self.assertEqual(len(list(root.iter(WP_INLINE))), len(CAPTIONS))
        text = docx_texts(data)['word/document.xml']
        self.assertEqual(text.count('檢查項目：'), len(EXPECTED_LABELS))
        self.assertEqual(text.count('檢查項目：%s' % SHORT), EXPECTED_LABELS.count(SHORT))
        self.assertIn('檢查項目：模板內部清潔', text)
        self.assertEqual(text.count('施工相片表 %s' % SHORT), 2)
        self.assertNotIn('{{', text)


@tagged('post_install', '-at_install', 'construction_template')
class TestDailyLogC1ContractNo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.project = cls.env['project.project'].create({
            'name': '契約編號測試', 'code': 'TPL-C1NO', 'project_type': 'general', 'state': 'construction',
            'company_id': company.id, 'contract_no': CONTRACT_NO})
        cls.env['progress.schedule'].create({
            'project_id': cls.project.id, 'change_date': fields.Date.today()}).write({'state': 'active'})
        employee = cls.env['hr.employee'].create({'name': '契約編號測試員工', 'company_id': company.id})
        cls.sheet = cls.env['daily.log.sheet'].create({
            'supervision_project_id': cls.project.id, 'company_id': company.id,
            'employee_id': employee.id, 'log_date': fields.Date.today()})

    def test_contract_no_token(self):
        self.assertEqual(daily_log_c1.build_context(self.sheet)['project.contractNo'], CONTRACT_NO)
        self.project.contract_no = False
        self.assertEqual(daily_log_c1.build_context(self.sheet)['project.contractNo'], '')

    def test_default_template_output_unchanged_by_new_token(self):
        """系統預設樣板沒有契約編號這一格：套印結果不會多出契約編號"""
        with tempfile.TemporaryDirectory() as tmp:
            data = _render_placeholder(blank_template('daily_log_c1.xlsx'), os.path.join(tmp, 'out.xlsx'),
                                       daily_log_c1, self.sheet)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            body = b''.join(zf.read(name) for name in zf.namelist() if name.endswith('.xml'))
        self.assertNotIn(CONTRACT_NO.encode('utf-8'), body)
