# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""文件的小視窗：重新命名、新增資料夾、加入網址、上載新版本、分拆 PDF。除了代建最上層資料夾，全部用使用者身分做。"""
import base64
from urllib.parse import urlparse

from odoo import _, api, fields, models
from odoo.addons.dms.tools.file import unique_name
from odoo.exceptions import UserError

from ..constants import URL_DEFAULT_NAME
from ..models.dms_file_actions import qy_check_url


class QyDmsFileRename(models.TransientModel):
    _name = 'qy.dms.file.rename'
    _description = '重新命名檔案'

    file_id = fields.Many2one('dms.file', '檔案', required=True, ondelete='cascade')
    name = fields.Char('新名稱', required=True)

    def action_confirm(self):
        self.ensure_one()
        self.file_id.qy_rename(self.name)
        return {'type': 'ir.actions.act_window_close'}


class QyDmsFolderQuick(models.TransientModel):
    _name = 'qy.dms.folder.quick'
    _description = '新增資料夾（只填名稱）'

    name = fields.Char('名稱', required=True)
    parent_id = fields.Many2one('dms.directory', '上層資料夾', default=lambda self: self._default_parent())

    @api.model
    def _default_parent(self):
        parent_id = self.env.context.get('default_parent_id') or self.env.context.get('active_id')
        if self.env.context.get('active_model') == 'dms.directory' and parent_id:
            return parent_id
        return self.env.context.get('default_parent_id') or False

    def action_confirm(self):
        self.ensure_one()
        name = (self.name or '').strip()
        if not name:
            raise UserError(_('名稱不能空白。'))
        if not self.parent_id:
            # 沒選上層：建成最上層資料夾。能新增資料夾的人本來就能自己開最上層，這裡只是代填儲存區與存取群組
            self.env['dms.directory'].check_access('create')
            directory = self.env.company._qy_dms_create_root(name).with_env(self.env)
        else:
            directory = self.env['dms.directory'].create({'name': name, 'parent_id': self.parent_id.id})
        return {'type': 'ir.actions.act_window', 'res_model': 'dms.directory', 'res_id': directory.id,
                'view_mode': 'form', 'target': 'current'}


class QyDmsUrlAdd(models.TransientModel):
    _name = 'qy.dms.url.add'
    _description = '加入網址'

    url = fields.Char('網址', required=True)
    name = fields.Char('名稱')
    directory_id = fields.Many2one('dms.directory', '資料夾', help='不選就放進「未分類」。')

    def action_confirm(self):
        self.ensure_one()
        url = qy_check_url(self.env, self.url)
        if not self.directory_id:
            self.env['dms.file'].check_access('create')
            self.directory_id = self.env.company._qy_dms_get_inbox()
        name = (self.name or '').strip() or urlparse(url).netloc or URL_DEFAULT_NAME
        names = self.directory_id.sudo().file_ids.mapped('name')    # sudo：只取同層檔名避免重名
        name = unique_name(name, names)
        file = self.env['dms.file'].create({
            'name': name, 'directory_id': self.directory_id.id, 'qy_url': url, 'content': base64.b64encode(b'')})
        return {'type': 'ir.actions.act_window', 'res_model': 'dms.file', 'res_id': file.id,
                'view_mode': 'form', 'target': 'current'}


class QyDmsFileVersionUpload(models.TransientModel):
    _name = 'qy.dms.file.version.upload'
    _description = '上載新版本'

    file_id = fields.Many2one('dms.file', '檔案', required=True, ondelete='cascade')
    filename = fields.Char('檔名')
    content = fields.Binary('新版本檔案', required=True, attachment=False)

    def action_confirm(self):
        self.ensure_one()
        self.file_id.qy_upload_version(self.filename, self.content)
        return {'type': 'ir.actions.act_window_close'}


class QyDmsPdfSplit(models.TransientModel):
    _name = 'qy.dms.pdf.split'
    _description = '分拆 PDF'

    file_id = fields.Many2one('dms.file', 'PDF 檔案', required=True, ondelete='cascade')
    line_ids = fields.One2many('qy.dms.pdf.split.line', 'wizard_id', '頁面')

    def qy_groups(self):
        """依「選取」與「在此頁後切開」算出每個新檔包含哪些頁；沒選的頁不輸出，也算切開。"""
        self.ensure_one()
        groups, current = [], []
        for line in self.line_ids.sorted('page_no'):
            if line.selected:
                current.append(line.page_no)
                if line.cut_after:
                    groups.append(current)
                    current = []
            elif current:
                groups.append(current)
                current = []
        if current:
            groups.append(current)
        return groups

    def action_confirm(self):
        self.ensure_one()
        created = self.file_id.qy_split_pdf(self.qy_groups())
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': _('已建立 %s 個新文件，原檔已移到垃圾桶。') % len(created), 'type': 'success',
                           'next': {'type': 'ir.actions.act_window_close'}}}


class QyDmsPdfSplitLine(models.TransientModel):
    _name = 'qy.dms.pdf.split.line'
    _description = '分拆 PDF 的頁面'
    _order = 'page_no'

    wizard_id = fields.Many2one('qy.dms.pdf.split', required=True, ondelete='cascade')
    page_no = fields.Integer('頁碼', required=True)
    selected = fields.Boolean('輸出', default=True)
    cut_after = fields.Boolean('在此頁後切開', default=True)
