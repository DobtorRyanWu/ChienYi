# -*- coding: utf-8 -*-
import logging

from . import models
from . import wizard

_logger = logging.getLogger(__name__)


def _qy_todo_post_init(env):
    """新裝時：資料庫裡已經有的原生待辦事項（個人便條）一樣搬成待辦（升級走 migrations/18.0.1.4.0）"""
    tasks, todos, reminders = env['mail.activity']._qy_todo_import_native_todos()
    _logger.info('qy_todo 安裝：原生待辦事項 %s 筆搬成待辦（新建 %s 筆、上面的提醒搬過去 %s 筆），原本的已封存',
                 tasks, todos, reminders)


def _qy_todo_uninstall(env):
    """解除安裝時：把原生日曆動作的名稱與切換鈕還原（本模組改過它，見 data/calendar_action.xml）"""
    env['ir.actions.act_window']._qy_todo_restore_calendar_actions()
