# -*- coding: utf-8 -*-
from odoo import fields, models

# 逾期違約金每日比率的預設值：契約金額的千分之一。
# 來源：使用者 12-20 確認「有公式的自動算」；1209 會議老闆舉的「一天罰一萬五／一天罰一千」
# 對得上契約金額 1,500 萬／100 萬的千分之一。各契約寫的比率不一定一樣，所以每個工程可以改。
DEFAULT_PENALTY_DAILY_PERMILLE = 1.0
PERMILLE_FIELD_DIGITS = (6, 3)


class ProjectProject(models.Model):
    _inherit = 'project.project'

    qy_penalty_daily_permille = fields.Float(
        string='逾期違約金每日比率（‰）', digits=PERMILLE_FIELD_DIGITS, default=DEFAULT_PENALTY_DAILY_PERMILLE,
        help='逾期一天罰契約金額的千分之幾，請照契約填（預設千分之一）。\n'
             '罰款依據選「照契約金額算」的待辦：每日罰款＝契約金額 × 這個比率。')
