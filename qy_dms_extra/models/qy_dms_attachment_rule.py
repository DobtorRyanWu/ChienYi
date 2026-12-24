# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from odoo import _, api, fields, models
from odoo.addons.dms.tools.file import unique_name
from odoo.exceptions import AccessError, ValidationError

from ..constants import ATTACHMENT_RULE_FORBIDDEN_PREFIXES


class QyDmsAttachmentRule(models.Model):
    """集中設定：哪個模型的附件自動複製一份進哪個資料夾、貼哪些標籤。"""
    _name = 'qy.dms.attachment.rule'
    _description = '附件自動歸檔規則'
    _check_company_auto = True
    _order = 'model_name, id'

    name = fields.Char('規則名稱', compute='_compute_name', store=True)
    active = fields.Boolean('有效', default=True)
    model_id = fields.Many2one(
        'ir.model', 'App（模型）', required=True, ondelete='cascade', index=True,
        domain=[('transient', '=', False)], help='這個模型的單據上傳的附件，會自動複製一份到下面的資料夾。')
    model_name = fields.Char(related='model_id.model', string='模型代碼', store=True, index=True)
    directory_id = fields.Many2one(
        'dms.directory', '歸檔到資料夾', required=True, check_company=True, ondelete='cascade',
        domain=[('storage_id.save_type', '!=', 'attachment')])
    tag_ids = fields.Many2many('dms.tag', string='貼上標籤')
    company_id = fields.Many2one('res.company', '公司', default=lambda self: self.env.company, index=True,
                                 help='只歸檔這家公司的附件；留空代表只處理沒有公司的附件。')

    @api.depends('model_id', 'directory_id')
    def _compute_name(self):
        for rule in self:
            # sudo：只讀模型的顯示名稱
            rule.name = '%s → %s' % (rule.sudo().model_id.name or '', rule.directory_id.display_name or '')

    @api.constrains('model_id')
    def _check_model_allowed(self):
        for rule in self:
            model = rule.model_name or ''
            if model.startswith(ATTACHMENT_RULE_FORBIDDEN_PREFIXES):
                raise ValidationError(_('文件與系統本身的模型不能設定自動歸檔。'))

    @api.constrains('model_id', 'company_id', 'active')
    def _check_unique_rule(self):
        for rule in self.filtered('active'):
            clash = self.with_context(active_test=True).search_count([
                ('id', '!=', rule.id), ('model_id', '=', rule.model_id.id),
                ('company_id', '=', rule.company_id.id)])
            if clash:
                raise ValidationError(_('同一個 App、同一家公司只能有一條有效的規則。'))

    @api.constrains('directory_id')
    def _check_directory_usable(self):
        for rule in self:
            # sudo：只讀資料夾是否在用
            if not rule.directory_id.sudo().active:
                raise ValidationError(_('資料夾已在垃圾桶或已封存。'))

    def _check_editor_can_upload(self):
        """規則會用系統身分往資料夾建檔，所以設定規則的人自己要有那個資料夾的建檔權限。"""
        if self.env.su:
            return
        for rule in self:
            if not rule.directory_id._qy_user_can_create_file(self.env.user):
                raise AccessError(_('你沒有在這個資料夾建立檔案的權限，不能把它設為自動歸檔的目的地。'))

    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        rules._check_editor_can_upload()
        return rules

    def write(self, vals):
        res = super().write(vals)
        if 'directory_id' in vals:
            self.check_access('write')           # 換到別的資料夾之後，再確認仍有權限
            self._check_editor_can_upload()
        return res

    def _qy_copy_attachment(self, attachment, file_model):
        """把一個附件複製成文件（不連到原附件，所以刪文件不會刪到單據上的附件）。"""
        self.ensure_one()
        directory = self.directory_id
        if not directory.active:
            return False
        if file_model.with_context(active_test=False).search_count([
                ('qy_source_attachment_id', '=', attachment.id), ('directory_id', '=', directory.id)]):
            return False                           # 這個附件已經歸過檔了
        # sudo：附件內容來自上傳者本來就能存取的單據；目的地資料夾是管理員設定且設定時驗過權限的
        datas = attachment.sudo().datas
        if not datas:
            return False
        names = file_model.search([('directory_id', '=', directory.id)]).mapped('name')
        return file_model.create({
            'name': unique_name(attachment.name, names, escape_suffix=True),
            'directory_id': directory.id,
            'content': datas,
            'tag_ids': [(6, 0, self.tag_ids.ids)],
            'qy_source_attachment_id': attachment.id,
        })
