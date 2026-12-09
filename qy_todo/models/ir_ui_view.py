# -*- coding: utf-8 -*-
from odoo import api, fields, models

# 「活動」檢視：日曆右上角切換鈕多出來的一種畫面（時鐘圖示），列出指派給自己的全部活動。
# 會議（calendar.event）不是活動型模型，用不了核心的 activity 檢視，所以自己註冊一種。
# 註冊方式照社群版 web_hierarchy（models/ir_ui_view.py、ir_actions.py）；
# 畫面在 static/src/activities_view/。
ACTIVITIES_VIEW_TYPE = 'qy_activities'
ACTIVITIES_VIEW_LABEL = '活動'
ACTIVITIES_VIEW_ICON = 'fa fa-clock-o'
FORM_VIEW_TYPE = 'form'
VIEW_MODE_SEPARATOR = ','

# 主選單的「行事曆」開的原生動作：原本叫 Meetings／會議
CALENDAR_ACTION_XMLID = 'calendar.action_calendar_event'
CALENDAR_ACTION_NAME = '行事曆'
CALENDAR_ACTION_ORIGINAL_NAME = 'Meetings'
CALENDAR_MODULE = 'calendar'
SOURCE_LANG = 'en_US'


class View(models.Model):
    _inherit = 'ir.ui.view'

    type = fields.Selection(selection_add=[(ACTIVITIES_VIEW_TYPE, ACTIVITIES_VIEW_LABEL)])

    def _get_view_info(self):
        return {ACTIVITIES_VIEW_TYPE: {'icon': ACTIVITIES_VIEW_ICON}} | super()._get_view_info()


class ActWindowView(models.Model):
    _inherit = 'ir.actions.act_window.view'

    view_mode = fields.Selection(
        selection_add=[(ACTIVITIES_VIEW_TYPE, ACTIVITIES_VIEW_LABEL)],
        ondelete={ACTIVITIES_VIEW_TYPE: 'cascade'})


class ActWindow(models.Model):
    _inherit = 'ir.actions.act_window'

    def _qy_todo_add_activities_view(self):
        """把「活動」檢視加進這些動作的切換鈕（排在表單前面，也就是清單類畫面的最後一個）。

        給資料檔用 <function> 呼叫：別的模組的日曆要有「活動」時，對它的動作呼叫一次，
        並替那個模型建一筆 arch 是 <qy_activities/> 的檢視（見 data/calendar_action.xml）。
        """
        for action in self:
            modes = action.view_mode.split(VIEW_MODE_SEPARATOR)
            if ACTIVITIES_VIEW_TYPE in modes:
                continue
            position = modes.index(FORM_VIEW_TYPE) if FORM_VIEW_TYPE in modes else len(modes)
            modes.insert(position, ACTIVITIES_VIEW_TYPE)
            action.view_mode = VIEW_MODE_SEPARATOR.join(modes)

    def _qy_todo_remove_activities_view(self):
        """解除安裝時還原：把「活動」檢視從這些動作拿掉（留著會讓畫面找不到這種檢視）"""
        for action in self:
            modes = action.view_mode.split(VIEW_MODE_SEPARATOR)
            if ACTIVITIES_VIEW_TYPE not in modes:
                continue
            action.view_mode = VIEW_MODE_SEPARATOR.join(mode for mode in modes if mode != ACTIVITIES_VIEW_TYPE)

    @api.model
    def _qy_todo_setup_calendar_action(self):
        """原生日曆的動作：抬頭改成「行事曆」、切換鈕加「活動」。

        名稱每一種已安裝的語言都要寫：原生的中文翻譯是「會議」，只改原文，中文介面還是顯示會議。
        """
        action = self.env.ref(CALENDAR_ACTION_XMLID, raise_if_not_found=False)
        if not action:
            return
        action._qy_todo_add_activities_view()
        for lang_code, _lang_name in self.env['res.lang'].get_installed():
            action.with_context(lang=lang_code).name = CALENDAR_ACTION_NAME

    @api.model
    def _qy_todo_restore_calendar_actions(self):
        """解除安裝本模組時：所有動作拿掉「活動」檢視，原生日曆的動作名稱還原成原廠的"""
        self.search([('view_mode', 'like', ACTIVITIES_VIEW_TYPE)])._qy_todo_remove_activities_view()
        action = self.env.ref(CALENDAR_ACTION_XMLID, raise_if_not_found=False)
        if not action:
            return
        installed = [code for code, _name in self.env['res.lang'].get_installed()]
        for lang_code in installed:
            action.with_context(lang=lang_code).name = CALENDAR_ACTION_ORIGINAL_NAME
        translated = [code for code in installed if code != SOURCE_LANG]
        if translated:
            self.env['ir.module.module']._load_module_terms([CALENDAR_MODULE], translated, overwrite=True)
