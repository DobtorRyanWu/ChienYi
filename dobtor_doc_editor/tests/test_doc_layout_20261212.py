# -*- coding: utf-8 -*-
"""文件排版（2026-12-12）：後台文件畫面 B、範本卡片牆＋表格＋設定頁 C。

使用者原話：「印出或匯出文件有固定格式，不能更動!」「後台編輯文件選b」
「範本清單設定頁全部都要但可以切換，我主要要看 B 縮圖卡片牆」。
"""
import base64
import io
from unittest.mock import patch

from PIL import Image

from odoo.tests import Form
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.dobtor_doc_editor.models.doc_document_layout import (
    MARGIN_PRESETS, cm_to_px, px_to_cm)
from odoo.addons.dobtor_doc_editor.models.doc_template_layout import _strip_remote_sources

FAKE_PDF = b'%PDF-1.4 fake preview'
EDITOR_GROUPS = 'base.group_user,dobtor_doc_editor.group_doc_editor'


def _tiny_jpeg():
    buffer = io.BytesIO()
    Image.new('RGB', (12, 16), (255, 255, 255)).save(buffer, format='JPEG')
    return buffer.getvalue()


@tagged('post_install', '-at_install', 'dobtor_doc_editor', 'doc_layout')
class TestDocMarginPresets(TransactionCase):
    """邊距改用公分＋窄／標準／寬：存的仍是 px，換算來回不改值。"""

    def setUp(self):
        super().setUp()
        self.doc = self.env['doc.document'].create({'name': '邊距測試', 'content_html': '<p>x</p>'})

    def test_default_96px_is_normal_2_54cm(self):
        self.assertEqual(self.doc.margin_preset, 'normal')
        self.assertAlmostEqual(self.doc.margin_top_cm, 2.54)
        self.assertIn('邊距標準', self.doc.layout_summary)

    def test_round_trip_never_changes_px(self):
        # 0.01 公分 ≈ 0.38 px：任何整數 px 換成公分再換回來都要是原值
        for px in list(range(0, 400)):
            self.assertEqual(cm_to_px(px_to_cm(px)), px, f'{px} px 換算回來變了')

    def test_pick_preset_writes_px(self):
        self.doc.margin_preset = 'narrow'
        self.assertEqual(
            (self.doc.margin_top, self.doc.margin_bottom, self.doc.margin_left, self.doc.margin_right),
            MARGIN_PRESETS['narrow'])
        self.doc.margin_preset = 'wide'
        self.assertEqual(
            (self.doc.margin_top, self.doc.margin_bottom, self.doc.margin_left, self.doc.margin_right),
            (96, 96, 192, 192))
        self.assertAlmostEqual(self.doc.margin_left_cm, 5.08)

    def test_custom_cm_writes_px_and_becomes_custom(self):
        self.doc.margin_left_cm = 3.0
        self.assertEqual(self.doc.margin_left, 113)
        self.assertEqual(self.doc.margin_top, 96, '只改左邊，其他邊不動')
        self.assertEqual(self.doc.margin_preset, 'custom')

    def test_custom_choice_alone_keeps_values(self):
        self.doc.write({'margin_left': 72})
        self.doc.margin_preset = 'custom'
        self.assertEqual(self.doc.margin_left, 72)

    def test_unrelated_save_keeps_margins(self):
        self.doc.write({'margin_top': 77, 'margin_left': 101})
        self.doc.write({'name': '只改名字'})
        self.assertEqual((self.doc.margin_top, self.doc.margin_left), (77, 101))

    def test_form_preset_and_cm_onchange(self):
        """表單上選預設 → px 與公分馬上跟著換；選自訂填公分 → 存成 px。"""
        with Form(self.doc) as form:
            form.margin_preset = 'wide'
            self.assertEqual(form.margin_left, 192)
            self.assertAlmostEqual(form.margin_left_cm, 5.08)
        self.assertEqual(self.doc.margin_right, 192)
        with Form(self.doc) as form:
            form.margin_preset = 'custom'
            form.margin_top_cm = 1.5
        self.assertEqual(self.doc.margin_top, cm_to_px(1.5))
        self.assertEqual(self.doc.margin_left, 192, '自訂只改有填的那一邊')

    def test_summary_mentions_template_scope(self):
        shared = self.env['doc.template'].create({'name': '共用範本', 'content_html': '<p>a</p>'})
        self.doc.template_id = shared
        self.assertEqual(self.doc.template_scope_label, '全站共用')
        self.assertIn('共用範本（全站共用）', self.doc.layout_summary)

    def test_source_record_ref_only_when_readable(self):
        partner = self.env['res.partner'].create({'name': '單據對象'})
        model = self.env['ir.model']._get('res.partner')
        self.doc.write({'model_id': model.id, 'res_id': partner.id})
        self.assertEqual(self.doc.source_record_ref, partner)
        self.doc.write({'res_id': 999999999})
        self.assertFalse(self.doc.source_record_ref, '單據不存在就不顯示，不能讓表單壞掉')

    def test_views_load(self):
        form = self.env['doc.document'].get_view(view_type='form')['arch']
        for marker in ('doc_page_preview', 'doc_side_toggle', 'margin_preset',
                       'action_quick_preview', 'action_reapply_template',
                       'action_export_pdf', 'action_export_docx', 'action_open_editor'):
            self.assertIn(marker, form, f'文件表單少了 {marker}')


