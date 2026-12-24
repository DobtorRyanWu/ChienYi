# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
import logging
import uuid

from odoo import _, api, fields, models
from odoo.addons.dms.tools.file import unique_name
from odoo.exceptions import UserError

from ..constants import LOG_PREFIX

_logger = logging.getLogger(__name__)


class DmsDirectory(models.Model):
    _name = 'dms.directory'
    _inherit = ['dms.directory', 'qy.dms.trash.mixin']

    # 核心的資料夾沒有 active；垃圾桶靠它把資料夾從一般畫面藏起來
    active = fields.Boolean('有效', default=True)

    # ------------------------------------------------------------------
    # 權限小工具
    # ------------------------------------------------------------------
    def _qy_user_can_create_file(self, user):
        """指定使用者能不能在這個資料夾裡放檔案（沿用文件模組的存取群組規則）。

        只認「非單據附件儲存、不從單據繼承權限」的一般資料夾；其餘一律當作不行。
        """
        self.ensure_one()
        # sudo：只回答是／否；存取群組的子查詢用的是 with_user 指定的人
        env = self.with_user(user).sudo().with_context(active_test=False).env
        Directory = env['dms.directory']
        return bool(Directory.search_count([
            ('id', '=', self.id),
            ('storage_id_inherit_access_from_parent_record', '=', False),
            ('storage_id.save_type', '!=', 'attachment'),
            ('id', 'in', Directory._get_access_groups_query('create')),
        ]))

    def _qy_check_parent_active(self, parent_id):
        if not parent_id:
            return
        # sudo：只讀「有沒有在垃圾桶」這一個旗標，不回傳任何內容
        parent = self.env['dms.directory'].sudo().with_context(active_test=False).browse(parent_id)
        if parent.exists() and not parent.active:
            raise UserError(_('上層資料夾已在垃圾桶或已封存，不能在裡面新增資料夾。'))

    # ------------------------------------------------------------------
    # 覆寫：建立、修改、刪除
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        self._qy_guard_trash_vals(vals_list)
        for vals in vals_list:
            self._qy_check_parent_active(vals.get('parent_id'))
        return super().create(vals_list)

    def write(self, vals):
        self._qy_guard_trash_vals([vals])
        self._qy_guard_active_vals(vals)
        self._qy_check_parent_active(vals.get('parent_id'))
        return super().write(vals)

    def unlink(self):
        """沒有系統身分的人刪除「一般資料夾」＝丟進垃圾桶；垃圾桶裡的、封存的、單據附件資料夾照核心真的刪。"""
        to_trash = self.browse()
        if not self.env.su:
            # sudo：res_model 是資料夾自己的欄位，這裡只拿來判斷是不是單據自動建的資料夾
            to_trash = self.filtered(lambda d: d.active and not d.qy_trashed_date and not d.sudo().res_model)
        if to_trash:
            to_trash._qy_trash_trees()
        rest = self - to_trash
        if rest:
            # active_test=False：垃圾桶裡的子項目（已 inactive）要一起刪，否則會被外鍵擋住
            return super(DmsDirectory, rest.with_context(active_test=False)).unlink()
        return True

    # ------------------------------------------------------------------
    # 分享連結
    # ------------------------------------------------------------------
    def check_access_token(self, access_token=False):
        """垃圾桶裡的資料夾不再認分享連結；還原後連結照舊有效。

        現成模組的下載入口拿到連結就用 sudo 讀，不看是不是還在使用中；不擋的話，
        使用者以為刪掉了，拿過連結的人在保留期內仍然開得到。
        """
        if self.sudo().exists().filtered('qy_trashed_date'):
            return False
        return super().check_access_token(access_token)

    # ------------------------------------------------------------------
    # 垃圾桶
    # ------------------------------------------------------------------
    def _qy_tree(self, active_only=True, batch=None):
        """回傳 (資料夾們, 檔案們)：self 及底下所有層。找子樹用系統身分，之後逐筆用使用者身分驗權限。"""
        Directory = self.env['dms.directory'].sudo().with_context(active_test=active_only)
        File = self.env['dms.file'].sudo().with_context(active_test=active_only)
        domain = [('id', 'child_of', self.ids)]
        if batch:
            domain.append(('qy_trash_batch', '=', batch))
        dirs = Directory.search(domain)
        file_domain = [('directory_id', 'in', dirs.ids)]
        if batch:
            file_domain.append(('qy_trash_batch', '=', batch))
        files = File.search(file_domain)
        # 轉回使用者身分的紀錄集，後面 check_access 才是用使用者的權限
        return (self.env['dms.directory'].browse(dirs.ids).with_context(active_test=False),
                self.env['dms.file'].browse(files.ids).with_context(active_test=False))

    def _qy_check_unlink_tree(self, dirs, files):
        # 不顯示是哪一個項目：使用者可能根本看不到它
        message = _('這個資料夾或其中某個項目你沒有刪除權限，所以不能這樣處理。')
        dirs._qy_check_unlink(message)
        files._qy_check_unlink(message)

    def _qy_trash_trees(self):
        """把資料夾連同底下全部（尚在使用的）項目丟進垃圾桶；任何一個沒有刪除權限就整批不做。"""
        for directory in self:
            dirs, files = directory._qy_tree(active_only=True)
            if any(d.sudo().res_model for d in dirs):
                raise UserError(_('由單據自動產生的資料夾不能丟進垃圾桶。'))
            self._qy_check_unlink_tree(dirs, files)
            vals = self._qy_trash_vals(uuid.uuid4().hex, fields.Datetime.now())
            # sudo：權限已在上面逐筆驗過（對象就是這棵子樹）；一般使用者不能直接寫垃圾桶欄位
            dirs.sudo().write(vals)
            files.sudo().write(vals)

    def action_qy_trash(self):
        items = self.filtered(lambda d: d.active and not d.qy_trashed_date)
        items._qy_trash_trees()
        return self._qy_trash_list_action()

    def action_qy_restore(self):
        if not all(self.mapped('qy_trashed_date')):
            raise UserError(_('只能還原垃圾桶裡的資料夾。'))
        self._qy_check_unlink(_('你沒有還原這個資料夾的權限（需要有刪除權限）。'))
        for directory in self:
            # sudo：只讀上層是否還在垃圾桶與同層名稱，用來決定能不能還原與要不要改名
            sudo_dir = directory.sudo()
            parent = sudo_dir.parent_id.with_context(active_test=False)
            if parent and not parent.active:
                raise UserError(_('上層資料夾還在垃圾桶裡，請先還原上層資料夾。'))
            dirs, files = directory._qy_tree(active_only=False, batch=directory.qy_trash_batch)
            self._qy_check_unlink_tree(dirs, files)
            # 只看有效的同層資料夾；垃圾桶清單的 context 帶 active_test=False，所以要明確指定
            Directory = self.env['dms.directory'].sudo().with_context(active_test=True)
            if sudo_dir.is_root_directory:
                sibling_domain = [('storage_id', '=', sudo_dir.storage_id.id), ('is_root_directory', '=', True)]
            else:
                sibling_domain = [('parent_id', '=', parent.id)]
            siblings = Directory.search(sibling_domain + [('id', '!=', directory.id)])
            name = unique_name(sudo_dir.name, siblings.mapped('name'))
            vals = self._qy_restore_vals()
            # sudo：同上，對象是這個批次的子樹，權限已驗過
            (dirs - directory).sudo().write(vals)
            files.sudo().write(vals)
            sudo_dir.write(dict(vals, name=name) if name != sudo_dir.name else vals)
        return True

    def action_qy_purge(self):
        """永久刪除垃圾桶裡的資料夾（連同底下所有項目）。刪除權限不夠就整批不做。"""
        if not all(self.mapped('qy_trashed_date')):
            raise UserError(_('只能永久刪除垃圾桶裡的資料夾。'))
        self._qy_check_unlink(_('你沒有永久刪除這個資料夾的權限。'))
        for directory in self:
            dirs, files = directory._qy_tree(active_only=False)
            self._qy_check_unlink_tree(dirs, files)
            # 用使用者身分真的刪：先檔案、再由深到淺刪資料夾
            files.unlink()
            for item in dirs.sorted(key=lambda d: len(d.parent_path or ''), reverse=True):
                item.unlink()
        return self._qy_trash_list_action()

    # ------------------------------------------------------------------
    # 排程用
    # ------------------------------------------------------------------
    @api.model
    def _qy_purge_expired_directories(self, cutoff):
        """清掉確實在垃圾桶裡、而且超過期限的資料夾；底下還有東西沒清的先留著。"""
        # sudo：排程沒有使用者；對象只限「inactive 且有丟垃圾桶時間且過期」的資料夾
        Directory = self.sudo().with_context(active_test=False)
        dirs = Directory.search([
            ('active', '=', False), ('qy_trashed_date', '!=', False), ('qy_trashed_date', '<', cutoff)])
        purged = 0
        for item in dirs.sorted(key=lambda d: len(d.parent_path or ''), reverse=True):
            has_child = Directory.search_count([('parent_id', '=', item.id)])
            has_file = self.env['dms.file'].sudo().with_context(active_test=False).search_count(
                [('directory_id', '=', item.id)])
            if has_child or has_file:
                continue
            try:
                with self.env.cr.savepoint():
                    item.unlink()
                purged += 1
            except Exception:  # noqa: BLE001 - 單一資料夾失敗不能擋住其他項目
                _logger.exception('%s: 清除垃圾桶資料夾 %s 失敗', LOG_PREFIX, item.id)
        return purged
