# -*- coding: utf-8 -*-
"""權限開關表測試共用的小工具（不是測試檔）。"""
from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_supervision_base.models.access_switch import PERM_FIELDS

SWITCH = 'construction.access.switch'


def close_partner_defaults(env):
    """把使用者 2026-12-10 決定替後台老闆、主管（別家公司的人）開的格子先關掉（af.OPEN_TO_ALL「大家都要能增刪改查」、
    af.READ_OPEN_TO_ALL「水位大家都可以查」）。給驗「原本白名單那一層」沒變的舊測試用；開了之後的範圍見 test_partner_switch。"""
    keys = af.OPEN_TO_ALL | af.READ_OPEN_TO_ALL
    env[SWITCH].search([('tier', 'in', [af.TIER_BOSS, af.TIER_MANAGER]), ('feature', 'in', list(keys))]).write(
        {field: False for field in PERM_FIELDS.values()})
