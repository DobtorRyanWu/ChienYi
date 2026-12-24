# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from odoo import fields, models


class QyDmsFileVersion(models.Model):
    """檔案的舊版本：上載新版本時，把「換掉之前」的內容存在這裡。"""
    _name = 'qy.dms.file.version'
    _description = '文件舊版本'
    _order = 'create_date desc, id desc'

    file_id = fields.Many2one('dms.file', '檔案', required=True, index=True, ondelete='cascade')
    name = fields.Char('當時的檔名', required=True)
    content = fields.Binary('內容', attachment=True, required=True)
    mimetype = fields.Char('類型')
    size = fields.Float('大小（位元組）')
    user_id = fields.Many2one('res.users', '上載的人', default=lambda self: self.env.uid, ondelete='set null')
    note = fields.Char('備註')
