# -*- coding: utf-8 -*-
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""「不能改掛到自己沒有權限的公司」的共用約束（資料夾、模板、試算表都掛）。

公司隔離的全域規則只查寫入前的舊值，可以把自己公司的資料改掛到別家（2026-11-25 D2 先做資料夾；
2026-11-28 A2 抽成共用，模板與試算表一起掛）。
"""
from odoo import api, models
from odoo.exceptions import ValidationError


class WorkspaceCompanyGuard(models.AbstractModel):
    _name = 'spreadsheet.workspace.company.guard'
    _description = '試算表工作區：公司改掛檢查'

    @api.constrains('company_id')
    def _check_company_allowed(self):
        """留空（所有公司共用）不在這裡限制（模板另有 A5 的管理員限制）；sudo（系統程式、資料修正）不檢查。"""
        if self.env.su:
            return
        allowed = self.env.user.company_ids
        for record in self:
            if record.company_id and record.company_id not in allowed:
                # 不顯示公司名稱：使用者讀不到那家公司，顯示名稱本身會再丟存取錯誤
                raise ValidationError('不能把%s改掛到你沒有權限的公司。' % record._description)
