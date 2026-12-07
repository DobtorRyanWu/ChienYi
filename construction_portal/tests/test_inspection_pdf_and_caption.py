# -*- coding: utf-8 -*-
"""自主檢查：手機「列印（PDF）」與逐張改照片說明（淞源 1126，2026-11-30）。

改說明是一條新的 sudo 寫入路由，守衛照「刪照片」那一套，這裡逐格驗：
  上傳者本人、同公司主管、監造方主管 → 改得到；
  同公司別的現場人員（不是上傳者）、閱覽角色 → 被拒（AccessError）；
  別家營造廠、不是工程成員 → 導回 /my（連有沒有這張照片都不透露）；
  不是自主檢查的照片（日誌）→ 導回 /my。
每一格都同時看「資料有沒有被改」，不只看回應。

PDF 路由與 Word 匯出共用同一段，這裡驗：看得到的人拿到 application/pdf（inline）、
看不到的人被導走且沒有去套印、轉檔失敗帶訊息轉回詳情頁；真的轉檔在 construction_template 的 test_docx_pdf。
"""
import re
from types import SimpleNamespace
from unittest.mock import patch

from odoo import fields
from odoo.addons.website.tools import MockRequest
from odoo.exceptions import AccessError, UserError
from odoo.http import Response
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.controllers.portal_photo import PHOTO_CAPTION_MAX_LENGTH
from odoo.addons.construction_portal.tests.dash_fixtures import (
    SUPERVISION_USER_VALS, contractor_project_vals, contractor_user_vals, make_contractor)

LEADER = 'construction_supervision_base.group_portal_leader'
FIELD = 'construction_supervision_base.group_portal_user'
VIEWER = 'construction_supervision_base.group_portal_viewer'
PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
OLD_CAPTION = '上傳時整批共用的說明'
NEW_CAPTION = '基礎開挖完成面'
SAVED = 'message=photo_caption_saved'
DESCRIBE_FORM = '/construction/photo/%d/describe'
PHOTO_FILENAME = 'IMG_0001.png'
HTTP_OK = 200
# 共用照片區塊縮圖下面那一行（顯示說明或檔名的地方）
THUMB_LABEL_RE = re.compile(r'class="cy-photo-card-name"[^>]*>\s*([^<]*?)\s*<')
OVER_LENGTH = PHOTO_CAPTION_MAX_LENGTH + 100


