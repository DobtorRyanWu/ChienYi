# -*- coding: utf-8 -*-
"""手機前台的皮膚（2026-12-23）：每個帳號自己選，記在這裡；沒有紀錄＝原版。

皮膚只換樣式檔：頁面、按鈕、欄位、權限都是同一份模板。伺服器把選到的代號寫在 <html data-skin="…">
（views/portal_skin_templates.xml），static/src/css/skins/ 的樣式都掛在 html[data-skin] 底下，沒有這個屬性就是原版。

* 自己一張表、不加在 res.users：換版時程式先到、資料庫還沒升級的那段時間，res.users 多一個欄位會讓全站登不進去。
* 要收掉某一款：從 SKINS 拿掉那一列。存著那個代號的人自動回到原版（_current 只認 SKINS 裡有的），資料不用清。
* 只套在逐頁驗過的網址（skin_applies_to）：手機前台自己的頁與它連得到的帳號、保安頁。其他前台網頁（別的模組的
  Odoo 原生頁）沒有逐頁看過深色與各款的樣子，一律不寫 data-skin＝原版。要多套一頁：加進下面的清單，並且把那一頁看過。
"""
import re

from odoo import api, fields, models
from odoo.http import request

# (代號, 名稱, 一句說明)；代號就是 data-skin 的值，也是樣式檔裡用的名字。順序＝「外觀」裡的順序
SKINS = [
    ('card', '卡片藍', '白卡片、藍色重點'),
    ('titan', '鈦銀藍', '柔和偏淺的銀藍'),
    ('glass', '玻璃', '天空底、半透明片'),
    ('widget', '小工具', '一格一格的圓角方塊'),
    ('today', '今天清單', '白底細線，沒有卡片'),
]
SKIN_CODES = frozenset(code for code, _name, _hint in SKINS)

# 套皮膚的網址：/construction 底下全部（別的模組掛在這底下的手機頁也算：行事曆、公文、儀表板、意見回饋、更新公告、水位）
SKIN_PATH_PREFIX = '/construction'
# 登入後的首頁：手機帳號（前台帳號、後台角色帳號）看到的是工程列表，套皮膚；其他內部帳號看到的是 Odoo 原生的卡片牆，
# 維持原版（controllers/portal.py 的 home 就是這樣分的，_page_in_scope 用同一個判斷）
SKIN_HOME_PATHS = frozenset({'/my', '/my/home'})
# 手機前台連得到的 Odoo 原生版面：帳號、連線及保安（含停用帳號失敗時重出的那一頁）
SKIN_NATIVE_PATHS = frozenset({'/my/account', '/my/security', '/my/deactivate_account'})
# 在 /construction 底下、但要維持原版的例外：
#   參觀帳號的專用頁——沒有主選單、換不了皮膚（它的白名單也打不到 /construction/skin）；原本選過皮膚的帳號被改成參觀帳號時，
#   不可以卡在換不回來的皮膚裡。
#   開場動畫的預覽頁——開場動畫六款都用原檔。
SKIN_EXCLUDED_PREFIXES = ('/construction/visit', '/construction/splash-preview')
# 網址最前面的語系（/zh_TW/…、/en/…、/sr@latin/…）
LANG_PREFIX = re.compile(r'^/[a-z]{2,3}(?:_[A-Za-z]{2,4})?(?:@[a-z]+)?(?=/|$)')


def bare_path(path):
    """去掉網址最前面的語系與結尾的斜線（/my 不是語系）。不是字串（沒有請求、測試的假請求）回 None。"""
    if not isinstance(path, str):
        return None
    if not (path == '/my' or path.startswith('/my/')):
        path = LANG_PREFIX.sub('', path, count=1)
    return path.rstrip('/') or '/'


def portal_path(path):
    """是不是手機前台這一帶的網址（不看例外、不看帳號）：/construction 底下、登入後的首頁、帳號與保安。"""
    path = bare_path(path)
    if path is None:
        return False
    return (path == SKIN_PATH_PREFIX or path.startswith(SKIN_PATH_PREFIX + '/')
            or path in SKIN_HOME_PATHS or path in SKIN_NATIVE_PATHS)


