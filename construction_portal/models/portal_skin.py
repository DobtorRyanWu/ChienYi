# -*- coding: utf-8 -*-
"""手機前台的皮膚（2026-12-23）：每個帳號自己選，記在這裡；沒有紀錄＝原版。

皮膚只換樣式檔：頁面、按鈕、欄位、權限都是同一份模板。伺服器把選到的代號寫在 <html data-skin="…">
（views/portal_skin_templates.xml），static/src/css/skins/ 的樣式都掛在 html[data-skin] 底下，沒有這個屬性就是原版。

* 自己一張表、不加在 res.users：換版時程式先到、資料庫還沒升級的那段時間，res.users 多一個欄位會讓全站登不進去。
* 要收掉某一款：從 SKINS 拿掉那一列。存著那個代號的人自動回到原版（_current 只認 SKINS 裡有的），資料不用清。
"""
from odoo import api, fields, models

# (代號, 名稱, 一句說明)；代號就是 data-skin 的值，也是樣式檔裡用的名字。順序＝「外觀」裡的順序
SKINS = [
    ('card', '卡片藍', '白卡片、藍色重點'),
    ('titan', '鈦銀藍', '柔和偏淺的銀藍'),
    ('glass', '玻璃', '天空底、半透明片'),
    ('widget', '小工具', '一格一格的圓角方塊'),
    ('today', '今天清單', '白底細線，沒有卡片'),
]
SKIN_CODES = frozenset(code for code, _name, _hint in SKINS)


class ConstructionPortalSkin(models.Model):
    _name = 'construction.portal.skin'
    _description = '手機前台的皮膚'
    _rec_name = 'user_id'

    user_id = fields.Many2one('res.users', string='使用者', required=True, index=True, ondelete='cascade')
    skin = fields.Selection([(code, name) for code, name, _hint in SKINS], string='皮膚', required=True)

    _sql_constraints = [
        ('user_uniq', 'unique(user_id)', '一個帳號只能有一筆皮膚設定。'),
    ]

    @api.model
    def _choices(self):
        """「外觀」清單：原版排第一，代號是空字串。"""
        return [('', '原版', '原本的樣子')] + SKINS

    @api.model
    def _current(self):
        """目前登入的人選的皮膚代號；沒登入、沒選過、那一款已經收掉 → False（原版）。"""
        user = self.env.user
        if not user or user._is_public():
            return False
        row = self.sudo().search([('user_id', '=', user.id)], limit=1)
        return row.skin if row.skin in SKIN_CODES else False

    @api.model
    def _choose(self, code):
        """把目前登入的人的皮膚換成 code（空的＝回到原版）。不認得的代號回 False，什麼都不改。"""
        user = self.env.user
        if not user or user._is_public() or (code and code not in SKIN_CODES):
            return False
        Skin = self.sudo()
        row = Skin.search([('user_id', '=', user.id)], limit=1)
        if not code:
            row.unlink()
        elif row:
            row.skin = code
        else:
            Skin.create({'user_id': user.id, 'skin': code})
        return True