@tagged('post_install', '-at_install', 'dobtor_doc_editor', 'doc_layout')
class TestDocPagePreviewRoute(HttpCase):
    """整頁預覽：和「匯出 PDF」同一個 _generate_pdf、帶同一個綁定單據；只給讀得到的後台帳號；不留附件。"""

    def setUp(self):
        super().setUp()
        self.owner = new_test_user(self.env, login='layout_owner', groups=EDITOR_GROUPS,
                                   password='layout_owner_pw_1')
        self.colleague = new_test_user(self.env, login='layout_colleague', groups=EDITOR_GROUPS,
                                       password='layout_colleague_pw_1')
        self.other = new_test_user(self.env, login='layout_other', groups=EDITOR_GROUPS,
                                   password='layout_other_pw_1')
        # 讀不到的情境：別家公司的文件。同公司的編輯者讀得到公司內所有文件
        # （既有規則「公司隔離」與「擁有者或協作者」是同一群組，OR），所以要用別家公司的文件來測
        self.other_company = self.env['res.company'].create({'name': '別家公司（排版測試）'})
        self.foreign_doc = self.env['doc.document'].sudo().create({
            'name': '別家公司的文件',
            'content_html': '<p>別家</p>',
            'company_id': self.other_company.id,
        })
        self.foreign_url = f'/dobtor_doc/page_preview/{self.foreign_doc.id}'
        self.portal = new_test_user(self.env, login='layout_portal', groups='base.group_portal',
                                    password='layout_portal_pw_1')
        self.partner = self.env['res.partner'].create({'name': '綁定的單據'})
        self.doc = self.env['doc.document'].with_user(self.owner).create({
            'name': '預覽測試',
            'content_html': '<p>內容</p>',
            'model_id': self.env['ir.model']._get('res.partner').id,
            'res_id': self.partner.id,
        })
        self.url = f'/dobtor_doc/page_preview/{self.doc.id}'

    def _patch_generate(self, calls):
        Doc = type(self.env['doc.document'])

        def fake(doc_self, record=None):
            calls.append((doc_self.id, record))
            return FAKE_PDF
        return patch.object(Doc, '_generate_pdf', fake)

    def test_owner_gets_inline_pdf_same_as_export_and_no_attachment(self):
        attachments_before = self.env['ir.attachment'].sudo().search_count(
            [('res_model', '=', 'doc.document'), ('res_id', '=', self.doc.id)])
        logs_before = self.env['doc.editor.export.log'].sudo().search_count([])
        calls = []
        self.authenticate('layout_owner', 'layout_owner_pw_1')
        with self._patch_generate(calls):
            response = self.url_open(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Content-Type'], 'application/pdf')
        self.assertTrue(response.headers['Content-Disposition'].startswith('inline'))
        self.assertEqual(response.content, FAKE_PDF)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], self.doc.id)
        self.assertEqual(calls[0][1], self.partner, '要帶綁定的單據，和匯出 PDF 一樣')
        self.assertEqual(self.env['ir.attachment'].sudo().search_count(
            [('res_model', '=', 'doc.document'), ('res_id', '=', self.doc.id)]), attachments_before,
            '預覽不可留下附件')
        self.assertEqual(self.env['doc.editor.export.log'].sudo().search_count([]), logs_before,
                         '預覽不算一次匯出')

    def test_same_company_editor_follows_existing_rules(self):
        # 預覽只照文件既有的讀取規則：同公司的編輯者本來就讀得到 → 也看得到預覽（不放寬也不收緊）
        self.assertTrue(self.doc.with_user(self.colleague).has_access('read'))
        calls = []
        self.authenticate('layout_colleague', 'layout_colleague_pw_1')
        with self._patch_generate(calls):
            response = self.url_open(self.url)
        self.assertEqual(response.status_code, 200)

    def test_other_company_doc_not_collaborator_gets_404(self):
        self.assertFalse(self.foreign_doc.with_user(self.other).has_access('read'))
        calls = []
        self.authenticate('layout_other', 'layout_other_pw_1')
        with self._patch_generate(calls):
            response = self.url_open(self.foreign_url)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(calls, '讀不到就不能產生')

    def test_collaborator_on_other_company_doc_can_preview(self):
        self.foreign_doc.collaborator_ids = [(4, self.other.id)]
        self.assertTrue(self.foreign_doc.with_user(self.other).has_access('read'))
        calls = []
        self.authenticate('layout_other', 'layout_other_pw_1')
        with self._patch_generate(calls):
            response = self.url_open(self.foreign_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls[0][0], self.foreign_doc.id)

    def test_portal_user_gets_404_even_as_collaborator(self):
        self.doc.sudo().collaborator_ids = [(4, self.portal.id)]
        calls = []
        self.authenticate('layout_portal', 'layout_portal_pw_1')
        with self._patch_generate(calls):
            response = self.url_open(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(calls)

    def test_missing_document_404(self):
        self.authenticate('layout_owner', 'layout_owner_pw_1')
        response = self.url_open('/dobtor_doc/page_preview/999999999')
        self.assertEqual(response.status_code, 404)

    def test_generation_error_shows_message_not_500(self):
        Doc = type(self.env['doc.document'])

        def boom(doc_self, record=None):
            raise RuntimeError('wkhtmltopdf 壞了')
        self.authenticate('layout_owner', 'layout_owner_pw_1')
        with patch.object(Doc, '_generate_pdf', boom), \
                mute_logger('odoo.addons.dobtor_doc_editor.controllers.doc_form_preview'):
            response = self.url_open(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('預覽產生失敗', response.text)
        self.assertNotIn('wkhtmltopdf 壞了', response.text, '內部錯誤訊息不外露')


@tagged('post_install', '-at_install', 'dobtor_doc_editor', 'doc_layout')
class TestDocTemplateLayout(TransactionCase):
    """範本卡片牆縮圖、設定頁〔中文〕顯示、所屬標籤。"""

    def setUp(self):
        super().setUp()
        self.Template = self.env['doc.template']
        self.partner_model = self.env['ir.model']._get('res.partner')

    # ─── 〔中文〕顯示 ───

    def test_tokens_shown_as_chinese_labels(self):
        tpl = self.Template.create({
            'name': '會議記錄',
            'model_id': self.partner_model.id,
            'field_aliases': {'會議名稱': 'object.name', 'subject': 'object.name'},
            'content_html': '<p>會議：{{ subject }}；地點：《會議地點》；其他：{{ foo_bar }}；'
                            '欄位：{{ email }}</p>',
        })
        shown = str(tpl.content_preview_html)
        self.assertIn('〔會議名稱〕', shown, '別名對映裡同一個運算式的中文 key')
        self.assertIn('〔會議地點〕', shown, '《中文 token》照中文顯示')
        self.assertIn('〔foo_bar〕', shown, '找不到中文名稱就顯示原變數名')
        self.assertIn(f"〔{self.env['res.partner']._fields['email'].string}〕", shown, '適用模型的欄位名稱')
        self.assertIn('o_doc_tpl_token', shown)
        self.assertNotIn('{{', shown)
        self.assertIn('{{ subject }}', tpl.content_html, '範本內容本身不動')

    def test_tokens_in_tail_and_attributes(self):
        tpl = self.Template.create({
            'name': 't',
            'content_html': '<p><b>甲</b>{{ a }} 與 {{ b }}<span title="{{ c }}">乙</span></p>',
        })
        shown = str(tpl.content_preview_html)
        self.assertIn('〔a〕', shown)
        self.assertIn('〔b〕', shown)
        self.assertIn('與', shown)
        self.assertIn('title="{{ c }}"', shown, '屬性裡的不換')

    def test_preview_is_sanitized(self):
        tpl = self.Template.create({
            'name': 'xss',
            'content_html': '<p>{{ a }}</p><img src="x" onerror="alert(1)"><script>alert(2)</script>',
        })
        shown = str(tpl.content_preview_html)
        self.assertNotIn('onerror', shown)
        self.assertNotIn('<script', shown)

    def test_scope_label(self):
        shared = self.Template.create({'name': '共用', 'content_html': '<p>a</p>'})
        self.assertEqual(shared.scope_label, '全站共用')
        variant = self.Template.create({'name': '公司', 'content_html': '<p>a</p>',
                                        'company_id': self.env.company.id})
        self.assertEqual(variant.scope_label, self.env.company.name)

    # ─── 縮圖 ───

    def test_new_template_needs_thumbnail_and_cron_draws_it(self):
        tpl = self.Template.create({'name': '縮圖', 'content_html': '<p>{{ a }}</p>'})
        self.assertTrue(tpl.thumbnail_stale)
        stamp = tpl.write_date
        Tpl = type(self.Template)
        jpeg = _tiny_jpeg()
        seen = []

        def fake_run(tpl_self, html_text, width, height):
            seen.append((html_text, width, height))
            return jpeg
        with patch.object(Tpl, '_run_thumbnail_wkhtmltoimage', fake_run):
            self.Template._cron_refresh_thumbnails(batch_size=1000)
        tpl.invalidate_recordset()
        self.assertFalse(tpl.thumbnail_stale)
        self.assertTrue(tpl.thumbnail)
        self.assertEqual(tpl.write_date, stamp, '畫縮圖不算修改範本')
        html_text, width, height = next(item for item in seen if '〔a〕' in item[0])
        self.assertEqual((width, height), (794, 1123), 'A4 直式 96 dpi')

    def test_content_change_marks_stale_name_change_does_not(self):
        tpl = self.Template.create({'name': 'x', 'content_html': '<p>1</p>'})
        tpl.write({'thumbnail_stale': False})
        tpl.write({'name': '改名'})
        self.assertFalse(tpl.thumbnail_stale, '只改名字不用重畫')
        tpl.write({'content_html': '<p>2</p>'})
        self.assertTrue(tpl.thumbnail_stale)
        tpl.write({'thumbnail_stale': False})
        tpl.write({'page_format': 'A3'})
        self.assertTrue(tpl.thumbnail_stale)

    def test_failed_render_clears_and_stops_retrying(self):
        tpl = self.Template.create({'name': 'x', 'content_html': '<p>1</p>'})
        Tpl = type(self.Template)
        with patch.object(Tpl, '_run_thumbnail_wkhtmltoimage', lambda *a, **k: None):
            self.Template._cron_refresh_thumbnails(batch_size=1000)
        self.assertFalse(tpl.thumbnail)
        self.assertFalse(tpl.thumbnail_stale)

    def test_thumbnail_html_has_no_remote_sources(self):
        data_uri = 'data:image/png;base64,' + base64.b64encode(b'x').decode()
        tpl = self.Template.create({
            'name': 'remote',
            'content_html': (
                '<p style="background:url(http://169.254.169.254/x)">t</p>'
                '<img src="http://internal.example/a.png">'
                '<img src="/web/image/1">'
                f'<img src="{data_uri}">'
                '<a href="http://internal.example/b">連結</a>'
            ),
        })
        html_text = tpl._thumbnail_html()
        self.assertNotIn('169.254.169.254', html_text)
        self.assertNotIn('internal.example', html_text)
        self.assertNotIn('/web/image/1', html_text)
        self.assertIn(data_uri, html_text, 'data: 圖片要留著')

    def test_strip_remote_sources_keeps_text(self):
        self.assertIn('保留文字', _strip_remote_sources('<p>保留文字<img src="http://x/y"></p>'))

    def test_copy_for_company_gets_its_own_thumbnail_later(self):
        shared = self.Template.create({'name': '共用', 'content_html': '<p>a</p>'})
        shared.write({'thumbnail_stale': False})
        action = shared.action_copy_for_company()
        variant = self.Template.browse(action['res_id'])
        self.assertTrue(variant.thumbnail_stale)
        self.assertFalse(variant.thumbnail)

    # ─── 畫面 ───

    def test_views(self):
        kanban = self.Template.get_view(view_type='kanban')['arch']
        self.assertIn('thumbnail', kanban)
        self.assertIn('scope_label', kanban)
        lst = self.Template.get_view(view_type='list')['arch']
        self.assertIn('default_group_by="category"', lst)
        search = self.Template.get_view(view_type='search')['arch']
        self.assertIn('searchpanel', search)
        form = self.Template.get_view(view_type='form')['arch']
        for marker in ('action_copy_for_company', 'content_preview_html', 'content_html',
                       'action_auto_init_aliases', 'action_clear_aliases', 'field_aliases',
                       'selection_fields_display', 'signer_ids', 'field_ids', '語法說明'):
            self.assertIn(marker, form, f'範本設定頁少了 {marker}')
        action = self.env.ref('dobtor_doc_editor.action_doc_template_list')
        self.assertEqual(action.view_mode.split(',')[0], 'kanban', '預設是卡片牆')
        self.assertIn('list', action.view_mode)
