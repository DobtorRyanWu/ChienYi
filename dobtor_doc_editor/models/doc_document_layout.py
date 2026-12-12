# -*- coding: utf-8 -*-
"""後台文件畫面 B（2026-12-12，使用者：「後台編輯文件選b」＝整頁預覽、設定收在側邊）。

這裡只加「畫面顯示用」的欄位：
* 邊距改用公分＋三個預設（窄／標準／寬）。存的仍是 margin_top／bottom／left／right（px），
  公分只是換算後顯示；舊文件沒有人去改就一個數字都不會動。
* 一行摘要（範本・紙張・邊距・協作者人數）、「來自哪張單據」連結。

產生 PDF／Word 的程式一行不改（使用者：「印出或匯出文件有固定格式，不能更動!」）。
"""
from odoo import api, fields, models

# 96 dpi：1 公分 ＝ 96 / 2.54 px（和匯出時 px→mm／cm 的換算同一個基準）
PX_PER_CM = 96 / 2.54

MARGIN_FIELDS = ('margin_top', 'margin_bottom', 'margin_left', 'margin_right')

# Word 的三個邊距預設，依 MARGIN_FIELDS 的順序（上、下、左、右，px）。
# 96 px ＝ 2.54 公分 ＝ 現在新文件的預設值，所以舊文件打開就是「標準」。
MARGIN_PRESETS = {
    'narrow': (48, 48, 48, 48),     # 1.27 公分
    'normal': (96, 96, 96, 96),     # 2.54 公分
    'wide': (96, 96, 192, 192),     # 上下 2.54、左右 5.08 公分
}
MARGIN_PRESET_SELECTION = [
    ('narrow', '窄'),
    ('normal', '標準'),
    ('wide', '寬'),
    ('custom', '自訂'),
]
# 公分欄位顯示到小數第二位：0.01 公分 ≈ 0.38 px < 0.5 px，存回 px 四捨五入後一定是原值
CM_DIGITS = (5, 2)


def px_to_cm(px):
    return round((px or 0) / PX_PER_CM, CM_DIGITS[1])


def cm_to_px(cm):
    return int(round((cm or 0.0) * PX_PER_CM))


