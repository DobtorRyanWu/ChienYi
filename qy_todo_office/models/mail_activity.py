# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools import float_round

from odoo.addons.qy_todo.models.mail_activity import PENALTY_DIGITS, PENALTY_FIXED

# 違約金計算方式多一種：依契約價金比率（有公式、自動算）
PENALTY_CONTRACT = 'contract'
PERMILLE = 1000.0
PERCENT = 100.0


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    # 選項順序：不計違約金 → 依契約價金比率 → 每日定額（後面那個只寫 key＝把新選項插在它前面）
    qy_penalty_basis = fields.Selection(
        selection_add=[(PENALTY_CONTRACT, '依契約價金比率（自動計算）'), (PENALTY_FIXED,)],
        ondelete={PENALTY_CONTRACT: 'set default'})
    qy_penalty_clause = fields.Char(string='契約條款', related='qy_project_id.qy_penalty_clause')

    @api.depends('qy_project_id.contract_amount', 'qy_project_id.qy_penalty_daily_permille')
    def _compute_qy_penalty_daily(self):
        """依契約價金比率：每日違約金＝工程的契約金額 × 每日比率（‰）。沒選工程或沒有契約金額就是 0"""
        by_contract = self.filtered(lambda activity: activity.qy_penalty_basis == PENALTY_CONTRACT)
        for activity in by_contract:
            if activity._qy_todo_is_frozen():
                activity.qy_penalty_daily = activity.qy_penalty_daily
                continue
            project = activity.qy_project_id
            activity.qy_penalty_daily = float_round(
                project.contract_amount * project.qy_penalty_daily_permille / PERMILLE,
                precision_digits=PENALTY_DIGITS)
        super(MailActivity, self - by_contract)._compute_qy_penalty_daily()

    @api.depends('qy_penalty_basis', 'qy_project_id.contract_amount', 'qy_project_id.qy_penalty_cap_percent')
    def _compute_qy_due_state(self):
        # 多掛三個相依：上限跟著計算方式、契約金額、契約寫的上限變
        return super()._compute_qy_due_state()

    def _qy_penalty_cap(self):
        self.ensure_one()
        if self.qy_penalty_basis == PENALTY_CONTRACT:
            project = self.qy_project_id.sudo()
            return project.contract_amount * project.qy_penalty_cap_percent / PERCENT
        return super()._qy_penalty_cap()

    # 「只能掛自己讀得到的工程」不在這裡另外擋：construction_supervision_base 的 relational_input_guard
    # 本來就會擋（關聯欄位指到讀不到的記錄、而且有用最高權限算的欄位靠它），
    # tests/test_contract_penalty.py 的 test_cannot_point_contract_penalty_at_unreadable_project 守著這件事
