# -*- coding: utf-8 -*-
# 這個模組沒有自己的 Python 模型：畫面在 static/src，資料檔 data/ 只把「活動」檢視加到工程行事曆的動作上

# 工程行事曆的動作（construction_office）
OFFICE_CALENDAR_ACTION_XMLID = 'construction_office.action_calendar_event'


def _qy_todo_office_uninstall(env):
    """解除安裝時：把加到工程行事曆動作上的「活動」檢視拿掉（data/office_calendar_action.xml 加的）"""
    action = env.ref(OFFICE_CALENDAR_ACTION_XMLID, raise_if_not_found=False)
    if action:
        action._qy_todo_remove_activities_view()
