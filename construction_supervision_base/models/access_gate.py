# -*- coding: utf-8 -*-
"""權限開關表的把關點（後台）。表與查表在 access_switch.py。

* 增／改／刪：覆寫 base._check_access——核心的 create、write、unlink、has_access（畫面上的新增、編輯、刪除按鈕）
  都經過它。sudo 的內部動作核心不會呼叫它（和既有範圍規則同一個邊界）。
  **例外：從別的功能的入口進來、順帶寫到的不擋**（例：自主檢查不合格自動開缺失單、日誌存檔更新進度）——開關管的是
  「直接在那個功能的畫面上做」。入口功能由請求入口記在 request 上（不放 context：context 是呼叫的人自己能帶的）；
  沒有記號的（排程、伺服器動作、沒登記的自訂路由、匯入精靈這類不屬於任何功能的模型）一律照表擋。
* 查：不在 ORM 讀取層擋。讀取層一拒，別的功能的畫面（關聯欄位、計算欄位）會跟著壞；
  「查」關掉＝選單消失（下面的 ir.ui.menu）＋直接打這個模型的請求被拒（enter_rpc）＋不能匯出、不能印報表。
  別的功能的畫面順帶顯示的資料仍看得到。
* 審：在請求入口把關（enter_rpc）。
* 請求入口：enter_rpc 由 construction_company_dashboard/controllers/method_gate.py 既有的三條入口呼叫
  （web call_kw／call_button、XML-RPC、JSON-RPC）。沒裝那個模組的庫，「查」只有選單消失、「審」不生效。
"""
import functools
from collections import defaultdict

from odoo import api, models, tools
from odoo.http import request

from . import access_features as af
from .access_switch import ACCESS_QUERY_METHODS, ORM_WRITE_OPERATIONS

SWITCH_MODEL = 'construction.access.switch'
ENTRY_ATTR = 'access_switch_entry'      # request 上記「這次請求從哪個功能的入口進來」的屬性名


def entry_feature():
    """這次請求從哪個功能的入口進來（enter_rpc 記的）；不在請求裡、入口沒記回 None，入口不屬於任何功能回空字串。"""
    try:
        value = getattr(request, ENTRY_ATTR, None) if request else None
    except RuntimeError:
        return None
    # 只認我們自己記的值（字串）：測試用的假 request（MockRequest 是 Mock）讀任何屬性都會回一個真值的替身，
    # 不擋掉的話「沒記入口」會被當成「從別的功能進來」而放寬
    return value if isinstance(value, str) else None


PHONE_ATTR = 'access_switch_phone'      # request 上記「這次請求對到手機路由總表的哪一格」：(功能 key, 動作)


def mark_phone(feature_key, op):
    """手機路由入口（construction_portal ir.http._pre_dispatch）：記下這條路由登記的那一格。

    同時記成 ORM 把關的入口：從手機進來的寫入歸手機那一格管，不再被後台同一種資料的格子擋（後台、手機分開勾）。
    """
    setattr(request, PHONE_ATTR, (feature_key, op))
    setattr(request, ENTRY_ATTR, feature_key)


def phone_cell():
    """這次請求登記的手機那一格 (功能 key, 動作)；不在請求裡、路由沒登記回 None。"""
    try:
        value = getattr(request, PHONE_ATTR, None) if request else None
    except RuntimeError:
        return None
    return value if isinstance(value, tuple) else None      # 只認我們自己記的值，理由同 entry_feature


def entry_denied(env, model_name, method, args=None, kwargs=None):
    """env.user 從外部呼叫 model_name.method 會不會被開關表擋：擋回 (功能 key, 動作)，放行回 None。只判定、不記入口。"""
    if env.su or SWITCH_MODEL not in env.registry or not isinstance(model_name, str) or not isinstance(method, str):
        return None
    return env[SWITCH_MODEL]._entry_verdict(model_name, method, args, kwargs)


def mark_entry(env, model_name, method):
    """在 request 上記下入口功能（只問畫面、問准不准的方法不記）。"""
    if method in ACCESS_QUERY_METHODS or SWITCH_MODEL not in env.registry:
        return
    try:
        if request:
            setattr(request, ENTRY_ATTR, env[SWITCH_MODEL]._entry_features().get(model_name) or '')
    except RuntimeError:
        pass


def enter_rpc(env, model_name, method, args=None, kwargs=None):
    """請求入口：被開關表擋 → AccessError；放行 → 記下入口功能。"""
    verdict = entry_denied(env, model_name, method, args, kwargs)
    if verdict:
        raise env[SWITCH_MODEL]._deny_error(verdict[0], verdict[1], model_name)
    mark_entry(env, model_name, method)


