# -*- coding: utf-8 -*-
"""查核簡報底版：每家公司自己的簡報檔（pptx）整理過後上傳一次，之後每個工程都拿它抽換。

上傳時先讀一次：打不開就不讓存；底版用到哪些代號、表格、圖表列在畫面上，系統不認得的另外標出來
（留到產出時才發現，使用者只會看到「沒有出檔」）。
"""
import base64

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..utils.pptx_fill import (
    BriefingFillError, CAPTION_PREFIX, CHART_PREFIX, IMAGE_PREFIX, PHOTO_PREFIX, PHOTO_TOKEN_PREFIX, ROW_PREFIX, TABLE_PREFIX,
    scan_template,
)
from .project_briefing import BRIEFING_CHARTS, BRIEFING_IMAGES, BRIEFING_PHOTOS, BRIEFING_TABLES, BRIEFING_TOKENS

PPTX_EXTENSION = '.pptx'


class ConstructionBriefingTemplate(models.Model):
    _name = 'construction.briefing.template'
    _description = '查核簡報底版'
    _order = 'company_id, name, id'

    name = fields.Char(string='底版名稱', required=True)
    company_id = fields.Many2one(
        'res.company', string='公司', required=True, index=True, default=lambda self: self.env.company,
        help='這份底版是哪一家公司的；產出簡報時只能選工程所屬公司的底版。')
    active = fields.Boolean(string='啟用', default=True)
    pptx_file = fields.Binary(string='底版檔案（pptx）', required=True, attachment=True)
    pptx_filename = fields.Char(string='檔名')
    note = fields.Text(string='備註')
    # 讀底版的結果只在換檔時算一次存起來（底版可能很大，不要每次開表單都重讀）：
    # {'tokens': [...], 'tables': [...], 'charts': [...], 'photos': [...], 'slides': 張數}，讀不了時是 {'error': 訊息}
    # （0.3.0 以前存的沒有 photos、0.4.0 以前存的沒有 images：讀的地方一律用 .get）
    scan_data = fields.Json(string='底版讀取結果', compute='_compute_scan_data', store=True)
    slide_count = fields.Integer(string='張數', compute='_compute_scan')
    scan_summary = fields.Text(
        string='底版用到的東西', compute='_compute_scan',
        help='讀底版得到的：用到哪些代號、哪些表格（table:名稱）、哪些圖表（chart:名稱）、哪些照片位置（photo:名稱）、'
             '哪些單張圖片（image:名稱）。')
    scan_problem = fields.Text(
        string='要處理的地方', compute='_compute_scan',
        help='系統不認得的代號、表格、圖表或照片位置。不處理的話，產出時會報錯不出檔。')
    token_help = fields.Text(string='可以寫的代號', compute='_compute_token_help')

    @api.depends('pptx_file')
    def _compute_scan_data(self):
        for template in self:
            content = template.with_context(bin_size=False).pptx_file
            if not content:
                template.scan_data = False
                continue
            try:
                template.scan_data = scan_template(base64.b64decode(content))
            except BriefingFillError as error:
                template.scan_data = {'error': str(error)}

    def _scan(self):
        """這份底版讀到的東西。回 (結果, 錯誤訊息)；兩個只會有一個有值，還沒放檔案時兩個都沒有。"""
        self.ensure_one()
        data = self.scan_data or {}
        if data.get('error'):
            return None, data['error']
        return (data or None), False

    @api.model
    def _scan_problems(self, scan):
        """底版裡系統不認得的東西（白話、一行一項）。"""
        known_tokens = {name for name, _label in BRIEFING_TOKENS}
        known_rows = {ROW_PREFIX + field for _title, fields_ in BRIEFING_TABLES.values() for field, _label in fields_}
        known_rows |= {PHOTO_TOKEN_PREFIX + field for _title, fields_ in BRIEFING_PHOTOS.values() for field, _label in fields_}
        problems = []
        for token in scan['tokens']:
            if token not in known_tokens and token not in known_rows:
                problems.append(_('代號 {{%s}}：系統不認得') % token)
        for photo in scan.get('photos') or ():
            if photo not in BRIEFING_PHOTOS:
                problems.append(_('照片位置 %s%s：系統沒有這一組照片') % (PHOTO_PREFIX, photo))
        for image in scan.get('images') or ():
            if image not in BRIEFING_IMAGES:
                problems.append(_('圖片位置 %s%s：系統沒有這張圖') % (IMAGE_PREFIX, image))
        for table in scan['tables']:
            if table not in BRIEFING_TABLES:
                problems.append(_('表格 %s%s：系統沒有這張表') % (TABLE_PREFIX, table))
        for chart in scan['charts']:
            if chart not in BRIEFING_CHARTS:
                problems.append(_('圖表 %s%s：系統沒有這張圖') % (CHART_PREFIX, chart))
        return problems

    @api.depends('scan_data')
    def _compute_scan(self):
        for template in self:
            scan, error = template._scan()
            if not scan:
                template.slide_count = 0
                template.scan_summary = False
                template.scan_problem = error
                continue
            lines = [
                _('代號：%s') % ('、'.join('{{%s}}' % token for token in scan['tokens']) or _('（沒有）')),
                _('表格：%s') % ('、'.join(TABLE_PREFIX + name for name in scan['tables']) or _('（沒有）')),
                _('圖表：%s') % ('、'.join(CHART_PREFIX + name for name in scan['charts']) or _('（沒有）')),
                _('照片：%s') % ('、'.join(PHOTO_PREFIX + name for name in scan.get('photos') or ()) or _('（沒有）')),
                _('單張圖片：%s') % ('、'.join(IMAGE_PREFIX + name for name in scan.get('images') or ()) or _('（沒有）')),
            ]
            template.slide_count = scan['slides']
            template.scan_summary = '\n'.join(lines)
            template.scan_problem = '\n'.join(template._scan_problems(scan)) or False

    def _compute_token_help(self):
        lines = [_('文字：在底版要換的地方寫 {{代號}}')]
        lines += ['　{{%s}}　%s' % item for item in BRIEFING_TOKENS]
        for key, (title, fields_) in BRIEFING_TABLES.items():
            lines.append('')
            lines.append(_('表格「%(title)s」：在選取窗格把表格命名成 %(name)s，第一列資料列的格子寫：') % {
                'title': title, 'name': TABLE_PREFIX + key})
            lines += ['　{{%s%s}}　%s' % (ROW_PREFIX, field, label) for field, label in fields_]
        lines.append('')
        lines.append(_('圖表：在選取窗格把圖表命名成'))
        lines += ['　%s%s　%s' % (CHART_PREFIX, key, label) for key, label in BRIEFING_CHARTS.items()]
        for key, (title, fields_) in BRIEFING_PHOTOS.items():
            lines.append('')
            lines.append(_('照片「%(title)s」：要放照片的位置各畫一個方框、都命名成 %(photo)s；每張的圖說另外畫文字框、命名成 %(caption)s，裡面寫：') % {
                'title': title, 'photo': PHOTO_PREFIX + key, 'caption': CAPTION_PREFIX + key})
            lines += ['　{{%s%s}}　%s' % (PHOTO_TOKEN_PREFIX, field, label) for field, label in fields_]
        lines.append('')
        lines.append(_('單張圖片：畫一個方框、命名成（圖片會放大到填滿方框，多的裁掉；沒有圖時方框留著）'))
        lines += ['　%s%s　%s' % (IMAGE_PREFIX, key, label) for key, label in BRIEFING_IMAGES.items()]
        lines.append('')
        lines.append(_('沒有資料的那一張不會出：一張投影片上的表格、圖表、照片全部都沒有資料時，整張拿掉。'))
        text = '\n'.join(lines)
        for template in self:
            template.token_help = text

    @api.constrains('pptx_file', 'pptx_filename')
    def _check_pptx_file(self):
        for template in self:
            if template.pptx_filename and not template.pptx_filename.lower().endswith(PPTX_EXTENSION):
                raise ValidationError(_('底版要是 .pptx 檔（舊的 .ppt 請先用 PowerPoint 另存成 .pptx）。'))
            _scan, error = template._scan()
            if error:
                raise ValidationError(error)