@tagged('post_install', '-at_install', 'construction_portal')
class TestInspectionPdfAndCaption(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.ctrl = ConstructionPortal()
        cls.co_a = make_contractor(env, 'PDF 營造 A')
        cls.co_b = make_contractor(env, 'PDF 營造 B')
        both = cls.co_a | cls.co_b
        cls.p = cls._project('PDF-P', 'general', both)
        cls.r = cls._project('PDF-R', 'reservation', both)

        cls.field_a = cls._user('pdf_field_a', FIELD, contractor_user_vals(cls.co_a))
        cls.field_a2 = cls._user('pdf_field_a2', FIELD, contractor_user_vals(cls.co_a))
        cls.leader_a = cls._user('pdf_leader_a', LEADER, contractor_user_vals(cls.co_a))
        cls.observer_a = cls._user('pdf_observer_a', VIEWER, contractor_user_vals(cls.co_a))
        cls.field_b = cls._user('pdf_field_b', FIELD, contractor_user_vals(cls.co_b))
        cls.sup_leader = cls._user('pdf_sup_leader', LEADER, SUPERVISION_USER_VALS)
        cls.outsider = cls._user('pdf_outsider', FIELD, contractor_user_vals(cls.co_a))
        members = (cls.field_a, cls.field_a2, cls.leader_a, cls.observer_a, cls.field_b, cls.sup_leader)
        for user in members:
            for project in cls.p | cls.r:
                env['supervision.project.member'].create({'project_id': project.id, 'user_id': user.id})

        cls.itype = env['self.inspection.type'].create({'name': 'PDF 檢查類型'})
        cls.today = fields.Date.today()
        # 一般式：A 的檢查＋A 現場人員上傳的照片
        cls.insp_a = env['general.self.inspection'].create({
            'project_id': cls.p.id, 'name': 'PDF-INSP', 'inspection_type_id': cls.itype.id,
            'sub_project_name': 'PDF', 'inspection_date': cls.today, 'inspection_location': 'L1',
            'contractor_company_id': cls.co_a.id})
        env['general.self.inspection.item'].create({'inspection_id': cls.insp_a.id, 'check_item': 'PDF 項目'})
        cls.photo = cls._photo(cls.p, general_inspection_id=cls.insp_a.id)
        # 預約式：A 的檢查＋照片
        slip = env['reservation.notification.slip'].create({
            'project_id': cls.r.id, 'location': 'PDF 地點', 'slip_no': 1})
        task = env['project.task'].create({'name': 'PDF 契約工項', 'project_id': cls.r.id})
        env['reservation.notification.slip.line'].create({
            'slip_id': slip.id, 'task_id': task.id, 'item_no': '1', 'unit': '式'})
        slip.sudo().write({'state': 'in_progress'})
        cls.res_insp_a = env['reservation.self.inspection'].create({
            'slip_id': slip.id, 'inspection_type_id': cls.itype.id, 'sub_project_name': 'PDF',
            'inspection_date': cls.today, 'contractor_company_id': cls.co_a.id})
        cls.res_photo = cls._photo(cls.r, reservation_inspection_id=cls.res_insp_a.id)
        # 對照：不是自主檢查的照片（只掛在工程上）
        cls.loose_photo = cls._photo(cls.p)

    # ── 資料工廠 ────────────────────────────────────────────────────────
    @classmethod
    def _project(cls, code, ptype, contractors):
        project = cls.env['project.project'].create({
            'name': f'{code} 列印與照片說明測試工程', 'code': code, 'project_type': ptype,
            'state': 'construction', 'company_id': cls.env.company.id,
            **contractor_project_vals(contractors)})
        cls.env['progress.schedule'].create({
            'project_id': project.id, 'change_date': fields.Date.today()}).write({'state': 'active'})
        return project

    @classmethod
    def _user(cls, login, group, side_vals):
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login,
            'groups_id': [(6, 0, [cls.env.ref(group).id])], **side_vals})

    @classmethod
    def _photo(cls, project, uploader=None, company=None, **source):
        """預設是 A 的現場人員上傳、歸 A 的照片。前台上傳是 sudo 建的，sudo 不改 uid，所以上傳者＝create_uid。"""
        uploader = uploader or cls.field_a
        env = cls.env(user=uploader)
        att = env['ir.attachment'].sudo().create({
            'name': PHOTO_FILENAME, 'datas': PNG_B64, 'mimetype': 'image/png', 'public': False,
            'res_model': 'supervision.photo'})
        photo = env['supervision.photo'].sudo().create({
            'project_id': project.id, 'attachment_id': att.id,
            'contractor_company_id': (company or cls.co_a).id,
            'description': OLD_CAPTION, **source})
        assert photo.create_uid == uploader, '夾具前提：照片的上傳者是指定的帳號'
        return photo

    # ── 驅動真實路由 ────────────────────────────────────────────────────
    def _call(self, user, method, *args, render=False, **kw):
        """以 user 身分跑真實路由，回傳 SimpleNamespace(location, vals, html, response)。"""
        self.env.flush_all()
        self.env.invalidate_all()
        seen = {}
        env = self.env(user=user)
        with MockRequest(env) as req:
            req.render = lambda tpl, vals=None, **k: seen.update(tpl=tpl, vals=vals) or '<render>'
            # 路由包裝會檢查回傳型別，所以給真的 Response（MockRequest 的 make_response 只是個 Mock）
            req.make_response = lambda data, headers=None, **k: Response(data, headers=headers)
            res = method(*args, **kw)
            html = None
            if render and 'tpl' in seen:
                out = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
                html = out.decode() if isinstance(out, bytes) else str(out)
        if 'tpl' in seen:
            return SimpleNamespace(location='', vals=seen['vals'], html=html, response=None)
        location = res.headers.get('Location', '')
        # 有 Location＝被導走；沒有而且是 200＝路由自己回的內容（PDF）
        made = res if not location and res.status_code == HTTP_OK else None
        return SimpleNamespace(location=location, vals=None, html=None, response=made)

    def _describe(self, user, photo, text=NEW_CAPTION):
        return self._call(user, self.ctrl.portal_construction_photo_describe, photo.id,
                          description=text).location

    def _caption(self, photo):
        self.env.invalidate_all()
        return photo.description

    # ═══ 改說明：誰改得到 ═══════════════════════════════════════════════
    def test_uploader_edits_own_photo_and_form_prints_it(self):
        location = self._describe(self.field_a, self.photo)
        self.assertEqual(location, '/construction/inspection/%d?%s' % (self.insp_a.id, SAVED))
        self.assertEqual(self._caption(self.photo), NEW_CAPTION)
        # 印出來的檢查表照片頁用的就是這個說明
        self.assertTrue(hasattr(self.insp_a, 'render_inspection_form'),
                        'construction_template 沒裝：驗不到印出來的內容（不是通過）')
        from odoo.addons.construction_template.mappings import self_inspection_form
        pages = self_inspection_form.build_context(self.insp_a)['inspection'].imagePages
        self.assertEqual([page.first.description for page in pages], [NEW_CAPTION])

    def test_leader_and_supervision_can_edit_others_photo(self):
        self.assertIn(SAVED, self._describe(self.leader_a, self.photo, '主管改的'))
        self.assertEqual(self._caption(self.photo), '主管改的')
        self.assertIn(SAVED, self._describe(self.sup_leader, self.photo, '監造改的'))
        self.assertEqual(self._caption(self.photo), '監造改的')

    def test_reservation_inspection_photo(self):
        location = self._describe(self.field_a, self.res_photo)
        self.assertEqual(location, '/construction/reservation-inspection/%d?%s' % (self.res_insp_a.id, SAVED))
        self.assertEqual(self._caption(self.res_photo), NEW_CAPTION)
        self.assertEqual(self._describe(self.field_b, self.res_photo, '別家改的'), '/my')
        self.assertEqual(self._caption(self.res_photo), NEW_CAPTION, '別家營造廠不可改 A 的預約式檢查照片')

    # ═══ 改說明：誰被擋，而且資料沒被動 ═════════════════════════════════
    def test_same_company_field_staff_not_uploader_denied(self):
        with self.assertRaises(AccessError, msg='不是上傳者的現場人員應被拒'):
            self._describe(self.field_a2, self.photo)
        self.assertEqual(self._caption(self.photo), OLD_CAPTION)

    def test_viewer_denied(self):
        with self.assertRaises(AccessError, msg='閱覽角色應被拒'):
            self._describe(self.observer_a, self.photo)
        self.assertEqual(self._caption(self.photo), OLD_CAPTION)

    def test_viewer_denied_even_on_own_upload(self):
        """帳號被降成閱覽角色之後，自己以前上傳的照片也不能改（「上傳者本人」那一道會放行，要靠閱覽不可寫擋）。"""
        own = self._photo(self.p, uploader=self.observer_a, general_inspection_id=self.insp_a.id)
        with self.assertRaises(AccessError):
            self._describe(self.observer_a, own)
        self.assertEqual(self._caption(own), OLD_CAPTION)

    def test_photo_readable_but_inspection_not_visible(self):
        """照片本身歸 B、B 讀得到，但掛在 A 的檢查上：看不到那張檢查就不能改（守衛看的是檢查，不只看照片）。"""
        general = self._photo(self.p, uploader=self.field_b, company=self.co_b,
                              general_inspection_id=self.insp_a.id)
        reservation = self._photo(self.r, uploader=self.field_b, company=self.co_b,
                                  reservation_inspection_id=self.res_insp_a.id)
        for photo in (general, reservation):
            self.assertTrue(photo.with_user(self.field_b)._filtered_access('read'),
                            '夾具前提：B 讀得到這張照片本身')
            self.assertEqual(self._describe(self.field_b, photo), '/my')
            self.assertEqual(self._caption(photo), OLD_CAPTION)

    def test_other_contractor_and_non_member_redirected(self):
        for user in (self.field_b, self.outsider):
            self.assertEqual(self._describe(user, self.photo), '/my', user.login)
            self.assertEqual(self._caption(self.photo), OLD_CAPTION, '%s 不可改到 A 的照片' % user.login)

    def test_non_inspection_photo_not_editable_here(self):
        """只開自主檢查的照片；其他來源（這裡是只掛在工程上的照片）連上傳者本人也不能在這條路由改。"""
        self.assertEqual(self._describe(self.field_a, self.loose_photo), '/my')
        self.assertEqual(self._caption(self.loose_photo), OLD_CAPTION)

    def test_caption_trimmed_and_capped(self):
        self._describe(self.field_a, self.photo, '  ' + '字' * OVER_LENGTH + '  ')
        self.assertEqual(self._caption(self.photo), '字' * PHOTO_CAPTION_MAX_LENGTH)
        self._describe(self.field_a, self.photo, '   ')
        self.assertFalse(self._caption(self.photo), '清空說明要存得進去')

    # ═══ 畫面：誰看得到輸入欄、縮圖下面顯示說明 ═════════════════════════
    def test_photo_detail_shows_form_only_to_editors(self):
        form = DESCRIBE_FORM % self.photo.id
        page = self._call(self.field_a, self.ctrl.portal_construction_photo_detail, self.photo.id, render=True)
        self.assertTrue(page.vals['caption_editable'])
        self.assertIn(form, page.html)
        self.assertIn('maxlength="%d"' % PHOTO_CAPTION_MAX_LENGTH, page.html)
        for user in (self.field_a2, self.observer_a):
            page = self._call(user, self.ctrl.portal_construction_photo_detail, self.photo.id, render=True)
            self.assertFalse(page.vals['caption_editable'], user.login)
            self.assertNotIn(form, page.html, '%s 不該看到改說明的表單' % user.login)
            self.assertIn(OLD_CAPTION, page.html, '改不了的人照舊看得到說明')
        loose = self._call(self.field_a, self.ctrl.portal_construction_photo_detail, self.loose_photo.id,
                           render=True)
        self.assertNotIn(DESCRIBE_FORM % self.loose_photo.id, loose.html)

    def test_inspection_detail_shows_caption_under_thumbnail(self):
        page = self._call(self.field_a, self.ctrl.portal_construction_inspection_detail, self.insp_a.id,
                          render=True)
        self.assertEqual(page.vals['photo_captions'], {self.photo.attachment_id.id: OLD_CAPTION})
        self.assertEqual(THUMB_LABEL_RE.findall(page.html), [OLD_CAPTION], '縮圖下面要顯示說明，不是檔名')
        # 沒有說明的照片照舊顯示檔名
        self.photo.sudo().description = False
        page = self._call(self.field_a, self.ctrl.portal_construction_inspection_detail, self.insp_a.id,
                          render=True)
        self.assertEqual(THUMB_LABEL_RE.findall(page.html), [PHOTO_FILENAME])

    # ═══ 列印（PDF）═════════════════════════════════════════════════════
    def test_pdf_button_follows_availability(self):
        general = '/construction/inspection/%d/export/pdf' % self.insp_a.id
        reservation = '/construction/reservation-inspection/%d/export/pdf' % self.res_insp_a.id
        for available in (True, False):
            with patch.object(ConstructionPortal, '_inspection_pdf_available', return_value=available):
                html = self._call(self.field_a, self.ctrl.portal_construction_inspection_detail,
                                  self.insp_a.id, render=True).html
                res_html = self._call(self.field_a, self.ctrl.portal_construction_reservation_inspection_detail,
                                      self.res_insp_a.id, render=True).html
            self.assertEqual(general in html, available, '一般式：按鈕要跟著「這個站能不能轉」')
            self.assertEqual(reservation in res_html, available, '預約式：按鈕要跟著「這個站能不能轉」')
            # Word 那顆不受影響
            self.assertIn('/construction/inspection/%d/export"' % self.insp_a.id, html)

    def test_pdf_route_returns_inline_pdf(self):
        model = type(self.env['general.self.inspection'])
        with patch.object(model, '_render_inspection_form_pdf', create=True,
                          return_value=(b'%PDF-1.7 fake', '土方_GSI-1.pdf')) as render:
            for user in (self.field_a, self.observer_a, self.sup_leader):
                res = self._call(user, self.ctrl.portal_construction_inspection_export_pdf,
                                 self.insp_a.id).response
                self.assertIsNotNone(res, '%s 看得到這張檢查，應拿到 PDF' % user.login)
                self.assertEqual(res.get_data(), b'%PDF-1.7 fake')
                self.assertEqual(res.headers['Content-Type'], 'application/pdf')
                self.assertTrue(res.headers['Content-Disposition'].startswith('inline;'),
                                '要 inline：手機瀏覽器直接打開才能送印')
                self.assertIn('.pdf', res.headers['Content-Disposition'])
            self.assertEqual(render.call_count, 3)
            render.reset_mock()
            for user in (self.field_b, self.outsider):
                out = self._call(user, self.ctrl.portal_construction_inspection_export_pdf, self.insp_a.id)
                self.assertEqual((out.location, out.response), ('/my', None), user.login)
            render.assert_not_called()

    def test_pdf_failure_goes_back_to_detail_with_message(self):
        model = type(self.env['general.self.inspection'])
        with patch.object(model, '_render_inspection_form_pdf', create=True,
                          side_effect=UserError('無法產生 PDF：這個站沒有安裝 LibreOffice')):
            out = self._call(self.field_a, self.ctrl.portal_construction_inspection_export_pdf, self.insp_a.id)
        self.assertIsNone(out.response)
        self.assertTrue(out.location.startswith('/construction/inspection/%d?error=' % self.insp_a.id),
                        out.location)
