# -*- coding: utf-8 -*-
"""公司設定：每月估驗送件日（淞源 11-26 清單 m1126-01，使用者 11-28 定案）。

公司儀表板「最近一期估驗」的準時燈號用它判斷：這個月的送件日（含）以前提出＝準時。
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError

DEFAULT_ESTIMATE_DUE_DAY = 5
MIN_ESTIMATE_DUE_DAY = 1
MAX_ESTIMATE_DUE_DAY = 28           # 每個月都有的日子（避開 29～31）


class ResCompany(models.Model):
    _inherit = 'res.company'

    dash_estimate_due_day = fields.Integer(
        string='每月估驗送件日', default=DEFAULT_ESTIMATE_DUE_DAY, required=True,
        help='每個月幾號（含）以前要提出估驗。公司儀表板「最近一期估驗」的準時燈號用它判斷：'
             '這個月送件日以前提出＝準時、之後才提出＝逾期送、過了送件日還沒提出＝逾期未送。')

    @api.model_create_multi
    def create(self, vals_list):
        """新增公司：替「自家公司是營造廠的公司員工」補進允許公司（2026-12-09 分級重整）。

        這種帳號的工程掛在監造公司底下，站上之後多一家監造公司（放進別家監造廠的工程）也要看得到；
        邏輯在 res.users._dash_add_companies_to_contractor_staff（只加新增的這幾家，本庫主公司不加）。
        """
        companies = super().create(vals_list)
        self.env['res.users']._dash_add_companies_to_contractor_staff(companies)
        return companies

    @api.constrains('dash_estimate_due_day')
    def _check_dash_estimate_due_day(self):
        for company in self:
            if not MIN_ESTIMATE_DUE_DAY <= company.dash_estimate_due_day <= MAX_ESTIMATE_DUE_DAY:
                raise ValidationError('每月估驗送件日要在 %s 到 %s 號之間。' % (MIN_ESTIMATE_DUE_DAY, MAX_ESTIMATE_DUE_DAY))

    def _dash_estimate_due_day(self):
        """送件日；沒有公司（空的 recordset）用預設值。公司設定讀取用 sudo：只讀這一個整數，
        前台帳號對 res.company 沒有讀取權但要看得到燈號。"""
        if not self:
            return DEFAULT_ESTIMATE_DUE_DAY
        self.ensure_one()
        return self.sudo().dash_estimate_due_day
