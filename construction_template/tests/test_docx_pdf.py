# -*- coding: utf-8 -*-
"""自主檢查表轉 PDF（手機直接列印；淞源 1126，2026-11-30）。

驗的是使用者拿到的那份 PDF：開得起來、照片頁數對、每張照片的說明都在、字是楷體。
轉檔環境不齊（沒有 LibreOffice 或沒有標楷體）在這裡算**失敗**，不是略過——
沒跑到轉檔就不能說 PDF 是好的；映像要照 odoo18-docker/Dockerfile ① 與 fonts-cjk-tc.conf 重建。
"""
import base64
import io
import math
import os
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_template.utils import docx_pdf

from .common import blank_template

PHOTO_COUNT = 3
# 與 mappings/self_inspection_form.PHOTOS_PER_PAGE 相同；測試獨立寫一份（那邊改了這裡要紅）
PHOTOS_PER_PAGE = 2
PHOTO_LABEL = '拍攝日期'          # 樣板照片頁每張照片下面那一行的固定字樣
KAI_FONT_MARK = 'kai'             # 楷體在 PDF 內嵌字型名稱裡的共同字樣（TW-MOE-Std-Kai、DFKaiShu、UKai）
TRANSLATE_LOGGER = 'odoo.tools.translate'
PHOTO_WIDTH, PHOTO_HEIGHT = 640, 480
SOFFICE = docx_pdf.SOFFICE_BIN
PROFILE_ARG_PREFIX = '-env:UserInstallation=file://'   # LibreOffice 指定設定檔位置的參數


def _png(shade):
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (PHOTO_WIDTH, PHOTO_HEIGHT), (shade, 90, 60)).save(buf, format='PNG')
    return buf.getvalue()


def _pdf_page_texts(pdf):
    """PDF bytes → 每頁的文字（去掉空白，免得字距造成的空格影響比對）。"""
    from pdfminer.high_level import extract_text
    from pdfminer.pdfpage import PDFPage
    count = len(list(PDFPage.get_pages(io.BytesIO(pdf))))
    return [''.join(extract_text(io.BytesIO(pdf), page_numbers=[i]).split()) for i in range(count)]


def _pdf_font_names(pdf):
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdftypes import resolve1
    names = set()
    for page in PDFPage.get_pages(io.BytesIO(pdf)):
        resources = resolve1(page.resources) or {}
        for ref in (resolve1(resources.get('Font')) or {}).values():
            base = resolve1((resolve1(ref) or {}).get('BaseFont'))
            names.add(getattr(base, 'name', str(base)))
    return names


