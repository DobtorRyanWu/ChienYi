# -*- coding: utf-8 -*-
"""權限開關表測試共用的小工具（不是測試檔）。"""
from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_supervision_base.models.access_switch import PERM_FIELDS

SWITCH = 'construction.access.switch'


def close_partner_defaults(env):
    """把使用者 2026-12-10 決定替後台老闆、主管（別家公司的人）開的格子先關掉（af.OPEN_TO_ALL「大家都要能增刪改查」、
    af.READ_OPEN_TO_ALL「水位大家都可以查」；2026-12-11 af.ROLE_SEED_OPS「工項」的增改）。給驗「原本白名單那一層」沒變的舊測試用；開了之後的範圍見 test_partner_switch。"""
    keys = af.OPEN_TO_ALL | af.READ_OPEN_TO_ALL
    rows = env[SWITCH].search([('tier', 'in', [af.TIER_BOSS, af.TIER_MANAGER])])
    rows.filtered(lambda row: row.feature in keys).write({field: False for field in PERM_FIELDS.values()})
    # 2026-12-11「工項」起始值多開的增、改（af.ROLE_SEED_OPS）也收回，只留原本的「查」
    rows.filtered(lambda row: row.feature in af.ROLE_SEED_OPS).write(
        {field: False for op, field in PERM_FIELDS.items() if op != af.OP_READ})
