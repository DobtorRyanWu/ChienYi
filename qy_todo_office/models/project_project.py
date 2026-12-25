# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# 逾期違約金每日比率的預設值：契約價金總額的千分之一。
# 來源（12-24 查契約本文）：臺北市工程採購契約第 18 條第 1 款「由機關於招標時載明比率；未載明者，為 1‰」；
# 新北市高灘地工程管理處契約第 17 條第 1 款直接寫 1‰。各契約寫的比率不一定一樣，所以每個工程可以改。
DEFAULT_PENALTY_DAILY_PERMILLE = 1.0
PERMILLE_FIELD_DIGITS = (6, 3)
# 契約多半是 1～3‰；超過這個數多半是打錯，提醒一下（只提醒、不擋）
HIGH_DAILY_PERMILLE = 100.0
# 逾期違約金總額的上限（契約價金總額的百分之幾）。各契約不同，12-24 查到的：八里（新北高灘處）10%、
# 113 年人孔（臺北市）10%、磺港溪 C 段 B 標與奇岩段（臺北市）20%。
# 預設 20%＝1.3.0 原本寫死的值（沒填的工程算出來不變）；要照每本契約改
DEFAULT_PENALTY_CAP_PERCENT = 20.0
PERCENT_FIELD_DIGITS = (5, 2)
MAX_PERCENT = 100.0


class ProjectProject(models.Model):
    _inherit = 'project.project'

    qy_penalty_daily_permille = fields.Float(
        string='逾期違約金每日比率（‰）', digits=PERMILLE_FIELD_DIGITS, default=DEFAULT_PENALTY_DAILY_PERMILLE,
        help='契約「遲延履約」條款寫的每日比率（契約價金總額的千分之幾；契約沒載明的通常是 1‰）。\n'
             '待辦的「違約金計算方式」選「依契約價金比率」時：每日違約金＝契約金額 × 這個比率。')
    qy_penalty_cap_percent = fields.Float(
        string='逾期違約金上限（契約價金 %）', digits=PERCENT_FIELD_DIGITS, default=DEFAULT_PENALTY_CAP_PERCENT,
        help='契約寫的逾期違約金總額上限（契約價金總額的百分之幾，多半是 10% 或 20%）。填 0 表示沒有上限。')
    qy_penalty_clause = fields.Char(
        string='逾期違約金條款', help='寫在契約的哪一條，例如：契約第 17 條第 1 款、第 4 款。待辦上會一起顯示。')

    @api.constrains('qy_penalty_daily_permille', 'qy_penalty_cap_percent')
    def _check_qy_penalty_terms(self):
        for project in self:
            if project.qy_penalty_daily_permille < 0:
                raise ValidationError(_('逾期違約金每日比率不能是負數。'))
            if not 0 <= project.qy_penalty_cap_percent <= MAX_PERCENT:
                raise ValidationError(_('逾期違約金上限要在 0～100% 之間（契約沒有上限就填 0）。'))

    # 金額由使用的公司自己照契約填，系統只提醒、不擋（使用者 12-25：「算頂多跳提醒」）
    @api.onchange('qy_penalty_cap_percent')
    def _onchange_qy_penalty_cap_percent(self):
        if not self.qy_penalty_cap_percent:
            return {'warning': {
                'title': _('逾期違約金上限是 0'),
                'message': _('0 表示沒有上限，違約金會一直累計。契約有寫上限的話，請照契約填（多半是 10% 或 20%）。')}}

    @api.onchange('qy_penalty_daily_permille')
    def _onchange_qy_penalty_daily_permille(self):
        if self.qy_penalty_daily_permille > HIGH_DAILY_PERMILLE:
            return {'warning': {
                'title': _('逾期違約金每日比率偏高'),
                'message': _('契約多半是 1‰（千分之一），請再確認一次有沒有打錯。')}}
