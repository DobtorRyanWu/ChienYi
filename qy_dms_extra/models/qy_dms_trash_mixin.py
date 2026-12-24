# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from ..constants import (
    PARAM_TRASH_DAYS, TRASH_DEFAULT_DAYS, TRASH_FIELDS, TRASH_LIST_ACTIONS, TRASH_MAX_DAYS, TRASH_MIN_DAYS,
)


class QyDmsTrashMixin(models.AbstractModel):
    """檔案與資料夾共用的垃圾桶欄位與守衛。"""
    _name = 'qy.dms.trash.mixin'
    _description = '文件垃圾桶共用欄位'

    qy_trashed_date = fields.Datetime('丟進垃圾桶的時間', readonly=True, copy=False, index=True)
    qy_trashed_by_id = fields.Many2one('res.users', '丟進垃圾桶的人', readonly=True, copy=False, ondelete='set null')
    qy_trash_batch = fields.Char('垃圾桶批次', readonly=True, copy=False, index=True,
                                 help='同一次丟進垃圾桶的資料夾與其中的項目共用同一個批次代號，還原資料夾時一起還原。')
    qy_purge_date = fields.Datetime('預定清除時間', compute='_compute_qy_purge_date')

    @api.model
    def _qy_get_trash_days(self):
        """垃圾桶保留天數；參數缺漏、不是整數或超出範圍都退回預設值。"""
        # sudo：系統參數一般使用者讀不到，這裡只取天數這一個數字
        raw = self.env['ir.config_parameter'].sudo().get_param(PARAM_TRASH_DAYS)
        try:
            days = int(raw)
        except (TypeError, ValueError):
            return TRASH_DEFAULT_DAYS
        if TRASH_MIN_DAYS <= days <= TRASH_MAX_DAYS:
            return days
        return TRASH_DEFAULT_DAYS

    @api.depends('qy_trashed_date')
    def _compute_qy_purge_date(self):
        days = self._qy_get_trash_days()
        for record in self:
            record.qy_purge_date = (
                record.qy_trashed_date + timedelta(days=days) if record.qy_trashed_date else False)

    def _qy_guard_trash_vals(self, vals_list):
        """垃圾桶欄位只有流程（系統身分）可以寫；前端或 RPC 直接寫一律擋。"""
        if self.env.su:
            return
        for vals in vals_list:
            if any(key in vals for key in TRASH_FIELDS):
                raise AccessError(_('垃圾桶欄位只能由「移到垃圾桶」「還原」等按鈕寫入。'))

    def _qy_guard_active_vals(self, vals):
        """垃圾桶裡的項目不能靠改「已封存」跳過還原流程。"""
        if self.env.su or 'active' not in vals:
            return
        if any(self.mapped('qy_trashed_date')):
            raise AccessError(_('垃圾桶裡的項目請用「還原」，不能直接改封存狀態。'))

    def _qy_trash_list_action(self):
        """丟進垃圾桶或永久刪除之後回到垃圾桶清單。

        不能留在原本的表單：那一筆已經停用（或已刪除），畫面重新讀它會被存取規則擋下，使用者會看到「存取錯誤」。
        target=main 把導覽列清掉，免得按上一頁又回到那張讀不到的表單。
        """
        action = self.env['ir.actions.act_window']._for_xml_id(TRASH_LIST_ACTIONS[self._name])
        action['target'] = 'main'
        return action

    def _qy_trash_vals(self, batch, now):
        return {
            'active': False,
            'qy_trashed_date': now,
            'qy_trashed_by_id': self.env.uid,
            'qy_trash_batch': batch,
        }

    @api.model
    def _qy_restore_vals(self):
        return {'active': True, 'qy_trashed_date': False, 'qy_trashed_by_id': False, 'qy_trash_batch': False}

    def _qy_check_unlink(self, message):
        """確認目前使用者對 self 有刪除權限；垃圾桶裡的紀錄是 inactive，要 active_test=False 才驗得到。

        錯誤訊息一律用傳進來的固定文字，不帶出核心訊息（裡面可能有使用者看不到的紀錄資訊）。
        """
        try:
            self.with_context(active_test=False).check_access('unlink')
        except AccessError:
            raise AccessError(message) from None
