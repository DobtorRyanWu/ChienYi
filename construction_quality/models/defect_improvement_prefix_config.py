# -*- coding: utf-8 -*-

from odoo import models, fields, api


class DefectImprovementPrefixConfig(models.Model):
    """缺失改善編號前綴配置"""
    _name = 'defect.improvement.prefix.config'
    _description = '缺失改善編號前綴設定'
    _order = 'project_id'

    # === 工程關聯 ===
    project_id = fields.Many2one(
        'project.project',
        string='工程案件',
        required=True,
        ondelete='cascade',
        index=True,
        help='此前綴配置所屬的工程案件')

    company_id = fields.Many2one(
        'res.company',
        string='公司',
        related='project_id.company_id',
        store=True,
        readonly=True)

    project_name = fields.Char(
        string='工程名稱',
        related='project_id.name',
        readonly=True)

    # === 編號前綴設定 ===
    supervision_prefix = fields.Char(
        string='監造編號前綴',
        required=True,
        help='監造單位使用的缺失改善編號前綴')

    contractor_prefix = fields.Char(
        string='營造編號前綴',
        required=True,
        help='營造廠商使用的缺失改善編號前綴')

    # === 備註 ===
    note = fields.Text(
        string='備註說明',
        help='此配置的額外說明')

    # === 約束與驗證 ===
    _sql_constraints = [
        ('unique_project_id',
         'UNIQUE(project_id)',
         '每個工程只能有一組編號前綴配置！'),
    ]

    # 2026-12-06（6.22.0，使用者決定比照舊系統）：拿掉前綴的格式檢查（10 字上限、只能中英數）——
    # 舊系統的前綴沒有長度、字元限制；編號照前綴原樣產生。前綴也不限唯一（不同工程可以用同一個前綴）。

    @api.depends('project_name', 'supervision_prefix', 'contractor_prefix')
    def _compute_display_name(self):
        """自訂顯示名稱（Odoo 18 用 display_name，不再呼叫 name_get）"""
        for record in self:
            record.display_name = (
                f"{record.project_name} (監造:{record.supervision_prefix} / 營造:{record.contractor_prefix})")