@tagged('post_install', '-at_install', 'construction_template')
class TestDocxPdf(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({
            'name': 'PDF 列印測試工程', 'code': 'TPL-PDF',
            'project_type': 'general', 'company_id': cls.env.company.id,
        })
        # 樣板直接掛在檢查類型上（系統預設那一份），不靠測試庫裡剛好有沒有灌預設樣板
        with open(blank_template('self_inspection_form.docx'), 'rb') as handle:
            template = handle.read()
        cls.itype = cls.env['self.inspection.type'].create({
            'name': '土方開挖', 'project_id': cls.project.id,
            'template_file': base64.b64encode(template),
            'template_filename': 'self_inspection_form.docx',
        })
        cls.insp = cls.env['general.self.inspection'].create({
            'name': 'SI-PDF-1', 'sub_project_name': '北側基礎',
            'project_id': cls.project.id, 'inspection_type_id': cls.itype.id,
            'inspection_date': fields.Date.today(), 'inspection_location': '0K+100',
        })
        cls.env['general.self.inspection.item'].create({
            'inspection_id': cls.insp.id, 'check_item': '開挖高程'})
        cls.captions = ['說明甲：開挖完成面', '說明乙：邊坡修整', '說明丙：排水溝']
        assert len(cls.captions) == PHOTO_COUNT
        for index, caption in enumerate(cls.captions):
            att = cls.env['ir.attachment'].create({
                'name': 'pdf_%d.png' % index, 'datas': base64.b64encode(_png(60 + index * 60)),
                'mimetype': 'image/png', 'public': False, 'res_model': 'supervision.photo'})
            cls.env['supervision.photo'].create({
                'project_id': cls.project.id, 'attachment_id': att.id,
                'general_inspection_id': cls.insp.id, 'description': caption,
                'shot_date': fields.Date.today()})

    def setUp(self):
        super().setUp()
        # 「能不能轉」的結果記在行程裡；每支測試前後清掉，免得 patch 過的結果留給別支
        docx_pdf.unavailable_reason.cache_clear()
        self.addCleanup(docx_pdf.unavailable_reason.cache_clear)

    # ── 真的轉一次 ──────────────────────────────────────────────────────
    def test_inspection_form_pdf_has_photos_captions_and_kai_font(self):
        reason = docx_pdf.unavailable_reason()
        self.assertFalse(reason, '這個環境不能轉 PDF（%s）：映像要有 libreoffice-writer 與標楷體對照，'
                                 '見 odoo18-docker/Dockerfile 與 fonts-cjk-tc.conf' % reason)
        _docx, docx_name = self.insp.render_inspection_form()
        pdf, name = self.insp._render_inspection_form_pdf()

        self.assertTrue(pdf.startswith(b'%PDF'), '產出的不是 PDF：開頭 %r' % pdf[:8])
        self.assertEqual(name, docx_name[:-len('.docx')] + '.pdf', '檔名只換副檔名')

        pages = _pdf_page_texts(pdf)
        photo_pages = [text for text in pages if PHOTO_LABEL in text]
        self.assertEqual(len(photo_pages), math.ceil(PHOTO_COUNT / PHOTOS_PER_PAGE),
                         '照片頁數不對（一頁 %d 張、共 %d 張）；各頁：%s'
                         % (PHOTOS_PER_PAGE, PHOTO_COUNT, [p[:30] for p in pages]))
        self.assertEqual(sum(text.count(PHOTO_LABEL) for text in pages), PHOTO_COUNT,
                         '每張照片下面都要有「%s」那一行' % PHOTO_LABEL)
        whole = ''.join(pages)
        for caption in self.captions:
            self.assertIn(caption, whole, '照片說明沒印出來')
        self.assertIn('自主檢查表', whole)
        self.assertIn('SI-PDF-1', whole, '檢查表編號沒印出來')
        self.assertIn('開挖高程', whole, '檢查項目沒印出來')

        fonts = _pdf_font_names(pdf)
        self.assertTrue(any(KAI_FONT_MARK in font.lower() for font in fonts),
                        '表單是標楷體，PDF 裡卻沒有楷體字型（被換字了）：%s' % sorted(fonts))

    # ── 環境不齊：講清楚原因、不出檔 ────────────────────────────────────
    def test_no_libreoffice_refuses_with_reason(self):
        real_which = docx_pdf.shutil.which
        with patch.object(docx_pdf.shutil, 'which',
                          side_effect=lambda name, *a, **k: None if name == SOFFICE else real_which(name, *a, **k)):
            self.assertFalse(docx_pdf.pdf_available())
            self.assertFalse(self.env['general.self.inspection']._inspection_form_pdf_available())
            with self.assertRaisesRegex(UserError, 'LibreOffice'):
                docx_pdf.docx_to_pdf(b'not used')

    def test_missing_kai_font_refuses_instead_of_substituting(self):
        with patch.object(docx_pdf.shutil, 'which', return_value='/usr/bin/x'), \
                patch.object(docx_pdf, '_font_installed', return_value=False), \
                patch.object(docx_pdf.subprocess, 'run') as run, \
                self.assertNoLogs(TRANSLATE_LOGGER, level='WARNING'):
            # assertNoLogs：這幾個函式不在模型方法裡，訊息包 _() 的話 Odoo 每次都印一筆帶堆疊的警告
            self.assertFalse(docx_pdf.pdf_available())
            with self.assertRaisesRegex(UserError, '標楷體'):
                self.insp._render_inspection_form_pdf()
            run.assert_not_called()

    def test_conversion_failure_is_user_error_not_crash(self):
        """soffice 回非 0 或沒產出檔：UserError（前台會帶訊息轉回詳情頁），不是 500。"""
        failed = type('Proc', (), {'returncode': 1, 'stderr': b'boom', 'stdout': b''})()
        with patch.object(docx_pdf, 'unavailable_reason', return_value=''), \
                patch.object(docx_pdf.subprocess, 'run', return_value=failed), \
                self.assertNoLogs(TRANSLATE_LOGGER, level='WARNING'), \
                self.assertLogs(docx_pdf._logger, level='ERROR') as logs:
            with self.assertRaisesRegex(UserError, '產生 PDF 失敗'):
                docx_pdf.docx_to_pdf(b'x')
        # 使用者看到的是白話訊息；soffice 的輸出留在 log 給管理員查
        self.assertIn('boom', ''.join(logs.output))

    def test_conversion_runs_in_same_environment_as_font_check(self):
        """轉檔不能改 HOME：fontconfig 從 HOME 找帳號自己裝的字型，改了就會「檢查說有標楷體、轉檔時找不到」，
        印出被換字的 PDF 而且沒有錯誤（2026-12-07，正式站的標楷體放在資料目錄）。
        設定檔改用 -env:UserInstallation 指到這次轉檔自己的暫存夾（同時轉多份不互鎖）。"""
        seen = {}

        def fake_run(args, **kwargs):
            seen['args'], seen['kwargs'] = list(args), kwargs
            outdir = args[args.index('--outdir') + 1]
            with open(os.path.join(outdir, 'form.pdf'), 'wb') as handle:
                handle.write(docx_pdf.PDF_MAGIC + b'-1.7 fake')
            return type('Proc', (), {'returncode': 0, 'stderr': b'', 'stdout': b''})()

        with patch.object(docx_pdf, 'unavailable_reason', return_value=''), \
                patch.object(docx_pdf.subprocess, 'run', side_effect=fake_run):
            pdf = docx_pdf.docx_to_pdf(b'x')
        self.assertTrue(pdf.startswith(docx_pdf.PDF_MAGIC))
        env = seen['kwargs'].get('env')
        self.assertTrue(env is None or env.get('HOME') == os.environ.get('HOME'),
                        '轉檔時 HOME 被改掉了：放在帳號家目錄的字型會找不到')
        outdir = seen['args'][seen['args'].index('--outdir') + 1]
        profiles = [a for a in seen['args'] if a.startswith(PROFILE_ARG_PREFIX)]
        self.assertEqual(len(profiles), 1, '要用 -env:UserInstallation 給這次轉檔自己的設定檔')
        profile_dir = profiles[0][len(PROFILE_ARG_PREFIX):]
        self.assertEqual(os.path.dirname(profile_dir), outdir, '設定檔要放在這次轉檔的暫存夾裡（用完一起刪）')
        self.assertFalse(os.path.exists(outdir), '暫存夾用完要刪掉')

    # ── 與 Word 匯出同一道守衛，而且先於套印 ────────────────────────────
    def test_guard_runs_before_rendering(self):
        model = type(self.insp)
        with patch.object(model, '_restricted_export_guard', side_effect=AccessError('擋')), \
                patch.object(model, 'render_inspection_form') as render:
            with self.assertRaises(AccessError):
                self.insp._render_inspection_form_pdf()
            render.assert_not_called()

    def test_pdf_filename(self):
        self.assertEqual(docx_pdf.pdf_filename('土方_GSI-1.docx'), '土方_GSI-1.pdf')
        self.assertEqual(docx_pdf.pdf_filename('土方_GSI-1.DOCX'), '土方_GSI-1.pdf')
        self.assertEqual(docx_pdf.pdf_filename('沒有副檔名'), '沒有副檔名.pdf')
