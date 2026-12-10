# -*- coding: utf-8 -*-
"""手機（前台）路由的統一入口：照權限開關表放行或拒絕。權限開關表段 2（2026-12-10）。

掛在 ir.http._pre_dispatch——每個對到路由的請求在進 controller 之前都會經過（寫法同 construction_office
models/ir_http.py 的參觀帳號白名單）。只管路由總表（controllers/access_map.py）上登記到某一格的路由：

1. 把這一格記在 request 上（access_gate.mark_phone）：controller 的守衛看它；ORM 那一層也把它當入口——從手機進來的
   寫入歸手機那一格管，不再被後台同一種資料的格子擋。
2. 受表管的帳號（res.users._phone_column 有值）：那一格沒開 → 拒絕（AccessError，一般頁面是 403 頁）。
   不受表管的帳號（管理員、控台讀取、舊的營造廠主管…）這裡不擋，照路由裡原本的守衛（寫死的舊規則）。
沒登入的請求、沒登記的路由完全不受影響。
"""
from odoo import models
from odoo.http import request

from odoo.addons.construction_supervision_base.models.access_gate import SWITCH_MODEL, mark_phone

from ..controllers import access_map      # 只放資料與純函式；controllers 套件裡沒有人回頭匯入本檔（避免循環匯入）


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _pre_dispatch(cls, rule, args):
        super()._pre_dispatch(rule, args)
        cls._phone_access_gate(rule.rule)

    @classmethod
    def _phone_access_gate(cls, rule_path):
        """rule_path＝對到的路由的網址樣式。測試直接呼叫 controller 時也用這個函式模擬入口。"""
        cell = access_map.cell_for(rule_path)
        if not cell or not request.env.uid or SWITCH_MODEL not in request.env.registry:
            return
        mark_phone(*cell)
        if access_map.phone_cell_allowed(request.env, cell) is False:
            feature, op = cell
            raise request.env[SWITCH_MODEL]._deny_error(feature, op[0] if isinstance(op, tuple) else op)
