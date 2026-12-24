# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
import logging
import uuid
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.addons.dms.tools.file import unique_name
from odoo.exceptions import UserError

from ..constants import LOG_PREFIX, PARAM_TRASH_AUTO_PURGE_OFF

_logger = logging.getLogger(__name__)


class DmsFile(models.Model):
    _name = 'dms.file'
    _inherit = ['dms.file', 'qy.dms.trash.mixin']

    # 由「附件自動歸檔」複製出來的檔案記下來源附件，避免同一個附件重複歸檔
    qy_source_attachment_id = fields.Many2one(
        'ir.attachment', '來源附件', readonly=True, copy=False, index=True, ondelete='set null')

    # ------------------------------------------------------------------
    # 左邊的資料夾
    # ------------------------------------------------------------------
    @api.model
    def search_panel_select_range(self, field_name, **kwargs):
        """跟著某一筆資料自動開的資料夾（每個聯絡人一個），裡面沒有檔案就不列出來；那筆資料的「文件」分頁照樣看得到。"""
        result = super().search_panel_select_range(field_name, **kwargs)
        values = result.get('values')
        if field_name != 'directory_id' or not values:
            return result
        parent_of = {value['id']: value['parent_id'] for value in values}
        own = self.env['dms.directory'].search([('id', 'in', list(parent_of)), ('res_id', '>', 0)])
        used = {directory.id for directory, in self.env['dms.file']._read_group([('directory_id', 'in', own.ids)], ['directory_id'])}
        shown = set()
        for directory_id in set(parent_of) - set(own.ids) | used:
            while directory_id and directory_id not in shown:       # 連同上面每一層
                shown.add(directory_id)
                directory_id = parent_of.get(directory_id)
        result['values'] = [value for value in values if value['id'] in shown]
        return result

    # ------------------------------------------------------------------
    # 覆寫：建立、修改、刪除
    # ------------------------------------------------------------------
    @api.model
    def _qy_check_directories_active(self, directory_ids):
        directory_ids = [d for d in directory_ids if d]
        if not directory_ids:
            return
        # sudo：只讀「資料夾有沒有在垃圾桶／封存」這個旗標
        directories = self.env['dms.directory'].sudo().with_context(active_test=False).browse(directory_ids)
        if any(not d.active for d in directories.exists()):
            raise UserError(_('資料夾已在垃圾桶或已封存，不能把檔案放進去。'))

    @api.model_create_multi
    def create(self, vals_list):
        self._qy_guard_trash_vals(vals_list)
        self._qy_check_directories_active([vals.get('directory_id') for vals in vals_list])
        return super().create(vals_list)

    def write(self, vals):
        self._qy_guard_trash_vals([vals])
        self._qy_guard_active_vals(vals)
        self._qy_check_directories_active([vals.get('directory_id')])
        return super().write(vals)

    def unlink(self):
        """沒有系統身分的人刪除「一般檔案」＝丟進垃圾桶；垃圾桶裡的、封存的、單據附件檔照核心真的刪。"""
        to_trash = self.browse()
        if not self.env.su:
            # sudo：res_model 來自所在資料夾，只拿來判斷是不是單據附件自動建的檔案
            to_trash = self.filtered(lambda f: f.active and not f.qy_trashed_date and not f.sudo().res_model)
        if to_trash:
            to_trash._qy_trash_files()
        rest = self - to_trash
        if rest:
            # active_test=False：垃圾桶裡（inactive）的檔案核心驗刪除權限時才找得到它們
            return super(DmsFile, rest.with_context(active_test=False)).unlink()
        return True

    # ------------------------------------------------------------------
    # 分享連結
    # ------------------------------------------------------------------
    def check_access_token(self, access_token=False):
        """垃圾桶裡的檔案不再認分享連結；還原後連結照舊有效。

        現成模組的下載入口拿到連結就用 sudo 讀，不看是不是還在使用中；不擋的話，
        使用者以為刪掉了，拿過連結的人在保留期內仍然開得到。
        """
        if self.sudo().exists().filtered('qy_trashed_date'):
            return False
        return super().check_access_token(access_token)

    # ------------------------------------------------------------------
    # 垃圾桶
    # ------------------------------------------------------------------
    def _qy_trash_files(self):
        self._qy_check_unlink(_('你沒有刪除這些檔案的權限。'))
        # sudo：刪除權限剛驗過（對象就是 self）；一般使用者不能直接寫垃圾桶欄位
        self.sudo().write(self._qy_trash_vals(uuid.uuid4().hex, fields.Datetime.now()))

    def action_qy_trash(self):
        items = self.filtered(lambda f: f.active and not f.qy_trashed_date)
        if any(f.sudo().res_model for f in items):
            raise UserError(_('由單據附件自動產生的檔案不能丟進垃圾桶。'))
        items._qy_trash_files()
        return self._qy_trash_list_action()

    def action_qy_restore(self):
        if not all(self.mapped('qy_trashed_date')):
            raise UserError(_('只能還原垃圾桶裡的檔案。'))
        self._qy_check_unlink(_('你沒有還原這些檔案的權限（需要有刪除權限）。'))
        for item in self:
            # sudo：只讀所在資料夾是否還在垃圾桶與同層檔名，用來決定能不能還原與要不要改名
            sudo_file = item.sudo()
            directory = sudo_file.directory_id.with_context(active_test=False)
            if not directory.active:
                raise UserError(_('原本的資料夾還在垃圾桶裡，請先還原資料夾。'))
            # 垃圾桶清單的 context 帶 active_test=False，會傳到這裡：要明確只看有效的檔案並排除自己，
            # 否則會把垃圾桶裡的自己也算成同名檔，每次還原都被改名加 (1)
            names = self.env['dms.file'].sudo().with_context(active_test=True).search(
                [('directory_id', '=', directory.id), ('id', '!=', item.id)]).mapped('name')
            name = unique_name(sudo_file.name, names, escape_suffix=True)
            vals = self._qy_restore_vals()
            if name != sudo_file.name:
                vals['name'] = name
            sudo_file.write(vals)
        return True

    def action_qy_purge(self):
        """永久刪除垃圾桶裡的檔案；沒有刪除權限就丟錯，一筆都不刪。"""
        if not all(self.mapped('qy_trashed_date')):
            raise UserError(_('只能永久刪除垃圾桶裡的檔案。'))
        self.unlink()
        return self._qy_trash_list_action()

    # ------------------------------------------------------------------
    # 排程：清除過期的垃圾桶項目
    # ------------------------------------------------------------------
    @api.model
    def _qy_cron_purge_trash(self):
        """只清「確實在垃圾桶裡（inactive 而且有丟垃圾桶時間）而且過期」的檔案與資料夾。"""
        # sudo：系統參數一般使用者讀不到，這裡只看「是否暫停」
        if self.env['ir.config_parameter'].sudo().get_param(PARAM_TRASH_AUTO_PURGE_OFF):
            _logger.info('%s: 垃圾桶自動清除已暫停，這次不刪任何東西', LOG_PREFIX)
            return 0, 0
        days = self._qy_get_trash_days()
        cutoff = fields.Datetime.now() - timedelta(days=days)
        # sudo：排程沒有使用者身分；對象限定在下面這個「確實過期的垃圾桶項目」條件內
        files = self.sudo().with_context(active_test=False).search([
            ('active', '=', False), ('qy_trashed_date', '!=', False), ('qy_trashed_date', '<', cutoff)])
        purged_files = 0
        for item in files:
            try:
                with self.env.cr.savepoint():
                    item.unlink()
                purged_files += 1
            except Exception:  # noqa: BLE001 - 單一檔案失敗不能擋住其他項目
                _logger.exception('%s: 清除垃圾桶檔案 %s 失敗', LOG_PREFIX, item.id)
        purged_dirs = self.env['dms.directory']._qy_purge_expired_directories(cutoff)
        _logger.info('%s: 垃圾桶清除 %s 個檔案、%s 個資料夾（超過 %s 天）', LOG_PREFIX, purged_files, purged_dirs, days)
        return purged_files, purged_dirs
