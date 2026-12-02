# -*- coding: utf-8 -*-
"""帳號的「代操作公司」：這個帳號建的公文歸哪家公司（淞源 2026-12-02，待辦 c-20261202-23）。

營造廠客戶庫（例 songyuan1）的工程掛在監造公司底下，營造廠只在工程的營造廠清單上；文書帳號是我們的代操作員，
主要公司＝主公司。照「工程所屬公司」歸，她替營造廠登的公文會歸到監造公司：不帶營造廠的發文代字、營造廠自己的人
也看不到。把她設成營造方（補範圍公司）不行——營造方帳號在後台一律唯讀（2026-12-02 在本機照正式站的樣子測過）。

不從工程的營造廠清單推論：監造方共用庫裡，主要公司不是工程所屬公司的代操帳號或管理員會被誤判成營造廠那邊。
所以在帳號上明寫；沒設的帳號，行為和原本完全一樣。
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResUsers(models.Model):
    _inherit = 'res.users'

    office_acting_company_id = fields.Many2one(
        'res.company', string='代操作公司（公文歸屬）', ondelete='set null',
        help='這個帳號替哪一家公司登公文。有設的話，新增公文沒指定所屬公司時一律歸這家公司'
             '（發文字號也用這家公司的發文代字），手機公文頁也看得到這家公司的公文。\n'
             '只對後台內部帳號有效；必須是這個帳號的允許公司之一。營造方帳號建的公文照舊歸它自己的公司，不看這一欄。')

    @api.constrains('office_acting_company_id')
    def _check_office_acting_company(self):
        """設定當下要是允許公司之一。只在改這一欄時檢查：之後允許公司被改掉（含營造廠主管的自動重算，
        construction_company_dashboard res.users._dash_apply_manager_companies）不擋——擋了會讓不相干的操作
        （例：把營造廠移出工程）失敗；那種情況 _office_acting_company() 回空，行為退回沒設的樣子。"""
        for user in self:
            company = user.office_acting_company_id
            if company and company not in user.company_ids:
                raise ValidationError(
                    '帳號「%s」的代操作公司「%s」不在它的允許公司裡。請先把這家公司加進允許公司，再設代操作公司。'
                    % (user.name, company.name))

    def _office_acting_company(self):
        """這個帳號建公文時要歸的代操作公司；沒設、前台帳號、或已不在允許公司內 → 空。

        判定只看帳號本身（sudo 讀欄位：呼叫端可能是前台或受限帳號，讀不到 res.users 的其他欄位）。
        """
        self.ensure_one()
        user = self.sudo()
        company = user.office_acting_company_id
        if user.share or not company or company not in user.company_ids:
            return self.env['res.company']
        return company
