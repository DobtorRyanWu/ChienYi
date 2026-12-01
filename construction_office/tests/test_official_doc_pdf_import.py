# -*- coding: utf-8 -*-
"""電子公文 PDF 自動帶欄位（淞源 11-26 清單、使用者 11-28 定案：抽電子公文 PDF 的文字；掃描檔照舊手填）。

測試檔在 tests/data：用 Chromium 印出來的合成公文（內容是假的，不含真人與真案資料；
排版仿政府公文：騎縫的「裝訂線」與一排「.」、主旨跨行、全形數字、整頁擠成一行的稿）。
"""
import base64
import json
import os
import time
import zlib
from datetime import date
from io import BytesIO

from werkzeug.datastructures import FileStorage

from odoo.addons.website.tools import MockRequest
from odoo.tests import Form, tagged

from ..controllers.portal_official_doc import ConstructionOfficialDocPortal
from ..models import official_doc_pdf as pdf
from .common import OfficeCase

DATA_DIR = os.path.join(os.path.dirname(__file__), 'data')
TAIPEI_SUBJECT = '貴公司提送之「測試區箱涵新建工程」（契約編號：T-115-01-000001）開工報告表，本處同意核定，復請查照。'


def _sample(name):
    with open(os.path.join(DATA_DIR, name), 'rb') as handle:
        return handle.read()


BOMB_DECOMPRESSED_MB = 1024     # 解壓炸彈：內容流解開的大小（超過子行程記憶體上限）
BOMB_SLACK_SECONDS = 10         # 時間上限外多給的餘裕（產生炸彈本身也要幾秒）
MEGABYTE = 1024 * 1024


def _bomb_pdf(decompressed_mb):
    """一頁的 PDF，內容流是 FlateDecode 壓過的 decompressed_mb MB 空白（壓縮後約千分之一大小）。"""
    packer = zlib.compressobj(9)
    chunk = b' ' * MEGABYTE
    stream = b''.join(packer.compress(chunk) for _ in range(decompressed_mb)) + packer.flush()
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << >> >>',
        b'<< /Length %d /Filter /FlateDecode >>\nstream\n' % len(stream) + stream + b'\nendstream',
    ]
    body, offsets = b'%PDF-1.4\n', []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b'%d 0 obj\n' % number + content + b'\nendobj\n'
    xref = len(body)
    body += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    body += b''.join(b'%010d 00000 n \n' % offset for offset in offsets)
    body += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, xref)
    return body


