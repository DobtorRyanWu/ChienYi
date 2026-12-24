# -*- coding: utf-8 -*-
"""1.10.4：排程「待辦：重算到期狀況與累計罰款」改名成「…累計違約金」（1.10.3 換了用詞）。

data/cron.xml 是 noupdate，升級不會改到已經建好的排程；使用者自己改過名稱的不動。
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

CRON_XMLID = 'qy_todo.ir_cron_qy_todo_refresh_due_state'
OLD_NAME = '待辦：重算到期狀況與累計罰款'
NEW_NAME = '待辦：重算到期狀況與累計違約金'


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref(CRON_XMLID, raise_if_not_found=False)
    if cron and cron.name == OLD_NAME:
        # 每個語言各存一份名稱：都改，介面換語言才不會又看到舊的
        for code, _label in env['res.lang'].get_installed():
            cron.with_context(lang=code).name = NEW_NAME
        _logger.info('qy_todo 1.10.4：排程已改名為「%s」', NEW_NAME)