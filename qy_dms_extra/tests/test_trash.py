# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.addons.base.models.ir_binary import IrBinary as BaseIrBinary
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged

from ..constants import PARAM_TRASH_DAYS, TRASH_DEFAULT_DAYS, TRASH_FIELDS
from .common import MARK, QyDmsCommon

EXPIRED_DAYS = TRASH_DEFAULT_DAYS + 1
FRESH_DAYS = 1
CUSTOM_DAYS = 5
STREAM_SENTINEL = 'QYDMSX-stream'       # 代替核心真正送出的內容（核心那段要有 HTTP 請求才能跑）
HTTP_OK = 200
HTTP_NOT_FOUND = 404
PLAIN_CONTENT = 'QYDMSX 測試內容'.encode()   # common.CONTENT 解碼後的原文


@tagged('post_install', '-at_install')
class TestTrash(QyDmsCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dms()
        cls.env['ir.config_parameter'].sudo().set_param(PARAM_TRASH_DAYS, str(TRASH_DEFAULT_DAYS))

    # ---------------- 分享連結 ----------------
    def test_share_token_dead_while_in_trash(self):
        """丟進垃圾桶後分享連結失效（現成的下載入口拿到連結就用 sudo 讀、不看 active）；還原後照舊有效"""
        f = self._file(self.d1)
        f.access_token = MARK + 'filetoken'
        self.d1.access_token = MARK + 'dirtoken'
        self.assertTrue(f.sudo().check_access_token(MARK + 'filetoken'))
        self.assertTrue(f.sudo().check_access_token(MARK + 'dirtoken'), '所在資料夾的連結本來也開得了這個檔')
        f.with_user(self.alice).unlink()
        self.assertTrue(f.qy_trashed_date)
        self.assertFalse(f.sudo().check_access_token(MARK + 'filetoken'))
        self.assertFalse(f.sudo().check_access_token(MARK + 'dirtoken'))
        f.with_user(self.alice).action_qy_restore()
        self.assertTrue(f.sudo().check_access_token(MARK + 'filetoken'))
        self.assertTrue(f.sudo().check_access_token(MARK + 'dirtoken'))

    def test_share_token_dead_for_trashed_subdirectory(self):
        """上層資料夾的連結本來開得了子資料夾；子資料夾進垃圾桶後就不行"""
        sub = self._directory(MARK + ' 子資料夾', self.g_full, parent=self.d1)
        self.d1.access_token = MARK + 'dirtoken2'
        self.assertTrue(sub.sudo().check_access_token(MARK + 'dirtoken2'))
        sub.with_user(self.alice).action_qy_trash()
        self.assertTrue(sub.qy_trashed_date)
        self.assertFalse(sub.sudo().check_access_token(MARK + 'dirtoken2'))
        sub.with_user(self.alice).action_qy_restore()
        self.assertTrue(sub.sudo().check_access_token(MARK + 'dirtoken2'))

    def test_share_token_dead_at_content_stream(self):
        """送出內容的那一關：垃圾桶裡的檔案就算是憑連結拿到的（系統身分），訪客也拿不到。

        比對分享連結的地方不只 check_access_token 一處（「編輯器插入文件」那個模組自己比對），
        所以送出內容前還要再擋一次；本來就讀得到的人不受影響，還原後照舊。
        """
        f = self._file(self.d1)
        as_public = self.env['ir.binary'].with_user(self.env.ref('base.public_user'))
        as_alice = self.env['ir.binary'].with_user(self.alice)
        with patch.object(BaseIrBinary, '_record_to_stream', autospec=True,
                          return_value=STREAM_SENTINEL) as core_stream:
            self.assertEqual(as_public._record_to_stream(f.sudo(), 'content'), STREAM_SENTINEL)
            f.with_user(self.alice).unlink()
            self.assertTrue(f.qy_trashed_date)
            core_stream.reset_mock()
            with self.assertRaises(AccessError):
                as_public._record_to_stream(f.sudo(), 'content')
            core_stream.assert_not_called()
            self.assertEqual(as_alice._record_to_stream(f.sudo(), 'content'), STREAM_SENTINEL,
                             '本來就讀得到垃圾桶裡這個檔的人不受影響')
            f.with_user(self.alice).action_qy_restore()
            self.assertEqual(as_public._record_to_stream(f.sudo(), 'content'), STREAM_SENTINEL)

    # ---------------- 檔案：進垃圾桶 ----------------
    def test_delete_goes_to_trash(self):
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        self.assertTrue(f.exists(), '一般刪除只是進垃圾桶，紀錄還在')
        self.assertFalse(f.active)
        self.assertTrue(f.qy_trashed_date)
        self.assertEqual(f.qy_trashed_by_id, self.alice)
        self.assertEqual(f.qy_purge_date, f.qy_trashed_date + timedelta(days=TRASH_DEFAULT_DAYS))
        self.assertNotIn(f, self.env['dms.file'].with_user(self.alice).search([('name', '=', f.name)]))
        self.assertIn(f, self._trash_search(self.alice))

    def test_trash_button_equals_delete(self):
        f = self._file(self.d1)
        f.with_user(self.dave).action_qy_trash()      # 別人建的檔案，同存取群組有刪除權限就可以
        self.assertTrue(f.qy_trashed_date)
        self.assertEqual(f.qy_trashed_by_id, self.dave)

    def test_readonly_member_cannot_trash(self):
        f = self._file(self.d1)
        with self.assertRaises(AccessError):
            f.with_user(self.carol).unlink()
        with self.assertRaises(AccessError):
            f.with_user(self.carol).action_qy_trash()
        self.assertTrue(f.active)
        self.assertFalse(f.qy_trashed_date)

    def test_other_group_cannot_trash(self):
        f = self._file(self.d1)
        with self.assertRaises(AccessError):
            f.with_user(self.bob).unlink()
        self.assertTrue(f.active)

    def test_locked_by_other_cannot_trash(self):
        f = self._file(self.d1)
        f.with_user(self.alice).lock()
        with self.assertRaises(AccessError):
            f.with_user(self.dave).unlink()
        self.assertTrue(f.active)
        f.with_user(self.alice).unlink()              # 鎖的人自己可以
        self.assertTrue(f.qy_trashed_date)

    def test_trash_not_visible_to_outsiders(self):
        """原本看不到這個檔案的人，不會因為垃圾桶選單而看到。"""
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        self.assertIn(f, self._trash_search(self.carol), '同資料夾的唯讀成員本來就看得到')
        self.assertNotIn(f, self._trash_search(self.bob))
        self.assertFalse(self._trash_search(self.bob).filtered(lambda r: r.name.startswith(MARK)))
        with self.assertRaises(AccessError):
            f.with_user(self.bob).read(['name'])

    def test_restore_purge_need_unlink_permission(self):
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        for user in (self.carol, self.bob):
            with self.assertRaises(AccessError):
                f.with_user(user).action_qy_restore()
            with self.assertRaises(AccessError):
                f.with_user(user).action_qy_purge()
            with self.assertRaises(AccessError):
                f.with_user(user).unlink()
        self.assertTrue(f.exists())
        self.assertTrue(f.qy_trashed_date)

    def test_restore_by_other_member(self):
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        f.with_user(self.dave).action_qy_restore()    # 有刪除權限的人都可以還原，不限丟進來的人
        self.assertTrue(f.active)
        for name in ('qy_trashed_date', 'qy_trashed_by_id', 'qy_trash_batch'):
            self.assertFalse(f[name])

    def test_restore_renames_on_conflict(self):
        f = self._file(self.d1, name=MARK + ' 同名.txt')
        f.with_user(self.alice).unlink()
        same = self._file(self.d1, name=MARK + ' 同名.txt')
        f.with_user(self.alice).action_qy_restore()
        self.assertTrue(f.active)
        self.assertNotEqual(f.name, same.name)

    def test_trash_views_never_become_the_default_views(self):
        """垃圾桶的清單與搜尋只給垃圾桶動作用：變成模型預設的話，「檔案」「資料夾」的清單會整個換成唯讀的垃圾桶清單"""
        View = self.env['ir.ui.view']
        for model, prefix in (('dms.file', 'qy_dms_file_trash_'), ('dms.directory', 'qy_dms_directory_trash_')):
            for view_type in ('list', 'search'):
                ours = self.env.ref('qy_dms_extra.%s%s' % (prefix, view_type))
                self.assertNotEqual(View.default_view(model, view_type), ours.id, '%s 的預設 %s 被垃圾桶檢視搶走' % (model, view_type))
        # 垃圾桶動作自己還是用垃圾桶那兩張
        action = self.env['dms.file']._qy_trash_list_action()
        self.assertEqual(action['search_view_id'][0], self.env.ref('qy_dms_extra.qy_dms_file_trash_search').id)
        self.assertIn(self.env.ref('qy_dms_extra.qy_dms_file_trash_list').id, [view[0] for view in action['views']])

    def test_trash_and_purge_land_on_trash_list(self):
        """丟垃圾桶、永久刪除之後要回垃圾桶清單：留在原表單會去讀已停用的紀錄，使用者會看到存取錯誤。"""
        f = self._file(self.d1)
        for step in ('action_qy_trash', 'action_qy_purge'):
            action = getattr(f.with_user(self.alice), step)()
            self.assertEqual(action['res_model'], 'dms.file', step)
            self.assertEqual(action['target'], 'main', step)
            self.assertIn('active_test', str(action['context']), step)
        top, _sub, _fa, _fb = self._tree()
        for step in ('action_qy_trash', 'action_qy_purge'):
            action = getattr(top.with_user(self.alice), step)()
            self.assertEqual(action['res_model'], 'dms.directory', step)
            self.assertEqual(action['target'], 'main', step)

    def test_restore_from_trash_list_keeps_name(self):
        """從垃圾桶清單還原（清單的 context 帶 active_test=False）：沒有同名項目就不該被改名。"""
        f = self._file(self.d1, name=MARK + ' 不改名.txt')
        other = self._file(self.d1, name=MARK + ' 也在垃圾桶.txt')
        f.with_user(self.alice).unlink()
        other.with_user(self.alice).unlink()
        f.with_user(self.alice).with_context(active_test=False).action_qy_restore()
        self.assertTrue(f.active)
        self.assertEqual(f.name, MARK + ' 不改名.txt')
        top, _sub, _fa, _fb = self._tree()
        top_name = top.name
        top.with_user(self.alice).unlink()
        top.with_user(self.alice).with_context(active_test=False).action_qy_restore()
        self.assertTrue(top.active)
        self.assertEqual(top.name, top_name)

    def test_purge_deletes_for_real(self):
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        f.with_user(self.alice).action_qy_purge()
        self.assertFalse(f.exists())

    def test_unlink_on_trashed_file_deletes_for_real(self):
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        f.with_user(self.alice).unlink()
        self.assertFalse(f.exists())

    def test_cannot_purge_or_restore_untrashed(self):
        f = self._file(self.d1)
        with self.assertRaises(UserError):
            f.with_user(self.alice).action_qy_purge()
        with self.assertRaises(UserError):
            f.with_user(self.alice).action_qy_restore()
        self.assertTrue(f.exists())

    # ---------------- 流程欄位擋 RPC ----------------
    def test_trash_fields_not_writable_by_rpc(self):
        f = self._file(self.d1)
        for field in TRASH_FIELDS:
            value = fields.Datetime.now() if field == 'qy_trashed_date' else (
                self.alice.id if field == 'qy_trashed_by_id' else 'x')
            with self.assertRaises(AccessError, msg=field):
                f.with_user(self.alice).write({field: value})
            with self.assertRaises(AccessError, msg=field):
                self.env['dms.file'].with_user(self.alice).create({
                    'name': MARK + ' rpc', 'directory_id': self.d1.id, 'content': f.content, field: value})

    def test_cannot_unarchive_trashed_by_write(self):
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        with self.assertRaises(AccessError):
            f.with_user(self.alice).write({'active': True})
        self.assertFalse(f.active)
        self.assertTrue(f.qy_trashed_date)

    def test_plain_archive_still_works_and_is_not_trash(self):
        f = self._file(self.d1)
        f.with_user(self.alice).write({'active': False})
        self.assertFalse(f.qy_trashed_date)
        self.assertNotIn(f, self._trash_search(self.alice))

    # ---------------- 資料夾 ----------------
    def _tree(self):
        top = self._directory(MARK + ' 上層', self.g_full + self.g_ro, parent=self.d1)
        sub = self._directory(MARK + ' 子層', self.g_full, parent=top)
        return top, sub, self._file(top, MARK + ' a.txt'), self._file(sub, MARK + ' b.txt')

    def test_directory_trash_and_restore_tree(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        for rec in (top, sub, fa, fb):
            self.assertFalse(rec.active)
            self.assertTrue(rec.qy_trashed_date)
        self.assertEqual({top.qy_trash_batch, sub.qy_trash_batch, fa.qy_trash_batch, fb.qy_trash_batch},
                         {top.qy_trash_batch})
        self.assertNotIn(top, self.env['dms.directory'].with_user(self.alice).search([]))
        top.with_user(self.alice).action_qy_restore()
        for rec in (top, sub, fa, fb):
            self.assertTrue(rec.active, rec.display_name)
            self.assertFalse(rec.qy_trashed_date)

    def test_directory_restore_only_same_batch(self):
        top, sub, fa, fb = self._tree()
        fa.with_user(self.alice).unlink()                 # 先單獨丟一個檔案
        top.with_user(self.alice).unlink()
        top.with_user(self.alice).action_qy_restore()
        self.assertTrue(top.active)
        self.assertTrue(fb.active)
        self.assertFalse(fa.active, '更早單獨丟進垃圾桶的檔案不跟著還原')
        self.assertTrue(fa.qy_trashed_date)

    def test_restore_file_needs_directory_restored_first(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        with self.assertRaises(UserError):
            fa.with_user(self.alice).action_qy_restore()
        with self.assertRaises(UserError):
            sub.with_user(self.alice).action_qy_restore()
        self.assertFalse(fa.active)

    def test_directory_trash_all_or_nothing_on_inner_permission(self):
        """子資料夾的存取群組不讓 alice 刪除 → 整棵都不能丟，而且錯誤訊息不透露內部項目。"""
        top = self._directory(MARK + ' 上層', self.g_full, parent=self.d1)
        secret = self._directory(MARK + ' 機密子層', self.g_other, parent=top, inherit_group_ids=False)
        secret_file = self._file(secret, MARK + ' 機密.txt')
        top_file = self._file(top, MARK + ' 公開.txt')
        with self.assertRaises(AccessError) as ctx:
            top.with_user(self.alice).unlink()
        self.assertNotIn('機密', str(ctx.exception))
        for rec in (top, secret, secret_file, top_file):
            self.assertTrue(rec.active)
            self.assertFalse(rec.qy_trashed_date)

    def test_readonly_member_cannot_trash_directory(self):
        top, sub, fa, fb = self._tree()
        with self.assertRaises(AccessError):
            top.with_user(self.carol).unlink()
        with self.assertRaises(AccessError):
            top.with_user(self.bob).action_qy_trash()
        self.assertTrue(top.active)

    def test_directory_trash_not_visible_to_outsiders(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        self.assertIn(top, self._trash_search(self.alice, 'dms.directory'))
        self.assertNotIn(top, self._trash_search(self.bob, 'dms.directory'))
        self.assertNotIn(fa, self._trash_search(self.bob))
        with self.assertRaises(AccessError):
            top.with_user(self.bob).action_qy_restore()
        with self.assertRaises(AccessError):
            top.with_user(self.bob).action_qy_purge()

    def test_directory_purge_removes_everything(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        top.with_user(self.alice).action_qy_purge()
        for rec in (top, sub, fa, fb):
            self.assertFalse(rec.exists())

    def test_directory_purge_denied_for_readonly(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        with self.assertRaises(AccessError):
            top.with_user(self.carol).action_qy_purge()
        self.assertTrue(top.exists() and fa.exists())

    def test_directory_restore_renames_on_conflict(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        self._directory(top.name, self.g_full, parent=self.d1)
        top.with_user(self.alice).action_qy_restore()
        self.assertTrue(top.active)
        self.assertNotEqual(top.name, MARK + ' 上層')

    def test_cannot_put_things_in_trashed_directory(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        with self.assertRaises(UserError):
            self._file(top, MARK + ' 新檔.txt')
        with self.assertRaises(UserError):
            self._directory(MARK + ' 新資料夾', self.g_full, parent=top)

    def test_directory_trash_fields_not_writable(self):
        with self.assertRaises(AccessError):
            self.d1.with_user(self.alice).write({'qy_trashed_date': fields.Datetime.now()})

    # ---------------- 多公司 ----------------
    def test_other_company_not_reachable(self):
        f = self._file(self.d_c2, MARK + ' 二號公司.txt')
        self.assertTrue(f.company_id == self.company2)
        with self.assertRaises(AccessError):
            f.with_user(self.alice).unlink()
        self.assertTrue(f.active)
        f.sudo().write({'active': False, 'qy_trashed_date': fields.Datetime.now()})
        self.assertNotIn(f, self._trash_search(self.alice))
        with self.assertRaises(AccessError):
            f.with_user(self.alice).action_qy_restore()
        with self.assertRaises(AccessError):
            f.with_user(self.alice).action_qy_purge()

    # ---------------- 排程 ----------------
    def _expire(self, records, days):
        records.sudo().write({'qy_trashed_date': fields.Datetime.now() - timedelta(days=days)})

    def test_cron_purges_only_expired_trash(self):
        old = self._file(self.d1, MARK + ' 過期.txt')
        fresh = self._file(self.d1, MARK + ' 新丟.txt')
        archived = self._file(self.d1, MARK + ' 封存.txt')
        active_with_date = self._file(self.d1, MARK + ' 在用.txt')
        for f in (old, fresh):
            f.with_user(self.alice).unlink()
        self._expire(old, EXPIRED_DAYS)
        self._expire(fresh, FRESH_DAYS)
        archived.write({'active': False})                # 只是封存，不是垃圾桶
        # 防禦：即使有「在用」的檔案被誤填垃圾桶時間，也不能被清掉
        active_with_date.sudo().write({'qy_trashed_date': fields.Datetime.now() - timedelta(days=EXPIRED_DAYS)})
        self.env['dms.file']._qy_cron_purge_trash()
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(archived.exists())
        self.assertTrue(active_with_date.exists())

    def test_cron_purges_directory_with_contents(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        for rec in (top, sub, fa, fb):
            self._expire(rec, EXPIRED_DAYS)
        self.env['dms.file']._qy_cron_purge_trash()
        for rec in (top, sub, fa, fb):
            self.assertFalse(rec.exists())

    def test_cron_keeps_directory_with_unexpired_content(self):
        top, sub, fa, fb = self._tree()
        top.with_user(self.alice).unlink()
        for rec in (top, sub, fa):
            self._expire(rec, EXPIRED_DAYS)        # fb 還沒過期
        self.env['dms.file']._qy_cron_purge_trash()
        self.assertFalse(fa.exists())
        self.assertTrue(fb.exists())
        self.assertTrue(sub.exists() and top.exists(), '底下還有沒過期的東西，資料夾要留著')

    def test_retention_days_setting(self):
        param = self.env['ir.config_parameter'].sudo()
        f = self._file(self.d1)
        f.with_user(self.alice).unlink()
        self._expire(f, CUSTOM_DAYS + 1)
        param.set_param(PARAM_TRASH_DAYS, str(CUSTOM_DAYS))
        self.assertEqual(self.env['dms.file']._qy_get_trash_days(), CUSTOM_DAYS)
        self.env['dms.file']._qy_cron_purge_trash()
        self.assertFalse(f.exists())

    def test_retention_days_invalid_falls_back(self):
        param = self.env['ir.config_parameter'].sudo()
        for bad in ('', 'abc', '0', '-3', '999999'):
            param.set_param(PARAM_TRASH_DAYS, bad)
            self.assertEqual(self.env['dms.file']._qy_get_trash_days(), TRASH_DEFAULT_DAYS, bad)

    def test_settings_reject_bad_days(self):
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'qy_dms_trash_days': 0})
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'qy_dms_trash_days': -5})

    def test_cron_is_registered_and_noupdate(self):
        cron = self.env.ref('qy_dms_extra.qy_dms_cron_purge_trash')
        self.assertEqual(cron.model_id.model, 'dms.file')
        data = self.env['ir.model.data'].search(
            [('module', '=', 'qy_dms_extra'), ('name', '=', 'qy_dms_cron_purge_trash')])
        self.assertTrue(data.noupdate)

    def test_cron_method_not_callable_by_users(self):
        """底線開頭的方法不能被 RPC 呼叫；這裡確認一般使用者沒有公開的清除入口。"""
        public = [n for n in dir(self.env['dms.file']) if 'purge' in n and n.startswith('action')]
        self.assertEqual(public, ['action_qy_purge'])
        trashed = self._file(self.d1)
        trashed.with_user(self.alice).unlink()
        with self.assertRaises(AccessError):                # 而且它自己有權限檢查
            trashed.with_user(self.bob).action_qy_purge()


@tagged('post_install', '-at_install')
class TestTrashShareLinkHttp(QyDmsCommon, HttpCase):
    """不登入、拿著分享連結真的去下載（使用者看得到的結果）"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dms()

    def test_trashed_file_link_not_downloadable(self):
        """沒丟之前下載得到；丟進垃圾桶後拿不到內容；還原後照舊"""
        f = self._file(self.d1)
        token = MARK + 'httptoken'
        f.access_token = token
        url = '/web/content/dms.file/%d/content?access_token=%s' % (f.id, token)
        response = self.url_open(url)
        self.assertEqual(response.status_code, HTTP_OK)
        self.assertEqual(response.content, PLAIN_CONTENT)
        f.with_user(self.alice).unlink()
        self.assertTrue(f.qy_trashed_date)
        response = self.url_open(url)
        self.assertEqual(response.status_code, HTTP_NOT_FOUND)
        self.assertNotIn(PLAIN_CONTENT, response.content)
        f.with_user(self.alice).action_qy_restore()
        response = self.url_open(url)
        self.assertEqual(response.status_code, HTTP_OK)
        self.assertEqual(response.content, PLAIN_CONTENT)
