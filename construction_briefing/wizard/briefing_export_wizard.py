# -*- coding: utf-8 -*-
"""產出查核簡報：選底版與資料截止日 → 把工程資料填進底版 → 下載 pptx。

產出的檔放在這個視窗自己的紀錄上（不掛在工程上）：只有按的人自己下載得到（security 的 rule_briefing_export_wizard_owner），
視窗紀錄被系統定期清掉時檔案一起清。0.1.0 掛在工程上——能看工程的人都拿得到，裡面卻可能有他在權限開關表上被關掉的資料。
"""
import base64

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..utils.pptx_fill import BriefingFillError, fill_presentation

FILENAME_DATE_FORMAT = '%Y%m%d'
DOWNLOAD_URL = ('/web/content?model=construction.briefing.export.wizard&id=%s'
                '&field=output_file&filename_field=output_filename&download=true')
# 檔名不能有的字元（Windows 存檔會失敗）換成底線
FILENAME_FORBIDDEN = '\\/:*?"<>|\r\n\t'


class ConstructionBriefingExportWizard(models.TransientModel):
    _name = 'construction.briefing.export.wizard'
    _description = '產出查核簡報'

    project_id = fields.Many2one('project.project', string='工程', required=True, readonly=True)
    company_id = fields.Many2one('res.company', string='工程所屬公司', compute='_compute_company_id')
    # 不設必填：畫面上任何按鈕（例：清單的「拿掉」）都會先存檔，底版空著時會被必填擋下。產出時才檢查（action_export）
    template_id = fields.Many2one(
        'construction.briefing.template', string='底版',
        domain="[('company_id', '=', company_id)]",
        default=lambda self: self._default_template_id())
    date_to = fields.Date(
        string='資料截止日', required=True, default=fields.Date.context_today,
        help='工期、進度、估驗、缺失、送審、自主檢查、檢試驗、降雨天數、照片都算到這一天（含）為止。'
             '只有工作項目表的契約金額與已施工金額是現在的數字。沒有資料的章節（例如還沒有計畫書送審紀錄）那一張不會出。')
    template_mismatch = fields.Char(string='底版與業主', compute='_compute_template_mismatch')
    chart_ids = fields.Many2many(
        'construction.briefing.chart', 'briefing_export_chart_rel', 'wizard_id', 'chart_id',    # 自動取的關聯表名稱超過 63 字
        string='加放的統計圖', domain="[('project_id', '=', project_id)]",
        default=lambda self: self._default_chart_ids(),
        help='公司儀表板「統計圖表」頁按「放進查核簡報」的圖，一張圖出一張投影片。')
    template_problem = fields.Text(string='底版要處理的地方', related='template_id.scan_problem')
    output_file = fields.Binary(string='產出的簡報', readonly=True, attachment=True)
    output_filename = fields.Char(string='產出的檔名', readonly=True)

    @api.depends('project_id')
    def _compute_company_id(self):
        for wizard in self:
            wizard.company_id = wizard.project_id.company_id or self.env.company

    @api.model
    def _default_template_id(self):
        """自動帶底版：業主對得上的那一份；沒有的話，工程所屬公司只有一份通用底版時帶它。"""
        project = self.env['project.project'].browse(self.env.context.get('default_project_id'))
        return self.env['construction.briefing.template']._pick_for_project(project) or False

    @api.model
    def _default_chart_ids(self):
        return self.env['construction.briefing.chart'].search(
            [('project_id', '=', self.env.context.get('default_project_id') or 0)])

    @api.depends('template_id', 'project_id')
    def _compute_template_mismatch(self):
        """選了別的業主的底版：提醒，不擋（有時候就是要借用）。"""
        for wizard in self:
            template, authority = wizard.template_id, wizard.project_id.authority_name
            wizard.template_mismatch = _('這份底版是給「%(keywords)s」用的，這個工程的業主是「%(authority)s」。') % {
                'keywords': template.authority_keywords, 'authority': authority or _('（沒填）'),
            } if template and template._matches_authority(authority) is False else False

    def action_export(self):
        self.ensure_one()
        project = self.project_id
        project._briefing_check_user()
        template = self.template_id
        if not template:
            raise UserError(_('請先選底版。這家公司還沒有底版時，請系統管理員到 系統設定 → 樣板設定 → 查核簡報底版 上傳。'))
        if template.company_id != self.company_id:
            raise UserError(_('這份底版不是工程所屬公司的，請換一份。'))
        charts = self.chart_ids.sorted(lambda chart: (chart.sequence, chart.id))
        if charts.project_id - project:
            raise UserError(_('加放的統計圖裡有別的工程的，請拿掉再產出。'))
        # 底版用到哪些圖表、照片（上傳時讀好存著的）：沒用到的不算，進度曲線與照片比較花時間
        scan, scan_error = template._scan()
        if scan_error:
            raise UserError(scan_error)
        # 舊版上傳的底版，存著的讀取結果沒有照片（0.3.0 以前）或單張圖片（0.4.0 以前）那一項：這種就全部算
        data = project._briefing_data(self.date_to, wanted=scan if scan and 'images' in scan else None)
        extras = project._briefing_extra_charts(charts, self.date_to)
        content = base64.b64decode(template.with_context(bin_size=False).pptx_file or b'')
        try:
            output, report = fill_presentation(
                content, data['values'], data['tables'], data['charts'], data['photos'], data['images'], extras)
        except BriefingFillError as error:
            raise UserError(str(error))
        # 上游有幾筆，簡報裡就要有幾筆：對不上寧可不出檔
        for key, written in report['tables'].items():
            expected = len(data['tables'][key])
            if written != expected:
                raise UserError(_('表格 %(key)s 應該有 %(expected)s 筆，簡報裡只寫了 %(written)s 筆，沒有出檔。') % {
                    'key': key, 'expected': expected, 'written': written})
        for key, written in report['photos'].items():
            expected = len(data['photos'][key])
            if written != expected:
                raise UserError(_('照片 %(key)s 應該有 %(expected)s 張，簡報裡只放了 %(written)s 張，沒有出檔。') % {
                    'key': key, 'expected': expected, 'written': written})
        if report['extras'] != len(extras):
            raise UserError(_('加放的統計圖應該有 %(expected)s 張，簡報裡只放了 %(written)s 張，沒有出檔。') % {
                'expected': len(extras), 'written': report['extras']})
        self.write({'output_file': base64.b64encode(output), 'output_filename': self._filename(project)})
        return {
            'type': 'ir.actions.act_url',
            'url': DOWNLOAD_URL % self.id,
            'target': 'self',
        }

    def _filename(self, project):
        name = ''.join('_' if char in FILENAME_FORBIDDEN else char for char in (project.name or str(project.id)))
        return '查核簡報_%s_%s.pptx' % (name, self.date_to.strftime(FILENAME_DATE_FORMAT))
