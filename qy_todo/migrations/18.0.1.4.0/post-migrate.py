# -*- coding: utf-8 -*-
"""1.4.0：拿掉「個人便條」選單，原生待辦事項併進待辦。

沒做完的原生待辦事項各建一筆獨立待辦給負責人，原本那筆封存（做法見
models/mail_activity.py 的 _qy_todo_import_native_todos）。新裝的模組走 __init__.py 的 post_init_hook。
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    tasks, todos, reminders = env['mail.activity']._qy_todo_import_native_todos()
    _logger.info('qy_todo 1.4.0：原生待辦事項 %s 筆搬成待辦（新建 %s 筆、上面的提醒搬過去 %s 筆），原本的已封存',
                 tasks, todos, reminders)
