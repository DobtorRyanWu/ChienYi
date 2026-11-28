# -*- coding: utf-8 -*-
"""後台角色帳號看不到「按了會被擋」的按鈕（使用者 2026-11-28 定，A1 的保守預設「看得到、按了才擋」改掉）。

做法：角色帳號取畫面（get_view）時，把 `type="object"` 的按鈕裡、方法閘門會擋的（method_gate.gate_verdict 回非空）
拿掉；另外拿掉核心的封存／取消封存（角色帳號沒有寫入權，按了一定失敗）。判斷直接呼叫閘門本身，不另寫一套名單：
跳清單的按鈕（ROLE_NAV_METHODS）、下載與匯出（ROLE_DOWNLOAD_METHODS）照常顯示。

為什麼在 get_view 而不是 _get_view：核心的畫面快取（_get_view_cache）不分帳號與群組，依權限刪節點本來就在快取之後的
get_view 做（ir_ui_view.py 的 get_view → _postprocess_access_rights）；這裡跟在它後面，不會汙染別的帳號拿到的畫面。

這只是畫面：真正的防線照舊是方法閘門（controllers/method_gate.py）與拒寫規則（rule_scope）。
`type="action"` 的按鈕（開精靈）不在這裡處理：精靈建不起來由 rule_scope 的暫存模型規則擋。
"""
from lxml import etree

from odoo import api, models

from .method_gate import gate_verdict

# 核心實作、會寫入的按鈕名稱：閘門不擋（不是自訂實作），但角色帳號沒有寫入權，按了一定失敗
CORE_WRITE_BUTTONS = frozenset({'action_archive', 'action_unarchive', 'toggle_active'})
OBJECT_BUTTON_XPATH = "//*[(self::button or self::a) and @type='object' and @name]"


def _button_model(env, root_model, node):
    """按鈕屬於哪個模型：一路往上找包住它的關聯欄位（表單裡內嵌的明細清單），依欄位的 comodel 往下走。"""
    fields_path = [anc.get('name') for anc in node.iterancestors('field') if anc.get('name')]
    model = root_model
    for name in reversed(fields_path):
        field = env[model]._fields.get(name) if model in env else None
        if field is None or not field.relational:
            return None
        model = field.comodel_name
    return model


def drop_blocked_buttons(env, root_model, root):
    """從畫面樹拿掉這個帳號按了會被擋的按鈕；回傳拿掉了幾顆。"""
    removed = 0
    for node in root.xpath(OBJECT_BUTTON_XPATH):
        model = _button_model(env, root_model, node)
        method = node.get('name')
        if model is None:
            continue        # 認不出模型就不動（寧可多顯示，按了照樣被閘門擋）
        if method not in CORE_WRITE_BUTTONS and not gate_verdict(env, model, method):
            continue
        parent = node.getparent()
        if parent is None:
            continue
        # 保留按鈕後面的文字（tail），接到前一個兄弟或父節點上
        if node.tail:
            previous = node.getprevious()
            if previous is not None:
                previous.tail = (previous.tail or '') + node.tail
            else:
                parent.text = (parent.text or '') + node.tail
        parent.remove(node)
        removed += 1
    return removed


class Base(models.AbstractModel):
    _inherit = 'base'

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        result = super().get_view(view_id, view_type, **options)
        if self.env.su or not self.env.user._is_role_account():
            return result
        root = etree.fromstring(result['arch'])
        if drop_blocked_buttons(self.env, self._name, root):
            result['arch'] = etree.tostring(root, encoding='unicode')
        return result