@tagged('post_install', '-at_install', 'construction_office')
class TestPdfFieldParser(OfficeCase):
    """純文字解析（不碰資料庫）。"""

    def test_taipei_letter_gives_four_fields(self):
        result = pdf.read_official_doc_pdf(_sample('gov_taipei.pdf'))
        self.assertEqual(result['status'], pdf.STATUS_OK)
        fields = result['fields']
        self.assertEqual(fields['subject'], TAIPEI_SUBJECT)
        self.assertEqual(fields['doc_date'], date(2026, 11, 26))
        self.assertEqual(fields['doc_number'], '北市工水工字第1153012345號')
        self.assertEqual(fields['organization'], '臺北市政府工務局水利工程處')
        self.assertEqual(fields['recipient'], '測試營造有限公司')

    def test_fullwidth_digits_and_date_without_republic_prefix(self):
        fields = pdf.read_official_doc_pdf(_sample('gov_newtaipei.pdf'))['fields']
        self.assertEqual(fields['doc_date'], date(2026, 11, 26))
        self.assertEqual(fields['doc_number'], '新北水工字第1150001234號')
        self.assertEqual(fields['organization'], '新北市政府水利局')
        self.assertEqual(fields['subject'], '有關貴公司函送護岸施工計畫審查意見案，請查照。')

    def test_everything_on_one_line_draft(self):
        """整頁擠成一行的稿（裝訂線黏在文字裡、欄位之間沒有換行）。"""
        fields = pdf.read_official_doc_pdf(_sample('gov_draft.pdf'))['fields']
        self.assertEqual(fields['doc_date'], date(2022, 11, 2))
        self.assertEqual(fields['doc_number'], '北市工水管字第1116058235號')
        self.assertEqual(fields['organization'], '臺北市政府工務局水利工程處')
        self.assertEqual(fields['subject'], '有關碼頭受損會勘紀錄案，復請查照。')

    def test_binding_margin_noise_is_filtered(self):
        text = pdf.clean_pdf_text('.\n\n.\n裝\n.\n\n主旨：測試\n訂\n\n線\n說明：')
        self.assertNotIn('裝', text)
        self.assertNotIn('訂', text)
        self.assertNotIn('線', text)
        self.assertEqual(pdf.parse_official_doc_text(text)['subject'], '測試')

    def test_scanned_pdf_gives_nothing_without_error(self):
        result = pdf.read_official_doc_pdf(_sample('scan.pdf'))
        self.assertEqual(result['status'], pdf.STATUS_SCANNED)
        self.assertEqual(result['fields'], {})

    def test_only_first_page_is_read(self):
        result = pdf.read_official_doc_pdf(_sample('page2_only.pdf'))
        self.assertNotIn('subject', result['fields'])
        self.assertNotIn('doc_number', result['fields'])

    def test_bad_input_never_raises(self):
        self.assertEqual(pdf.read_official_doc_pdf(b'')['status'], pdf.STATUS_NOT_PDF)
        self.assertEqual(pdf.read_official_doc_pdf(None)['status'], pdf.STATUS_NOT_PDF)
        self.assertEqual(pdf.read_official_doc_pdf(b'MZ\x90 not a pdf at all')['status'], pdf.STATUS_NOT_PDF)
        broken = _sample('gov_taipei.pdf')[:300]       # 檔頭對、內容被截斷
        result = pdf.read_official_doc_pdf(broken)
        self.assertIn(result['status'], (pdf.STATUS_UNREADABLE, pdf.STATUS_SCANNED))
        self.assertEqual(result['fields'], {})
        # 檔頭對、內容是亂碼
        self.assertEqual(pdf.read_official_doc_pdf(b'%PDF-1.4\n' + os.urandom(2048))['fields'], {})

    def test_decompression_bomb_is_unreadable_not_crash(self):
        """2026-12-01 審查 #1：約 1 MB 的 PDF、內容流解壓是 1 GiB。原本在 Odoo 行程裡解析會被 OOM kill；
        現在在有記憶體上限的子行程裡抽字，子行程被擋下、這邊回「讀不出來」。"""
        started = time.monotonic()
        result = pdf.read_official_doc_pdf(_bomb_pdf(BOMB_DECOMPRESSED_MB))
        self.assertEqual(result, {'status': pdf.STATUS_UNREADABLE, 'fields': {}})
        self.assertLess(time.monotonic() - started, pdf.CHILD_TIMEOUT_SECONDS + BOMB_SLACK_SECONDS)

    def test_upload_fields_are_not_stored(self):
        """上傳 PDF 的三個欄位只在表單上用，不建資料庫欄位（2026-12-01 審查附帶發現）。"""
        Doc = self.env['construction.official.doc']
        self.assertEqual([name for name in ('import_pdf', 'import_pdf_name', 'import_pdf_hint')
                          if Doc._fields[name].store], [])

    def test_oversized_file_is_refused_before_parsing(self):
        huge = b'%PDF-1.4\n' + b'0' * (pdf.MAX_PDF_BYTES + 1)
        result = pdf.read_official_doc_pdf(huge)
        self.assertEqual(result['status'], pdf.STATUS_TOO_LARGE)
        self.assertEqual(result['fields'], {})

    def test_roc_date_conversion(self):
        parse = pdf.parse_official_doc_text
        self.assertEqual(parse('發文日期：中華民國115年11月26日')['doc_date'], date(2026, 11, 26))
        self.assertEqual(parse('發文日期：１１５年１１月２６日')['doc_date'], date(2026, 11, 26))
        self.assertEqual(parse('發文日期： 中華民國 99 年 1 月 5 日')['doc_date'], date(2010, 1, 5))
        self.assertNotIn('doc_date', parse('發文日期：中華民國115年2月30日'), '不存在的日期不帶')
        self.assertNotIn('doc_date', parse('發文日期：中華民國0年1月1日'))

    def test_missing_pieces_are_left_out(self):
        self.assertEqual(pdf.parse_official_doc_text('隨便一段文字，沒有公文格式'), {})
        fields = pdf.parse_official_doc_text('主旨：只有主旨\n說明：')
        self.assertEqual(fields, {'subject': '只有主旨'})

    def test_subject_is_capped_and_plain_text(self):
        long_text = '主旨：' + '甲' * 1000 + '\n說明：'
        self.assertEqual(len(pdf.parse_official_doc_text(long_text)['subject']), pdf.MAX_SUBJECT_CHARS)
        fields = pdf.parse_official_doc_text('主旨：<script>alert(1)</script>\n說明：')
        self.assertEqual(fields['subject'], '<script>alert(1)</script>', '原樣當純文字，不做 HTML 處理')