class Base(models.AbstractModel):
    _inherit = 'base'

    def _check_access(self, operation):
        result = super()._check_access(operation)
        if result is not None or self.env.su:
            return result       # 核心已經拒了，或系統內部動作：不加東西
        if operation not in ORM_WRITE_OPERATIONS or SWITCH_MODEL not in self.env.registry:
            return result
        Switch = self.env[SWITCH_MODEL]
        denied = Switch._denied_ops(self.env.uid)
        if not denied:
            return result       # 最常見：這個帳號沒有任何一格被關（只多一次快取查詢）
        feature = Switch._model_features().get(self._name)
        if feature is None or (feature, Switch._table_op(self._name, operation)) not in denied:
            return result
        op = Switch._table_op(self._name, operation)
        entered = entry_feature()
        if entered and entered != feature:
            return result       # 從別的功能的畫面順帶寫到的：不擋（見檔頭）
        return self, functools.partial(Switch._deny_error, feature, op, self._name)

    def export_data(self, fields_to_export):
        # 匯出：「查」關掉的功能不能匯出（核心的匯出路由直接呼叫這裡，不經過 enter_rpc）
        if not self.env.su and SWITCH_MODEL in self.env.registry:
            Switch = self.env[SWITCH_MODEL]
            feature = Switch._model_features().get(self._name)
            if feature and Switch._user_denied(feature, af.OP_READ):
                raise Switch._deny_error(feature, af.OP_READ, self._name)
        return super().export_data(fields_to_export)


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _get_rendering_context(self, report, docids, data):
        # 報表（PDF／HTML／文字都經過這裡）：「查」關掉的功能不能印
        if not self.env.su and SWITCH_MODEL in self.env.registry:
            Switch = self.env[SWITCH_MODEL]
            feature = Switch._entry_features().get(report.model)
            if feature and Switch._user_denied(feature, af.OP_READ):
                raise Switch._deny_error(feature, af.OP_READ, report.model)
        return super()._get_rendering_context(report, docids, data)


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    @tools.ormcache()
    def _access_menu_tree(self):
        """整棵選單與功能的對照（整個 registry 一份）：({選單 id: 功能 key}, {選單 id: 上層 id}, 有動作的選單 id)。

        選單歸哪個功能：動作是視窗動作、而且它的模型歸某個功能；另外功能清單明列的選單（儀表板、下載中心）連同底下的子選單。
        """
        Menu = self.sudo().with_context(**{'ir.ui.menu.full_list': True, 'active_test': False})
        model_features = self.env[SWITCH_MODEL]._model_features()
        feature_of, parent, with_action = {}, {}, set()
        menus = Menu.search([])
        window_ids = [menu.action.id for menu in menus if menu.action and menu.action._name == 'ir.actions.act_window']
        # 動作已經不存在的選單核心當成資料夾（_visible_menu_ids 的 action.exists()）；這裡一次查完
        res_model_of = {action.id: action.res_model
                        for action in self.env['ir.actions.act_window'].sudo().browse(window_ids).exists()}
        for menu in menus:
            parent[menu.id] = menu.parent_id.id
            action = menu.action
            if not action:
                continue
            if action._name != 'ir.actions.act_window':
                with_action.add(menu.id)
            elif action.id in res_model_of:
                with_action.add(menu.id)
                feature = model_features.get(res_model_of[action.id])
                if feature:
                    feature_of[menu.id] = feature
        for feature in af.FEATURES:
            for xmlid in feature.menus:
                menu = self.env.ref(xmlid, raise_if_not_found=False)
                if menu:
                    for child_id in Menu.search([('id', 'child_of', menu.id)]).ids:
                        feature_of[child_id] = feature.key
        return feature_of, parent, frozenset(with_action)

    @api.model
    def _visible_menu_ids(self, debug=False):
        # 核心的選單快取只認群組、不認個人（ormcache 的鍵是群組集合）；這個覆寫每次呼叫都會跑，逐人扣在這裡做
        visible = super()._visible_menu_ids(debug)
        if SWITCH_MODEL not in self.env.registry:
            return visible
        hidden = {feature for feature, op in self.env[SWITCH_MODEL]._denied_ops(self.env.uid) if op == af.OP_READ}
        if not hidden:
            return visible
        feature_of, parent, with_action = self._access_menu_tree()
        keep = {menu_id for menu_id in visible if feature_of.get(menu_id) not in hidden}
        # 只剩空殼的資料夾（沒有動作、底下也沒有看得到的子選單）一併拿掉
        children = defaultdict(set)
        for menu_id in keep:
            children[parent.get(menu_id)].add(menu_id)
        emptied = [menu_id for menu_id in keep if menu_id not in with_action and not children[menu_id]]
        while emptied:
            menu_id = emptied.pop()
            keep.discard(menu_id)
            up = parent.get(menu_id)
            children[up].discard(menu_id)
            if up in keep and up not in with_action and not children[up]:
                emptied.append(up)
        return type(visible)(keep)