def skin_applies_to(path):
    """這個網址的頁面套不套皮膚（只看網址；/my 首頁還要看帳號，見 _page_in_scope）。path 可以帶語系前綴。"""
    path = bare_path(path)
    if path is None:
        return False
    if any(path == prefix or path.startswith(prefix + '/') for prefix in SKIN_EXCLUDED_PREFIXES):
        return False
    return portal_path(path)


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
        """目前登入的人選的皮膚代號；沒登入、沒選過、那一款已經收掉 → False（原版）。

        一頁會問好幾次（<html> 一次、每次算樣板變數 cy_skin 一次），所以同一個請求只查一次資料庫。
        """
        user = self.env.user
        if not user or user._is_public():
            return False
        key = (self.env.cr.dbname, user.id)
        memo = getattr(request, '_cy_portal_skin', None) if request else None
        if isinstance(memo, tuple) and memo[0] == key:
            return memo[1]
        row = self.sudo().search([('user_id', '=', user.id)], limit=1)
        code = row.skin if row.skin in SKIN_CODES else False
        if request:
            request._cy_portal_skin = (key, code)
        return code

    @api.model
    def _page_in_scope(self):
        """這一頁是不是皮膚管得到的頁（不看這個人有沒有選、不查皮膚那張表）。"""
        path = getattr(request.httprequest, 'path', None) if request else None
        if not skin_applies_to(path):
            return False
        if bare_path(path) in SKIN_HOME_PATHS and not self.env.user._portal_uses_phone_home():
            return False   # 這個帳號的 /my 是 Odoo 原生的卡片牆，不是工程列表
        return True

    @api.model
    def _page_is_portal(self):
        """這一頁是不是手機前台這一帶的網址（參觀帳號的頁、開場動畫預覽也算）。這些頁的 <head> 會多一小段程式，
        在畫面畫出來之前就套上深色偏好（views/portal_skin_templates.xml）；別的前台網頁不放。"""
        return portal_path(getattr(request.httprequest, 'path', None) if request else None)

    @api.model
    def _page_refetchable(self):
        """這一頁可不可以讓前端用 GET 重新抓一次（寫在 <html data-skin-scope="1">）：皮膚管得到，而且本來就是 GET 來的。
        前端靠這個記號處理「按上一頁回來的舊畫面，皮膚還停在切換前那一款」（static/src/js/portal_v10.js keepSkinInStep）。
        表單送出（POST）後直接畫出來的頁不給記號：重新抓會變成別的頁（只收 POST 的網址，例 /my/deactivate_account，
        會變成錯誤頁），或把剛填的內容與錯誤訊息洗掉（例：/my/security 改密碼失敗）。這種頁的皮膚照套，
        只是按上一頁回來時可能是舊的那一款，下一次換頁就對了。"""
        method = getattr(request.httprequest, 'method', None) if request else None
        return method == 'GET' and self._page_in_scope()

    @api.model
    def _page_skin(self):
        """這一頁要套的皮膚代號（寫在 <html data-skin>）：皮膚管得到的頁才看這個人選了什麼，其他頁一律 False（原版）。"""
        return self._page_in_scope() and self._current()

    @api.model
    def _choose(self, code):
        """把目前登入的人的皮膚換成 code（空的＝回到原版）。不認得的代號回 False，什麼都不改。"""
        user = self.env.user
        if code is None or code is False:
            code = ''
        # 代號只收字串：網址打進來的可能是清單、數字、物件，一律當成不認得
        if not user or user._is_public() or not isinstance(code, str) or (code and code not in SKIN_CODES):
            return False
        Skin = self.sudo()
        row = Skin.search([('user_id', '=', user.id)], limit=1)
        if not code:
            row.unlink()
        elif row:
            row.skin = code
        else:
            Skin.create({'user_id': user.id, 'skin': code})
        if request:
            request._cy_portal_skin = None  # 同一個請求後面再問，要拿到剛改的
        return True
