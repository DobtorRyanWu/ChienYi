# -*- coding: utf-8 -*-
"""把原生「日曆」「待辦事項」兩個應用程式圖示收起來。

主選單改放我們自己的兩個圖示「行事曆」「待辦事項」（views/menus.xml；1.9.0 以前是一個「待辦與行事曆」）：
「行事曆」開的就是原生日曆的畫面，原生待辦事項（個人便條）1.4.0 起併進待辦。
只是不顯示：模組、資料、動作、網址都還在。

不直接改核心的選單資料（升級核心模組時會被還原），改在「看得到哪些選單」這一步拿掉；
解除安裝本模組就自動復原。
"""
from odoo import api, models

# 要收起來的根選單。沒安裝的模組查不到 xmlid，會自動略過
HIDDEN_ROOT_MENU_XMLIDS = (
    'calendar.mail_menu_calendar',      # 日曆
    'project_todo.menu_todo_todos',     # 待辦事項
)


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _qy_todo_hidden_root_ids(self):
        IrModelData = self.env['ir.model.data']
        menu_ids = (IrModelData._xmlid_to_res_id(xmlid, raise_if_not_found=False)
                    for xmlid in HIDDEN_ROOT_MENU_XMLIDS)
        return {menu_id for menu_id in menu_ids if menu_id}

    @api.model
    def _visible_menu_ids(self, debug=False):
        return super()._visible_menu_ids(debug) - self._qy_todo_hidden_root_ids()
