# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from odoo import fields, models


class QyDmsFileRequestUpload(models.TransientModel):
    _name = 'qy.dms.file.request.upload'
    _description = '上傳請求的文件'

    request_id = fields.Many2one('qy.dms.file.request', '請求', required=True, ondelete='cascade')
    request_name = fields.Char(related='request_id.name', string='請求的文件')
    file_name = fields.Char('檔名', required=True)
    content = fields.Binary('檔案', required=True, attachment=False)

    def action_confirm(self):
        self.ensure_one()
        self.request_id.action_fulfil(self.file_name, self.content)
        return {'type': 'ir.actions.act_window_close'}