@tagged('post_install', '-at_install', 'construction_office')
class TestPdfAutofillModel(OfficeCase):

    def test_only_empty_fields_are_filled(self):
        raw = _sample('gov_taipei.pdf')
        result = self.Doc._pdf_autofill(raw, current={})
        self.assertEqual(set(result['values']), {'subject', 'doc_date', 'doc_number', 'organization'})
        result = self.Doc._pdf_autofill(raw, current={'subject': '我自己寫的主旨', 'organization': '手填機關'})
        self.assertEqual(set(result['values']), {'doc_date', 'doc_number'})
        self.assertEqual(result['kept'], ['subject', 'organization'])

    def test_outgoing_uses_recipient_as_organization(self):
        raw = _sample('gov_taipei.pdf')
        incoming = self.Doc._pdf_autofill(raw, direction='incoming')['values']
        outgoing = self.Doc._pdf_autofill(raw, direction='outgoing')['values']
        self.assertEqual(incoming['organization'], '臺北市政府工務局水利工程處')
        self.assertEqual(outgoing['organization'], '測試營造有限公司')

    def test_scanned_returns_hint_and_no_values(self):
        result = self.Doc._pdf_autofill(_sample('scan.pdf'))
        self.assertEqual(result['values'], {})
        self.assertIn('掃描檔', result['message'])

    def test_backend_form_fills_blank_fields_and_keeps_typed_ones(self):
        raw = base64.b64encode(_sample('gov_taipei.pdf'))
        form = Form(self.Doc.with_user(self.staff).with_context(default_company_id=self.co_s.id))
        form.organization = '手填機關'
        form.import_pdf = raw
        self.assertEqual(form.subject, TAIPEI_SUBJECT)
        self.assertEqual(form.doc_number, '北市工水工字第1153012345號')
        self.assertEqual(form.organization, '手填機關', '已經有值的不覆蓋')
        self.assertEqual(form.doc_date, date(2026, 11, 26), '新單的公文日期預設是今天，視為沒填')
        self.assertIn('帶入', form.import_pdf_hint)
        doc = form.save()
        self.assertEqual(doc.subject, TAIPEI_SUBJECT)
        self.assertEqual(len(doc.attachment_ids), 1, '上傳的 PDF 一併存成這筆公文的附件')
        self.assertEqual(doc.attachment_ids.mimetype, 'application/pdf')

    def test_create_with_upload_keeps_file_name_and_does_not_store_transient_fields(self):
        doc = self.Doc.with_user(self.staff).create({
            'subject': '附 PDF', 'company_id': self.co_s.id, 'import_pdf': base64.b64encode(_sample('scan.pdf')),
            'import_pdf_name': '核准函.pdf', 'import_pdf_hint': '不該存'})
        self.assertEqual(doc.attachment_ids.mapped('name'), ['核准函.pdf'])
        doc.write({'import_pdf': base64.b64encode(_sample('scan.pdf')), 'import_pdf_name': '補件.pdf'})
        doc.invalidate_recordset()
        self.assertEqual(sorted(doc.attachment_ids.mapped("name")), ["核准函.pdf", "補件.pdf"])

    def test_backend_form_scanned_keeps_everything_blank(self):
        form = Form(self.Doc.with_user(self.staff).with_context(default_company_id=self.co_s.id))
        form.import_pdf = base64.b64encode(_sample('scan.pdf'))
        self.assertFalse(form.subject)
        self.assertFalse(form.doc_number)
        self.assertEqual(form.doc_date, self.today)
        self.assertIn('掃描檔', form.import_pdf_hint)
        form.subject = '手填主旨'
        self.assertTrue(form.save())

    def test_backend_saved_doc_does_not_overwrite_date(self):
        doc = self._doc('已存的公文', self.co_s, self.p1, doc_date=date(2026, 1, 5))
        form = Form(doc.with_user(self.staff))
        form.import_pdf = base64.b64encode(_sample('gov_taipei.pdf'))
        self.assertEqual(form.subject, '已存的公文')
        self.assertEqual(str(form.doc_date), '2026-01-05')
        self.assertEqual(form.doc_number, '北市工水工字第1153012345號', '空的文號會帶')


