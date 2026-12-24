# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""檔案與資料夾動作：星號、改名、搬移、複製、捷徑、網址、版本、拆 PDF、內部存取、活動、資訊面板、動作選單。

每一類動作至少一支「對那個資料夾沒有寫入權限的人去做要被擋」的測試。
"""
import base64
import io
from datetime import timedelta

from odoo import fields
from odoo.addons.web.controllers.utils import clean_action
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools.pdf import PdfWriter

from ..constants import PARAM_TRASH_AUTO_PURGE_OFF, PARAM_TRASH_DAYS, PDF_MAX_PAGES, TRASH_DEFAULT_DAYS
from .common import MARK, QyDmsCommon

PAGE_SIZE = 72
PDF_PAGES = 3
EXPIRED_DAYS = TRASH_DEFAULT_DAYS + 1


def make_pdf(pages=PDF_PAGES, password=None):
    writer = PdfWriter()
    for _n in range(pages):
        writer.add_blank_page(width=PAGE_SIZE, height=PAGE_SIZE)
    if password:
        writer.encrypt(password)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@tagged('post_install', '-at_install')
class TestDmsActions(QyDmsCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dms()
        cls.d1b = cls._directory(MARK + ' D1b', cls.g_full)          # alice 有完整權限的另一個資料夾
        cls.d1_ro = cls._directory(MARK + ' D1ro', cls.g_ro)         # alice 看不到、carol 只能讀
        cls.g_alice_ro = cls.env['dms.access.group'].create({
            'name': MARK + ' alice 只讀', 'explicit_user_ids': [(6, 0, cls.alice.ids)]})
        cls.d_alice_ro = cls._directory(MARK + ' D 唯讀給 alice', cls.g_alice_ro)
        cls.f = cls._file(cls.d1, MARK + ' 檔案甲.txt')

    def _pdf_file(self, directory=None, pages=PDF_PAGES, name=None):
        return self._file(directory or self.d1, name or MARK + ' 文件.pdf', content=base64.b64encode(make_pdf(pages)))

    def _run_server_action(self, xmlid, user, records):
        """照網頁的路徑跑動作選單的伺服器動作（見 FIX 第三批第 1 點）。"""
        action = self.env.ref(xmlid).with_user(user).with_context(
            active_model=records._name, active_ids=records.ids, active_id=records[:1].id)
        result = action.run()
        return clean_action(result, env=action.env) if result else False

    # ---------------- 星號 ----------------
    def test_star_is_per_user_and_needs_only_read(self):
        self.assertFalse(self.f.with_user(self.alice).qy_starred)
        self.f.with_user(self.carol).action_qy_toggle_star()        # carol 只能讀，也能加自己的星號
        self.assertTrue(self.f.with_user(self.carol).qy_starred)
        self.assertFalse(self.f.with_user(self.alice).qy_starred, '別人的星號不能影響我')
        found = self.env['dms.file'].with_user(self.carol).search([('qy_starred', '=', True), ('id', '=', self.f.id)])
        self.assertEqual(found, self.f)
        self.f.with_user(self.carol).action_qy_toggle_star()
        self.assertFalse(self.f.with_user(self.carol).qy_starred)

    def test_star_blocked_when_cannot_read(self):
        with self.assertRaises(AccessError):
            self.f.with_user(self.bob).action_qy_toggle_star()

    # ---------------- 改名 ----------------
    def test_rename_ok_and_blocked(self):
        self.f.with_user(self.alice).qy_rename(MARK + ' 新名字.txt')
        self.assertEqual(self.f.name, MARK + ' 新名字.txt')
        with self.assertRaises(AccessError):
            self.f.with_user(self.carol).qy_rename(MARK + ' 偷改.txt')
        with self.assertRaises(UserError):
            self.f.with_user(self.alice).qy_rename('   ')

    def test_rename_blocked_when_locked_by_other(self):
        self.f.with_user(self.dave).lock()
        with self.assertRaisesRegex(UserError, '鎖定'):
            self.f.with_user(self.alice).qy_rename(MARK + ' 鎖住還改.txt')

    # ---------------- 搬移 ----------------
    def test_move_file_and_directory(self):
        self.f.with_user(self.alice).qy_move_to_directory(self.d1b.id)
        self.assertEqual(self.f.directory_id, self.d1b)
        sub = self._directory(MARK + ' 子', self.g_full, parent=self.d1)
        sub.with_user(self.alice).qy_move_to_parent(self.d1b.id)
        self.assertEqual(sub.parent_id, self.d1b)

    def test_move_blocked_without_write(self):
        with self.assertRaises(AccessError):
            self.f.with_user(self.carol).qy_move_to_directory(self.d1_ro.id)   # carol 只能讀原檔所在資料夾
        with self.assertRaises(AccessError):
            self.f.with_user(self.alice).qy_move_to_directory(self.d1_ro.id)   # alice 對目標沒有任何權限
        self.env.flush_all()
        with self.assertRaisesRegex(AccessError, '新增項目'):                      # alice 讀得到目標、但在裡面不能新增
            self.f.with_user(self.alice).qy_move_to_directory(self.d_alice_ro.id)
        self.assertEqual(self.f.directory_id, self.d1)
        sub = self._directory(MARK + ' 子二', self.g_full, parent=self.d1)
        with self.assertRaises(AccessError):
            sub.with_user(self.carol).qy_move_to_parent(self.d1b.id)

    def test_move_directory_into_itself_or_root(self):
        with self.assertRaises(UserError):
            self.d1.with_user(self.alice).qy_move_to_parent(self.d1.id)
        sub = self._directory(MARK + ' 子三', self.g_full, parent=self.d1)
        with self.assertRaises(UserError):
            self.d1.with_user(self.alice).qy_move_to_parent(self.d1b.id)    # 最上層資料夾不能搬
        sub2 = self._directory(MARK + ' 孫', self.g_full, parent=sub)
        with self.assertRaises(UserError):
            sub.with_user(self.alice).qy_move_to_parent(sub2.id)            # 搬到自己的子孫底下（循環）

    # ---------------- 複製、捷徑 ----------------
    def test_duplicate_ok_and_blocked(self):
        before = self.env['dms.file'].search_count([('directory_id', '=', self.d1.id)])
        self.f.with_user(self.alice).action_qy_duplicate()
        self.assertEqual(self.env['dms.file'].search_count([('directory_id', '=', self.d1.id)]), before + 1)
        with self.assertRaises(AccessError):
            self.f.with_user(self.carol).action_qy_duplicate()

    def test_shortcut_ok_and_blocked(self):
        self.f.with_user(self.alice).action_qy_create_shortcut()
        shortcut = self.env['dms.file'].search([('qy_shortcut_id', '=', self.f.id)])
        self.assertEqual(len(shortcut), 1)
        self.assertEqual(shortcut.directory_id, self.d1)
        target = shortcut.with_user(self.alice).action_qy_open_target()
        self.assertEqual(target['res_id'], self.f.id)
        with self.assertRaises(UserError):
            self.f.with_user(self.alice).action_qy_open_target()            # 不是捷徑
        with self.assertRaises(AccessError):
            self.f.with_user(self.carol).action_qy_create_shortcut()

    def test_copy_link_is_internal_login_link(self):
        notice = self.f.with_user(self.alice).action_qy_copy_link()
        self.assertIn('/odoo/dms.file/%s' % self.f.id, notice['params']['message'])
        self.assertNotIn('access_token', notice['params']['message'], '不能帶公開權杖')

    # ---------------- 網址 ----------------
    def _add_url(self, user, url, directory=None, name='QYDMSX 連結'):
        wizard = self.env['qy.dms.url.add'].with_user(user).create({
            'url': url, 'name': name, 'directory_id': (directory or self.d1).id})
        return wizard.action_confirm()

    def test_url_document_created(self):
        result = self._add_url(self.alice, ' https://example.com/a?b=1 ')
        doc = self.env['dms.file'].browse(result['res_id'])
        self.assertEqual(doc.qy_url, 'https://example.com/a?b=1')
        self.assertTrue(doc.qy_is_url)
        act = doc.with_user(self.alice).action_qy_open_url()
        self.assertEqual((act['type'], act['target']), ('ir.actions.act_url', 'new'))

    def test_url_rejects_other_schemes(self):
        for bad in ('javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,x', 'ftp://example.com',
                    'file:///etc/passwd', '//example.com', 'https://exa mple.com', ''):
            with self.assertRaises(ValidationError, msg=bad):
                self._add_url(self.alice, bad)
        doc = self.env['dms.file'].browse(self._add_url(self.alice, 'http://example.com')['res_id'])
        with self.assertRaises(ValidationError):
            doc.with_user(self.alice).write({'qy_url': 'javascript:alert(1)'})   # 改成危險網址也要擋

    def test_url_blocked_without_create_permission(self):
        with self.assertRaises(AccessError):
            self._add_url(self.carol, 'https://example.com')

    # ---------------- 版本 ----------------
    def test_upload_version_keeps_old_content(self):
        new = base64.b64encode(b'QYDMSX new content')
        self.f.with_user(self.alice).qy_upload_version(self.f.name, new)
        self.assertEqual(self.f.qy_version_count, 1)
        version = self.f.qy_version_ids
        self.assertEqual(base64.b64decode(version.content), 'QYDMSX 測試內容'.encode())
        self.assertEqual(base64.b64decode(self.f.content), b'QYDMSX new content')
        listing = self.f.with_user(self.alice).action_qy_open_versions()
        self.assertEqual(listing['domain'], [('file_id', '=', self.f.id)])

    def test_upload_version_blocked(self):
        new = base64.b64encode(b'x')
        with self.assertRaises(AccessError):
            self.f.with_user(self.carol).qy_upload_version(self.f.name, new)
        self.f.with_user(self.dave).lock()
        with self.assertRaisesRegex(UserError, '鎖定'):
            self.f.with_user(self.alice).qy_upload_version(self.f.name, new)
        with self.assertRaises(UserError):
            self.f.with_user(self.dave).qy_upload_version(self.f.name, False)
        self.assertEqual(self.f.qy_version_count, 0)

    def test_versions_visible_only_with_file_access(self):
        self.f.with_user(self.alice).qy_upload_version(self.f.name, base64.b64encode(b'v2'))
        Version = self.env['qy.dms.file.version']
        self.assertEqual(len(Version.with_user(self.carol).search([('file_id', '=', self.f.id)])), 1)
        self.assertFalse(Version.with_user(self.bob).search([('file_id', '=', self.f.id)]), 'bob 看不到這個檔案')
        with self.assertRaises(AccessError):
            Version.with_user(self.carol).create({'file_id': self.f.id, 'name': 'x', 'content': base64.b64encode(b'x')})

    # ---------------- 拆 PDF ----------------
    def test_split_pdf_creates_files_and_archives_original(self):
        pdf = self._pdf_file()
        created = pdf.with_user(self.alice).qy_split_pdf([[1], [3]])
        self.assertEqual(len(created), 2)
        self.assertTrue(all(c.directory_id == self.d1 for c in created))
        self.assertFalse(pdf.active)
        self.assertTrue(pdf.qy_trashed_date, '原檔進垃圾桶（可還原），不是刪除')
        self.assertTrue(pdf.exists())

    def test_split_pdf_wizard_groups(self):
        pdf = self._pdf_file(pages=4)
        wizard_action = pdf.with_user(self.alice).action_qy_open_split_pdf()
        wizard = self.env['qy.dms.pdf.split'].with_user(self.alice).browse(wizard_action['res_id'])
        self.assertEqual(wizard.qy_groups(), [[1], [2], [3], [4]])
        wizard.line_ids.filtered(lambda line: line.page_no == 1).cut_after = False       # 1、2 同一份
        wizard.line_ids.filtered(lambda line: line.page_no == 3).selected = False        # 第 3 頁不輸出
        self.assertEqual(wizard.qy_groups(), [[1, 2], [4]])
        wizard.action_confirm()
        self.assertEqual(self.env['dms.file'].search_count([('name', 'like', pdf.name[:-4] + '-p%')]), 2)

    def test_split_pdf_blocked_without_write(self):
        pdf = self._pdf_file()
        with self.assertRaises(AccessError):
            pdf.with_user(self.carol).qy_split_pdf([[1]])
        self.assertTrue(pdf.active)

    def test_split_pdf_bad_inputs(self):
        pdf = self._pdf_file()
        with self.assertRaises(UserError):
            pdf.with_user(self.alice).qy_split_pdf([[PDF_PAGES + 1]])          # 頁碼超出範圍
        with self.assertRaises(UserError):
            pdf.with_user(self.alice).qy_split_pdf([[0]])
        with self.assertRaises(UserError):
            pdf.with_user(self.alice).qy_split_pdf([])                          # 一頁都沒選
        broken = self._file(self.d1, MARK + ' 壞.pdf', content=base64.b64encode(b'%PDF-1.4 not really'))
        with self.assertRaises(UserError):
            broken.with_user(self.alice).qy_split_pdf([[1]])
        encrypted = self._file(self.d1, MARK + ' 加密.pdf', content=base64.b64encode(make_pdf(password='pw')))
        with self.assertRaisesRegex(UserError, '加密'):
            encrypted.with_user(self.alice).qy_split_pdf([[1]])
        empty = self._file(self.d1, MARK + ' 零頁.pdf', content=base64.b64encode(make_pdf(pages=0)))
        with self.assertRaises(UserError):
            empty.with_user(self.alice).qy_split_pdf([[1]])
        not_pdf = self._file(self.d1, MARK + ' 純文字.txt')
        with self.assertRaises(UserError):
            not_pdf.with_user(self.alice).qy_split_pdf([[1]])
        for item in (pdf, broken, encrypted, empty, not_pdf):
            self.assertTrue(item.active, '失敗時原檔不能被動到')

    def test_split_pdf_too_many_pages(self):
        big = self._pdf_file(pages=PDF_MAX_PAGES + 1, name=MARK + ' 很多頁.pdf')
        with self.assertRaises(UserError):
            big.with_user(self.alice).qy_split_pdf([[1]])

    # ---------------- 內部使用者存取 ----------------
    def test_internal_access_levels(self):
        Dir = self.env['dms.directory']
        self.assertFalse(Dir.with_user(self.bob).search([('id', '=', self.d1.id)]), '一開始 bob 看不到 D1')
        self.d1.with_user(self.alice).write({'qy_internal_access': 'view'})
        self.env.flush_all()          # 存取判斷用 SQL 直接查關聯表，要先把待寫入的資料寫進資料庫（正式環境每次呼叫結束都會寫）
        self.assertTrue(self.d1.qy_internal_group_id)
        self.assertTrue(Dir.with_user(self.bob).search([('id', '=', self.d1.id)]))
        self.assertFalse(self.d1.with_user(self.bob).permission_write)
        with self.assertRaises(AccessError):
            self._file(self.d1, MARK + ' bob 偷放.txt').with_user(self.bob).write({'name': MARK + ' bob 偷改.txt'})
        self.d1.with_user(self.alice).write({'qy_internal_access': 'edit'})
        self.env.flush_all()
        self.assertTrue(self.d1.with_user(self.bob).permission_write)
        group = self.d1.qy_internal_group_id
        self.d1.with_user(self.alice).write({'qy_internal_access': 'none'})
        self.env.flush_all()
        self.assertFalse(self.d1.qy_internal_group_id)
        self.assertFalse(group.exists())
        self.assertFalse(Dir.with_user(self.bob).search([('id', '=', self.d1.id)]), '關掉後 bob 又看不到')
        self.assertIn(self.g_full, self.d1.group_ids, '原本的存取群組不能被動到')

    def test_internal_access_blocked_without_write(self):
        with self.assertRaises(AccessError):
            self.d1.with_user(self.carol).write({'qy_internal_access': 'edit'})
        self.assertEqual(self.d1.qy_internal_access, 'none')

    # ---------------- 新檔自動排活動 ----------------
    def test_directory_auto_activity(self):
        todo = self.env.ref('mail.mail_activity_data_todo')
        self.d1.with_user(self.alice).write({
            'qy_activity_type_id': todo.id, 'qy_activity_summary': MARK + ' 請審閱', 'qy_activity_days': 3})
        new = self._file(self.d1, MARK + ' 新檔活動.txt')
        activity = new.activity_ids
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.summary, MARK + ' 請審閱')
        self.assertEqual(activity.date_deadline, fields.Date.context_today(new) + timedelta(days=3))
        plain = self._file(self.d1b, MARK + ' 沒設定.txt')
        self.assertFalse(plain.activity_ids)
        with self.assertRaises(ValidationError):
            self.d1.with_user(self.alice).write({'qy_activity_days': -1})

    # ---------------- 資訊面板 ----------------
    def test_panel_data_and_owner_partner(self):
        partner = self.env['res.partner'].create({'name': MARK + ' 聯絡人'})
        self.f.with_user(self.alice).write({'qy_partner_id': partner.id})
        self.assertEqual(self.f.qy_owner_id, self.env.user, '擁有人預設是建立的人')
        data = self.f.with_user(self.carol).qy_get_panel_data()
        self.assertEqual(data['qy_partner_id'][0], partner.id)
        self.assertEqual(data['directory_id'][0], self.d1.id)
        with self.assertRaises(AccessError):
            self.f.with_user(self.bob).qy_get_panel_data()
        with self.assertRaises(AccessError):
            self.f.with_user(self.carol).write({'qy_partner_id': False})

    def test_info_form_loads(self):
        arch = self.env['dms.file'].with_user(self.alice).get_view(
            self.env.ref('qy_dms_extra.qy_dms_file_info_form').id, 'form')['arch']
        self.assertIn('qy_partner_id', arch)
        self.assertIn('chatter', arch)

    # ---------------- 垃圾桶自動清除暫停 ----------------
    def test_trash_auto_purge_pause(self):
        param = self.env['ir.config_parameter'].sudo()
        param.set_param(PARAM_TRASH_DAYS, str(TRASH_DEFAULT_DAYS))
        old = self._file(self.d1, MARK + ' 過期.txt')
        old.with_user(self.alice).unlink()
        old.sudo().write({'qy_trashed_date': fields.Datetime.now() - timedelta(days=EXPIRED_DAYS)})
        param.set_param(PARAM_TRASH_AUTO_PURGE_OFF, 'True')
        self.assertEqual(self.env['dms.file']._qy_cron_purge_trash(), (0, 0))
        self.assertTrue(old.exists(), '暫停時不會刪任何東西')
        param.set_param(PARAM_TRASH_AUTO_PURGE_OFF, False)
        self.env['dms.file']._qy_cron_purge_trash()
        self.assertFalse(old.exists(), '恢復後照舊清除過期項目')

    # ---------------- 檢視、選單、動作選單 ----------------
    def test_views_and_menus_load(self):
        File = self.env['dms.file'].with_user(self.alice)
        kanban = File.get_view(self.env.ref('dms.view_dms_file_kanban').id, 'kanban')['arch']
        for name in ('action_qy_toggle_star', 'action_qy_open_rename', 'action_qy_open_info',
                     'action_qy_open_split_pdf'):
            self.assertIn(name, kanban)
        self.assertIn('kanban_activity', kanban)
        form = File.get_view(self.env.ref('dms.view_dms_file_form').id, 'form')['arch']
        self.assertIn('action_qy_open_upload_version', form)
        self.assertIn('qy_version_count', form)
        self.assertIn('activity', self.env.ref('dms.action_dms_file').view_mode)
        File.get_view(self.env.ref('qy_dms_extra.qy_dms_file_activity').id, 'activity')
        # 「新增」下拉會用到的動作
        for xmlid in ('qy_dms_extra.qy_dms_url_add_action', 'qy_dms_extra.qy_dms_folder_quick_action',
                      'qy_dms_extra.qy_dms_file_request_action', 'qy_dms_extra.qy_dms_menu_activity_type', 'qy_dms_extra.qy_dms_menu_activity_plan'):
            self.assertTrue(self.env.ref(xmlid).exists(), xmlid)
        directory_form = self.env['dms.directory'].with_user(self.alice).get_view(
            self.env.ref('dms.view_dms_directory_form').id, 'form')['arch']
        self.assertIn('qy_internal_access', directory_form)

    def test_server_actions_via_web_path(self):
        """動作選單的每一個伺服器動作，照網頁的路徑跑（clean_action）要通過。"""
        for xmlid in ('qy_dms_srv_star', 'qy_dms_srv_duplicate', 'qy_dms_srv_shortcut', 'qy_dms_srv_copy_link',
                      'qy_dms_srv_lock', 'qy_dms_srv_unlock'):
            self._run_server_action('qy_dms_extra.' + xmlid, self.alice, self.f)
        for xmlid in ('qy_dms_srv_rename', 'qy_dms_srv_versions'):
            result = self._run_server_action('qy_dms_extra.' + xmlid, self.alice, self.f)
            self.assertEqual(result['type'], 'ir.actions.act_window')
        pdf = self._pdf_file()
        result = self._run_server_action('qy_dms_extra.qy_dms_srv_split_pdf', self.alice, pdf)
        self.assertEqual(result['res_model'], 'qy.dms.pdf.split')
        trashed = self._file(self.d1, MARK + ' 要丟的.txt')
        result = self._run_server_action('qy_dms_extra.qy_dms_srv_trash', self.alice, trashed)
        self.assertEqual(result['type'], 'ir.actions.act_window')
        self.assertTrue(trashed.qy_trashed_date)

    def test_server_action_blocked_for_read_only_user(self):
        victim = self._file(self.d1, MARK + ' 唯讀.txt')
        with self.assertRaises(AccessError):
            self._run_server_action('qy_dms_extra.qy_dms_srv_trash', self.carol, victim)
        with self.assertRaises(AccessError):
            self._run_server_action('qy_dms_extra.qy_dms_srv_lock', self.carol, victim)
        self.assertTrue(victim.active)
        self.assertFalse(victim.locked_by)

    def test_quick_folder_wizard(self):
        wizard = self.env['qy.dms.folder.quick'].with_user(self.alice).create({
            'name': MARK + ' 快速資料夾', 'parent_id': self.d1.id})
        result = wizard.action_confirm()
        self.assertEqual(self.env['dms.directory'].browse(result['res_id']).parent_id, self.d1)
        blocked = self.env['qy.dms.folder.quick'].with_user(self.carol).create({
            'name': MARK + ' 唯讀想建', 'parent_id': self.d1.id})
        with self.assertRaises(AccessError):
            blocked.action_confirm()
