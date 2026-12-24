# -*- coding: utf-8 -*-
"""前台樣板多一個變數 cy_skin＝這一頁套的皮膚代號（原版是 False）。跟 <html data-skin> 同一個來源（_page_skin），
所以「有多包一層 span」一定等於「這一頁有皮膚樣式」：不套皮膚的網址、沒有請求的地方（排程寄信）都不包。

用在「夾在句子裡的表情符號」：有選皮膚才多包一層 <span data-ic>，讓樣式換成線條圖示；
原版不包，畫面才會跟加皮膚之前一個像素都不差（多一層 span，後面的字會位移不到一像素）。
寫法見 views/ 裡的 t-if="cy_skin"。

用 lazy：樣板真的用到 cy_skin 才去查。換版時「程式先到、資料庫還沒 -u」的那段時間，資料庫裡還是舊樣板
（沒有任何一處用到 cy_skin）、皮膚那張表也還沒建，這裡就完全不會碰資料庫；直接查的話全站前台都會 500。
"""
from odoo import models
from odoo.tools import lazy


class IrQweb(models.AbstractModel):
    _inherit = 'ir.qweb'

    def _prepare_frontend_environment(self, values):
        irQweb = super()._prepare_frontend_environment(values)
        values['cy_skin'] = lazy(lambda: irQweb.env['construction.portal.skin']._page_skin())
        return irQweb
