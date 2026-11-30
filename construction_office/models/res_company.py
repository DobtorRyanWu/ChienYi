# -*- coding: utf-8 -*-
"""公司的公文設定：發文代字（使用者 2026-11-27 選「照政府的做法」編收發文號）。

政府公文的發文字號＝機關代字＋「字第」＋文號＋「號」（例：院臺綜字第1125010368號）。
這裡讓每家公司自己設代字；有設的話，發文沒填文號時自動帶「○○字第1150001號」
（construction.official.doc._assign_register_no）。沒設就只給發文號，文號留給人填。
"""
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    official_doc_prefix = fields.Char(
        string='發文代字',
        help='公文發文字號開頭的代字，例：填「甲乙工」，發文字號就是「甲乙工字第1150001號」。'
             '不用把「字第」打進來。沒填＝發文只編發文號，文號自己填。')
