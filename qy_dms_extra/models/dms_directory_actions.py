# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""資料夾的補充動作：搬移、內部使用者存取、新檔自動排活動設定。

權限原則同檔案：全部用當下使用者的身分做，不用 sudo。「內部使用者存取」不改核心 dms 的存取群組與
記錄規則，只是替這個資料夾建立／移除一個「全體內部使用者」的存取群組，再掛上去或拿掉。
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..constants import (
    ACCESS_EDIT, ACCESS_LEVELS, ACCESS_NONE, ACTIVITY_DEFAULT_DAYS, ACTIVITY_MAX_DAYS,
    INTERNAL_GROUP_XMLID,
)


class DmsDirectoryActions(models.Model):
    _inherit = 'dms.directory'

    qy_internal_access = fields.Selection(
        ACCESS_LEVELS, '內部使用者', default=ACCESS_NONE, copy=False,
        help='無＝只有已在存取群組裡的人；檢視／編輯＝所有內部使用者都能檢視／編輯這個資料夾（含子資料夾）。')
    qy_internal_group_id = fields.Many2one('dms.access.group', '內部使用者存取群組', copy=False,
                                           readonly=True, ondelete='set null')
    qy_activity_type_id = fields.Many2one('mail.activity.type', '新檔自動排活動：類型', ondelete='set null')
    qy_activity_summary = fields.Char('新檔自動排活動：摘要')
    qy_activity_days = fields.Integer('新檔自動排活動：幾天後到期', default=ACTIVITY_DEFAULT_DAYS)
    qy_activity_user_id = fields.Many2one('res.users', '新檔自動排活動：負責人', ondelete='set null',
                                          help='沒填就指給上傳的人。')

    @api.constrains('qy_activity_days')
    def _check_qy_activity_days(self):
        for record in self:
            if not 0 <= record.qy_activity_days <= ACTIVITY_MAX_DAYS:
                raise ValidationError(_('到期天數要在 0 到 %s 之間。') % ACTIVITY_MAX_DAYS)

    # ------------------------------------------------------------------
    # 搬移與改名
    # ------------------------------------------------------------------
    def _qy_check_can_create_into(self):
        """要搬進來的目標資料夾：使用者必須讀得到、而且有在裡面建立的權限（核心只驗原檔的寫入權，不驗目標）。"""
        self.ensure_one()
        self.check_access('read')
        if not self.permission_create:
            raise AccessError(_('你沒有在這個資料夾裡新增項目的權限。'))

    def qy_move_to_parent(self, parent_id):
        """把資料夾搬到另一個資料夾底下（拖放用）；權限與循環檢查交給核心。"""
        parent = self.env['dms.directory'].browse(int(parent_id)).exists()
        if not parent:
            raise UserError(_('找不到目標資料夾。'))
        parent._qy_check_can_create_into()
        for record in self:
            if record.is_root_directory:
                raise UserError(_('最上層資料夾不能搬到別的資料夾底下。'))
            if record == parent or (record.parent_path and (parent.parent_path or '').startswith(record.parent_path)):
                raise UserError(_('不能把資料夾搬到它自己或它的子資料夾裡面。'))
            record.write({'parent_id': parent.id})
        return True

    def qy_rename(self, new_name):
        self.ensure_one()
        new_name = (new_name or '').strip()
        if not new_name:
            raise UserError(_('名稱不能空白。'))
        self.write({'name': new_name})
        return True

    # ------------------------------------------------------------------
    # 內部使用者存取：同步成一個存取群組
    # ------------------------------------------------------------------
    def write(self, vals):
        res = super().write(vals)
        if 'qy_internal_access' in vals:
            self._qy_sync_internal_access()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.filtered(lambda d: d.qy_internal_access != ACCESS_NONE)._qy_sync_internal_access()
        return records

    def _qy_sync_internal_access(self):
        internal = self.env.ref(INTERNAL_GROUP_XMLID)
        for record in self:
            level = record.qy_internal_access or ACCESS_NONE
            group = record.qy_internal_group_id
            if level == ACCESS_NONE:
                if group:
                    # 先從資料夾拿掉再刪群組；兩步都是使用者身分，沒有資料夾寫入權就會在這裡被擋
                    record.write({'group_ids': [(3, group.id)], 'qy_internal_group_id': False})
                    if not group.directory_ids:     # 只刪沒有掛在任何資料夾上的群組（欄位被亂指到別的群組時不誤刪）
                        group.unlink()
                continue
            vals = {
                # 文件模組規定群組名稱不能重複；資料夾會同名（每家公司都有「未分類」、丟垃圾桶後又開一個），所以帶編號
                'name': _('內部使用者（%(level)s）：%(name)s #%(id)s') % {
                    'level': dict(ACCESS_LEVELS)[level], 'name': record.name, 'id': record.id},
                'perm_create': level == ACCESS_EDIT, 'perm_write': level == ACCESS_EDIT,
                'perm_unlink': level == ACCESS_EDIT,
                'group_ids': [(6, 0, internal.ids)],
            }
            if group:
                group.write(vals)
            else:
                group = self.env['dms.access.group'].create(vals)
                record.write({'qy_internal_group_id': group.id, 'group_ids': [(4, group.id)]})

    def action_qy_open_info(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('資料夾資訊'), 'res_model': 'dms.directory',
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}
