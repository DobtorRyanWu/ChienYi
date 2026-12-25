# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).


def post_init_hook(env):
    """先替每家公司開好「未分類」，填表單新增時才有預設資料夾。"""
    for company in env['res.company'].search([]):
        company._qy_dms_get_inbox()
