# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
import logging

from odoo import api, models

from ..constants import ATTACHMENT_RULE_FORBIDDEN_PREFIXES, LOG_PREFIX

_logger = logging.getLogger(__name__)


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._qy_dms_auto_file()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'res_id' in vals or 'res_model' in vals:
            self._qy_dms_auto_file()
        return res

    def _dms_operations(self):
        """單據的附件會自動出現在「文件」；存在欄位裡的內容（大頭貼、簽名圖…）不是附件，不要跟著進去"""
        return super(IrAttachment, self.filtered(lambda attachment: not attachment.res_field))._dms_operations()

    def _qy_dms_auto_file(self):
        """依「附件自動歸檔」規則，把單據上的附件複製一份到指定資料夾（失敗只記 log，不影響原本的上傳）。"""
        if self.env.context.get('dms_file'):
            return
        candidates = self.filtered(
            lambda a: a.res_model and a.res_id and not a.res_field and a.type == 'binary'
            and not a.res_model.startswith(ATTACHMENT_RULE_FORBIDDEN_PREFIXES))
        if not candidates:
            return
        # sudo：規則是管理員設定的，上傳附件的人不一定看得到；只用來決定要歸到哪裡
        rules = self.env['qy.dms.attachment.rule'].sudo().search(
            [('model_name', 'in', candidates.mapped('res_model'))])
        if not rules:
            return
        File = self.env['dms.file'].sudo()
        for attachment in candidates:
            for rule in rules.filtered(
                    lambda r: r.model_name == attachment.res_model and r.company_id == attachment.company_id):
                try:
                    with self.env.cr.savepoint():
                        rule._qy_copy_attachment(attachment, File)
                except Exception:  # noqa: BLE001 - 歸檔失敗不能讓使用者上傳附件失敗
                    _logger.warning('%s: 附件 %s 自動歸檔失敗（規則 %s）', LOG_PREFIX, attachment.id, rule.id,
                                    exc_info=True)