@tagged('post_install', '-at_install', 'construction_office')
class TestPortalPdfAutofill(OfficeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ctrl = ConstructionOfficialDocPortal()

    def _post(self, user, project, name='gov_taipei.pdf', content=None, **post):
        env = self.env(user=user)
        upload = FileStorage(stream=BytesIO(content if content is not None else _sample(name)),
                             filename=name, content_type='application/pdf')
        with MockRequest(env) as req:
            req.httprequest.files.get.return_value = upload
            req.params = dict(post)
            res = self.ctrl.official_doc_autofill(project.id, **post)
        return res.status_code, json.loads(res.get_data(as_text=True))

    def test_field_staff_gets_four_fields(self):
        status, data = self._post(self.sup_field, self.p1)
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 'ok')
        self.assertEqual(data['fields'], {
            'subject': TAIPEI_SUBJECT, 'doc_date': '2026-11-26',
            'doc_number': '北市工水工字第1153012345號', 'organization': '臺北市政府工務局水利工程處'})

    def test_values_already_typed_are_not_returned(self):
        _status, data = self._post(self.sup_field, self.p1, subject='先填好了', organization='手填')
        self.assertEqual(set(data['fields']), {'doc_date', 'doc_number'})

    def test_scanned_and_garbage_answer_200_with_hint_only(self):
        for name, content in (('scan.pdf', None), ('x.pdf', b'not a pdf')):
            status, data = self._post(self.sup_field, self.p1, name=name, content=content)
            self.assertEqual(status, 200)
            self.assertEqual(data['fields'], {})
            self.assertTrue(data['message'])
            self.assertNotIn('Traceback', json.dumps(data))

    def test_no_file_is_a_clean_400(self):
        env = self.env(user=self.sup_field)
        with MockRequest(env) as req:
            req.httprequest.files.get.return_value = None
            req.params = {}
            res = self.ctrl.official_doc_autofill(self.p1.id)
        self.assertEqual(res.status_code, 400)

    def test_viewer_role_is_refused(self):
        status, data = self._post(self.a_viewer, self.p1)
        self.assertEqual(status, 403)
        self.assertEqual(data.get('fields', {}), {})

    def test_user_who_cannot_see_the_project_is_refused(self):
        status, data = self._post(self.sup_outsider, self.p1)
        self.assertEqual(status, 403)
        self.assertEqual(data.get('fields', {}), {})
