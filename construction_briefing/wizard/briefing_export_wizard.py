# -*- coding: utf-8 -*-
"""產出查核簡報：選底版與資料截止日 → 把工程資料填進底版 → 下載 pptx。"""
import base64

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.construction_template.models.template_export_mixin import EXPORT_ATTACHMENT_MARKER

from ..utils.pptx_fill import BriefingFillError, fill_presentation

PPTX_MIMETYPE = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
FILENAME_DATE_FORMAT = '%Y%m%d'
# 檔名不能有的字元（Windows 存檔會失敗）換成底線
FILENAME_FORBIDDEN = '\\/:*?"<>|\r\n\t'


class ConstructionBriefingExportWizard(models.TransientModel):
    _name = 'construction.briefing.export.wizard'
    _description = '產出查核簡報'

    project_id = fields.Many2one('project.project', string='工程', required=True, readonly=True)
    company_id = fields.Many2one('res.company', string='工程所屬公司', compute='_compute_company_id')
    template_id = fields.Many2one(
        'construction.briefing.template', string='底版', required=True,
        domain="[('company_id', '=', company_id)]",
        default=lambda self: self._default_template_id())
    date_to = fields.Date(
        string='資料截止日', required=True, default=fields.Date.context_today,
        help='工期、進度、缺失、送審的數字都算到這一天（含）為止。')
    template_problem = fields.Text(string='底版要處理的地方', related='template_id.scan_problem')

    @api.depends('project_id')
    def _compute_company_id(self):
        for wizard in self:
            wizard.company_id = wizard.project_id.company_id or self.env.company

    @api.model
    def _default_template_id(self):
        """工程所屬公司只有一份底版時直接帶出來。"""
        project = self.env['project.project'].browse(self.env.context.get('default_project_id'))
        company = project.company_id or self.env.company
        templates = self.env['construction.briefing.template'].search([('company_id', '=', company.id)], limit=2)
        return templates if len(templates) == 1 else False

    def action_export(self):
        self.ensure_one()
        project = self.project_id
        project._briefing_check_user()
        template = self.template_id
        if template.company_id != self.company_id:
            raise UserError(_('這份底版不是工程所屬公司的，請換一份。'))
        data = project._briefing_data(self.date_to)
        content = base64.b64decode(template.with_context(bin_size=False).pptx_file or b'')
        try:
            output, report = fill_presentation(content, data['values'], data['tables'], data['charts'])
        except BriefingFillError as error:
            raise UserError(str(error))
        # 上游有幾筆，簡報裡就要有幾筆：對不上寧可不出檔
        for key, written in report['tables'].items():
            expected = len(data['tables'][key])
            if written != expected:
                raise UserError(_('表格 %(key)s 應該有 %(expected)s 筆，簡報裡只寫了 %(written)s 筆，沒有出檔。') % {
                    'key': key, 'expected': expected, 'written': written})
        attachment = self._create_attachment(project, self._filename(project), output)
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }

    def _filename(self, project):
        name = ''.join('_' if char in FILENAME_FORBIDDEN else char for char in (project.name or str(project.id)))
        return '查核簡報_%s_%s.pptx' % (name, self.date_to.strftime(FILENAME_DATE_FORMAT))

    @api.model
    def _create_attachment(self, project, filename, content):
        """下載用的檔掛在工程上；同一個工程、同一個檔名重複產出時，先刪上一次產出的那一份（不累積）。

        標記沿用套印文件的 EXPORT_ATTACHMENT_MARKER：只刪帶標記的，使用者自己上傳到工程的附件不會被動到。
        以按按鈕的人的權限建立與刪除（能用這個功能的人本來就能改工程）。
        """
        Attachment = self.env['ir.attachment']
        Attachment.search([
            ('res_model', '=', project._name),
            ('res_id', '=', project.id),
            ('name', '=', filename),
            ('description', '=', EXPORT_ATTACHMENT_MARKER),
        ]).unlink()
        return Attachment.create({
            'name': filename,
            'raw': content,
            'description': EXPORT_ATTACHMENT_MARKER,
            'res_model': project._name,
            'res_id': project.id,
            'mimetype': PPTX_MIMETYPE,
        })