class DocDocumentLayout(models.Model):
    _inherit = 'doc.document'

    margin_preset = fields.Selection(
        MARGIN_PRESET_SELECTION,
        string='邊距',
        compute='_compute_margin_preset',
        inverse='_inverse_margin_preset',
        readonly=False,
        help='窄 1.27 公分；標準 2.54 公分；寬＝上下 2.54、左右 5.08 公分。選「自訂」可以逐邊填公分。',
    )
    margin_top_cm = fields.Float(
        string='上（公分）', digits=CM_DIGITS,
        compute='_compute_margin_cm', inverse='_inverse_margin_top_cm', readonly=False)
    margin_bottom_cm = fields.Float(
        string='下（公分）', digits=CM_DIGITS,
        compute='_compute_margin_cm', inverse='_inverse_margin_bottom_cm', readonly=False)
    margin_left_cm = fields.Float(
        string='左（公分）', digits=CM_DIGITS,
        compute='_compute_margin_cm', inverse='_inverse_margin_left_cm', readonly=False)
    margin_right_cm = fields.Float(
        string='右（公分）', digits=CM_DIGITS,
        compute='_compute_margin_cm', inverse='_inverse_margin_right_cm', readonly=False)

    template_scope_label = fields.Char(
        string='範本所屬', compute='_compute_layout_labels',
        help='這份文件用的範本是全站共用的，還是某家公司自己的版本')
    layout_summary = fields.Char(string='摘要', compute='_compute_layout_labels')
    source_record_ref = fields.Reference(
        selection='_selection_source_record_models',
        string='來自哪張單據',
        compute='_compute_source_record_ref',
        help='這份文件綁定的單據；沒有權限看那張單據時不顯示')

    # ─── 邊距：預設 ⇄ px ───────────────────────────────────────

    @api.depends(*MARGIN_FIELDS)
    def _compute_margin_preset(self):
        for rec in self:
            current = tuple(rec[f] for f in MARGIN_FIELDS)
            rec.margin_preset = next(
                (key for key, values in MARGIN_PRESETS.items() if values == current),
                'custom')

    def _inverse_margin_preset(self):
        for rec in self:
            values = MARGIN_PRESETS.get(rec.margin_preset)
            if not values:
                continue  # 自訂：交給公分欄位
            current = tuple(rec[f] for f in MARGIN_FIELDS)
            if current != values:
                rec.write(dict(zip(MARGIN_FIELDS, values)))

    @api.onchange('margin_preset')
    def _onchange_margin_preset(self):
        # 表單上一選預設就把 px 與公分一起換掉（不等存檔）
        for rec in self:
            values = MARGIN_PRESETS.get(rec.margin_preset)
            if values:
                for name, value in zip(MARGIN_FIELDS, values):
                    rec[name] = value

    # ─── 邊距：公分 ⇄ px ───────────────────────────────────────

    @api.depends(*MARGIN_FIELDS)
    def _compute_margin_cm(self):
        for rec in self:
            for name in MARGIN_FIELDS:
                rec[f'{name}_cm'] = px_to_cm(rec[name])

    def _inverse_margin_cm(self, name):
        for rec in self:
            px = cm_to_px(rec[f'{name}_cm'])
            if rec[name] != px:
                rec[name] = px

    def _inverse_margin_top_cm(self):
        self._inverse_margin_cm('margin_top')

    def _inverse_margin_bottom_cm(self):
        self._inverse_margin_cm('margin_bottom')

    def _inverse_margin_left_cm(self):
        self._inverse_margin_cm('margin_left')

    def _inverse_margin_right_cm(self):
        self._inverse_margin_cm('margin_right')

    @api.onchange('margin_top_cm', 'margin_bottom_cm', 'margin_left_cm', 'margin_right_cm')
    def _onchange_margin_cm(self):
        for rec in self:
            for name in MARGIN_FIELDS:
                px = cm_to_px(rec[f'{name}_cm'])
                if rec[name] != px:
                    rec[name] = px

    # ─── 摘要與標籤 ────────────────────────────────────────────

    @api.depends('template_id', 'template_id.company_id', 'template_id.name',
                 'page_format', 'page_orientation', 'collaborator_ids', *MARGIN_FIELDS)
    def _compute_layout_labels(self):
        formats = dict(self._fields['page_format']._description_selection(self.env))
        presets = dict(MARGIN_PRESET_SELECTION)
        for rec in self:
            template = rec.template_id
            if template:
                scope = '本公司版本' if template.company_id else '全站共用'
                rec.template_scope_label = scope
                template_part = f'{template.name}（{scope}）'
            else:
                rec.template_scope_label = False
                template_part = '沒有用範本'
            paper = formats.get(rec.page_format, rec.page_format or '')
            direction = '橫式' if rec.page_orientation == 'landscape' else '直式'
            current = tuple(rec[f] for f in MARGIN_FIELDS)
            preset = next(
                (key for key, values in MARGIN_PRESETS.items() if values == current), 'custom')
            rec.layout_summary = '・'.join([
                template_part,
                f'{paper} {direction}'.strip(),
                f'邊距{presets[preset]}',
                f'協作者 {len(rec.collaborator_ids)} 人',
            ])

    @api.model
    def _selection_source_record_models(self):
        return [(m.model, m.name) for m in self.env['ir.model'].sudo().search([])]

    @api.depends('model_name', 'res_id')
    def _compute_source_record_ref(self):
        for rec in self:
            rec.source_record_ref = False
            if not (rec.model_name and rec.res_id) or rec.model_name not in self.env:
                continue
            target = self.env[rec.model_name].browse(rec.res_id)
            try:
                # 看不到那張單據（別家公司、沒權限、已刪除）就不顯示，免得整個表單打不開
                if target.exists() and target.has_access('read'):
                    target.display_name  # noqa: B018 — 先算一次，讀不到就跳過
                    rec.source_record_ref = f'{rec.model_name},{rec.res_id}'
            except Exception:  # noqa: BLE001 — 只是顯示用的連結，任何錯誤都當成不顯示
                rec.source_record_ref = False
