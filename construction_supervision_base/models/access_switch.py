# -*- coding: utf-8 -*-
"""權限開關表：等級 × 功能 的開關，加上個人例外（2026-12-10 使用者定案）。

* 表的列（功能）、欄（等級）、起始值都在 access_features.py（純資料）。
* 這裡只做「扣除」：表上關掉的動作，從帳號原本的權限裡拿掉。沒有任何一格被關的帳號，行為與沒有這張表時相同。
* 誰在哪一欄：res.users._access_column()（全系統只有那一份）。管理員、控台讀取、參觀帳號不受表管。
* 只有工程管理者能讀寫這兩張表（ir.model.access.csv）；查表本身用 sudo，結果以帳號為鍵快取，
  表、例外一改就清快取（registry.clear_cache()；群組、主要公司變動時核心自己會清）。
"""
import logging

from odoo import _, api, fields, models, tools
from odoo.exceptions import AccessError, UserError, ValidationError

from . import access_features as af

_logger = logging.getLogger(__name__)

PERM_FIELDS = {
    af.OP_READ: 'perm_read', af.OP_CREATE: 'perm_create', af.OP_WRITE: 'perm_write',
    af.OP_UNLINK: 'perm_unlink', af.OP_APPROVE: 'perm_approve',
}
# ORM 的動作名稱 → 表上的動作（read 不在內：「查」在入口把關，見 access_gate.py 檔頭）
ORM_WRITE_OPERATIONS = {'create': af.OP_CREATE, 'write': af.OP_WRITE, 'unlink': af.OP_UNLINK}
OVERRIDE_DENY, OVERRIDE_ALLOW = 'deny', 'allow'
MANAGER_GROUP_XMLID = 'construction_supervision_base.group_engineering_manager'
LOG_MARK = 'ACCESS_SWITCH'

# ── 請求入口（access_gate.enter_rpc）用的常數 ──────────────────────────────
# 「查」關掉後仍放行的方法：只回名稱或只回准不准（別的功能表單上的下拉選單要用）
# get_views／get_view 只回畫面定義、不回資料：別的功能的表單要靠它畫出這個模型的明細表格（審查 r8）
READ_OFF_ALLOWED_METHODS = frozenset({
    'name_search', 'fields_get', 'get_views', 'get_view',
    'has_access', 'check_access', 'check_access_rights', 'check_access_rule'})
# 只問畫面定義、問准不准的方法：不算「從這個功能進來做事」，不記入口（畫面上的按鈕才會照表隱藏）
ACCESS_QUERY_METHODS = frozenset({
    'get_views', 'get_view', 'fields_get', 'has_access', 'check_access', 'check_access_rights', 'check_access_rule'})
# 帶寫入值的入口方法：值在第幾個位置參數／哪個具名參數
VALS_POSITION = {'create': 0, 'write': 1, 'web_save': 1, 'copy': 1}
VALS_KWARG = {'create': 'vals_list', 'write': 'vals', 'web_save': 'vals', 'copy': 'default'}
IDS_METHODS = frozenset({'write', 'web_save'})      # 第一個位置參數是既有紀錄的 id
APPROVAL_STATE_FIELD = 'state'                      # 有審核方法的模型，直接改這個欄位也算「審」
# 匯入：直接對模型呼叫 load，或經匯入精靈 base_import.import 的 execute_import（審查 #1：匯入檔帶狀態欄也能改審核狀態）
LOAD_METHOD = 'load'
IMPORT_WIZARD_MODEL, IMPORT_WIZARD_METHOD = 'base_import.import', 'execute_import'
CONTEXT_DEFAULT_PREFIX = 'default_'                 # context 的 default_<欄位>：新增時會被當成寫入值（審查 #2）
# 不會寫資料的方法：context 的 default_* 對它們沒有作用，不必檢查（避免動作的 context 帶了預設值就連清單都讀不了）
NON_WRITING_METHODS = READ_OFF_ALLOWED_METHODS | frozenset({
    'read', 'search', 'search_read', 'search_count', 'read_group', 'web_search_read', 'web_read', 'web_read_group',
    'read_progress_bar', 'search_panel_select_range', 'search_panel_select_multi_range', 'onchange', 'default_get'})
# x2many 指令 → 對明細模型做的 ORM 動作（odoo.fields.Command；one2many 的 3／5／6 會刪列或把列拿掉，一律當刪）
COMMAND_OPERATIONS = {
    ('one2many', 0): 'create', ('one2many', 1): 'write', ('one2many', 2): 'unlink',
    ('one2many', 3): 'unlink', ('one2many', 5): 'unlink', ('one2many', 6): 'unlink',
    ('many2many', 0): 'create', ('many2many', 1): 'write', ('many2many', 2): 'unlink',
}
NESTED_DEPTH_LIMIT = 4                              # 巢狀指令最多往下看幾層（明細的明細…）


def entry_vals(method, args, kwargs):
    """入口方法帶進來的寫入值（dict 的串列）；不是帶值的方法、形狀不對回空串列。"""
    position = VALS_POSITION.get(method)
    if position is None:
        return []
    args = args if isinstance(args, (list, tuple)) else ()
    kwargs = kwargs if isinstance(kwargs, dict) else {}
    raw = args[position] if len(args) > position else kwargs.get(VALS_KWARG[method])
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, (list, tuple)):
        return [vals for vals in raw if isinstance(vals, dict)]
    return []


def context_defaults(kwargs):
    """呼叫端在 context 帶的 default_<欄位>（新增紀錄時 ORM 會當成寫入值）：{欄位: 值}。"""
    context = kwargs.get('context') if isinstance(kwargs, dict) else None
    if not isinstance(context, dict):
        return {}
    return {key[len(CONTEXT_DEFAULT_PREFIX):]: value for key, value in context.items()
            if isinstance(key, str) and key.startswith(CONTEXT_DEFAULT_PREFIX)}


def import_field_names(args, kwargs, position):
    """匯入的欄位清單（load 的第 1 個、execute_import 的第 2 個參數）裡每一欄的第一段欄位名。"""
    args = args if isinstance(args, (list, tuple)) else ()
    kwargs = kwargs if isinstance(kwargs, dict) else {}
    raw = args[position] if len(args) > position else kwargs.get('fields')
    if not isinstance(raw, (list, tuple)):
        return set()
    return {name.split('/')[0].split(':')[0] for name in raw if isinstance(name, str)}


def entry_ids(method, args):
    """入口方法指定的既有紀錄 id（只有 write、web_save）；沒有回空串列。"""
    if method not in IDS_METHODS or not isinstance(args, (list, tuple)) or not args:
        return []
    raw = args[0] if isinstance(args[0], (list, tuple)) else [args[0]]
    return [value for value in raw if isinstance(value, int) and not isinstance(value, bool)]

SIDE_SELECTION = [
    (af.SIDE_SHARED, '不分方別'), (af.SIDE_SUPERVISION, '監造方'), (af.SIDE_CONTRACTOR, '營造方'),
]
TIER_SELECTION = [(tier, af.TIER_LABELS[tier]) for tier in af.TIERS]
OP_SELECTION = [(op, af.OP_LABELS[op]) for op in af.OPS]


def column_side(side, tier):
    """表上存哪一個方別：代操作員不分頁，一律存「不分方別」。"""
    return af.SIDE_SHARED if tier == af.TIER_OPERATOR else side


class ConstructionAccessSwitch(models.Model):
    _name = 'construction.access.switch'
    _description = '權限開關表（等級 × 功能）'
    _order = 'side, tier, feature'

    side = fields.Selection(SIDE_SELECTION, string='方別', required=True)
    tier = fields.Selection(TIER_SELECTION, string='等級', required=True)
    feature = fields.Char(string='功能代號', required=True)
    perm_read = fields.Boolean(string='查', default=True)
    perm_create = fields.Boolean(string='增', default=True)
    perm_write = fields.Boolean(string='改', default=True)
    perm_unlink = fields.Boolean(string='刪', default=True)
    perm_approve = fields.Boolean(string='審', default=True)

    _sql_constraints = [
        ('uniq_cell', 'unique(side, tier, feature)', '同一頁、同一個等級、同一個功能只能有一列。'),
    ]

    @api.constrains('side', 'tier', 'feature')
    def _check_cell(self):
        for row in self:
            if row.feature not in af.FEATURE_BY_KEY:
                raise ValidationError(_('沒有這個功能代號：%s', row.feature))
            if (row.side == af.SIDE_SHARED) != (row.tier == af.TIER_OPERATOR):
                raise ValidationError(_('只有代操作員那一欄不分方別。'))

    # ── 寫入後清快取 ────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        self._switch_changed()
        return rows

    def write(self, vals):
        result = super().write(vals)
        self._switch_changed()
        return result

    def unlink(self):
        result = super().unlink()
        self._switch_changed()
        return result

    @api.model
    def _switch_changed(self):
        """表或個人例外改了：清快取（查表結果、範圍規則都快取著），再讓存取權跟上（段 3：別家公司的人在表上開了
        增改刪，群組的存取權要跟著有；construction_company_dashboard 覆寫 _access_switch_sync，這裡沒裝它就什麼都不做）。"""
        self.env.registry.clear_cache()
        self.env['ir.model.access'].sudo()._access_switch_sync()

    # ── 起始值 ──────────────────────────────────────────────────────
    @api.model
    def _seed_missing(self):
        """補上還沒有的格子（起始值＝access_features.seed_ops）；已經有的一律不動（手動改過的不會被蓋掉）。

        安裝、升級本模組時由 data/access_switch_data.xml 呼叫；可重跑。回傳新建的列。
        """
        rows = self.sudo().search([])
        # 功能清單上已經沒有的列（改名、拆列）：留著沒有作用，刪掉免得畫面與查表各看各的
        rows.filtered(lambda row: row.feature not in af.FEATURE_BY_KEY).unlink()
        existing = {(row.side, row.tier, row.feature) for row in rows.exists()}
        vals_list = []
        for feature in af.FEATURES:
            for tier in af.TIERS:
                for side in af.SIDES:
                    stored_side = column_side(side, tier)
                    key = (stored_side, tier, feature.key)
                    if key in existing:
                        continue
                    seed = af.seed_ops(side, tier, feature)
                    if seed is None:
                        continue  # 這個等級沒有這個入口：不建列
                    existing.add(key)
                    vals = {'side': stored_side, 'tier': tier, 'feature': feature.key}
                    vals.update({field: op in seed for op, field in PERM_FIELDS.items() if op in feature.ops})
                    vals_list.append(vals)
        return self.sudo().create(vals_list) if vals_list else self.browse()

    # ── 查表 ────────────────────────────────────────────────────────
    @api.model
    @tools.ormcache()
    def _model_features(self):
        """{模型名: 功能 key}：開關表管得到的後台模型（抽象、暫存模型不算）。"""
        pairs = [(name, getattr(cls, '_original_module', None) or cls._module)
                 for name, cls in self.env.registry.items() if not cls._abstract and not cls._transient]
        return af.build_model_map(pairs)

    @api.model
    @tools.ormcache()
    def _entry_features(self):
        """{模型名: 功能 key}：請求入口用，暫存模型（精靈）也算——精靈放在哪個功能的模組，從它進來就算從那個功能進來。"""
        pairs = [(name, getattr(cls, '_original_module', None) or cls._module)
                 for name, cls in self.env.registry.items() if not cls._abstract]
        return af.build_model_map(pairs)

    @api.model
    @tools.ormcache()
    def _child_models(self):
        """明細列模型（frozenset）：有「連動刪除」的多對一指到同功能的另一個模型（主檔刪掉它就跟著刪）。

        不看必填：施工日誌的明細列（daily.log.line.sheet_id）就沒設必填。2026-12-10 在開發站量過，
        必填的 64 個、沒設必填的只多 3 個（日誌明細、試驗警示、水位設備檢查），都是明細。

        明細列的增、改、刪都算該功能的「改」（不然關掉「增」就不能替既有的日誌加一列、關掉「刪」就不能拿掉一列）。
        """
        features = self._model_features()
        children = set()
        for name, feature in features.items():
            for field in self.env[name]._fields.values():
                if (field.type == 'many2one' and field.ondelete == 'cascade'
                        and field.comodel_name != name and features.get(field.comodel_name) == feature):
                    children.add(name)
                    break
        return frozenset(children)

    @api.model
    def _table_op(self, model_name, operation):
        """ORM 的 create／write／unlink 對應表上的哪個動作（明細列一律算「改」）；其他動作回 None。"""
        op = ORM_WRITE_OPERATIONS.get(operation)
        if op is not None and model_name in self._child_models():
            return af.OP_WRITE
        return op

    @api.model
    @tools.ormcache('uid')
    def _denied_ops(self, uid):
        """這個帳號被關掉的 (功能 key, 動作)（frozenset）。不受表管的帳號、沒有任何一格被關的帳號回空集合。

        只算已經接上把關的（access_features.WIRED）；「查」固定開的功能不會出現在結果裡。
        等級判不出來的例外不在這裡接：讓它丟出去（查表出錯一律當成拒絕）。
        """
        user = self.env['res.users'].sudo().browse(uid)
        if not user.exists():
            return frozenset()
        column = user._access_column()
        if column is None:
            return frozenset()
        side, tier = column
        denied = set()
        phone_governed = user._phone_column() is not None    # 手機不受表管的帳號：手機那幾列對他不算（照舊規則）
        backend_governed = not user.share                     # 前台帳號沒有後台：後台那幾列對他不算（段 3 起老闆主管欄接上）

        def governs(feature, op):
            return (feature is not None and (feature.surface, tier) in af.WIRED and op in feature.ops
                    and not (feature.read_locked and op == af.OP_READ)
                    and (feature.surface != af.SURFACE_PHONE or phone_governed)
                    and (feature.surface != af.SURFACE_BACKEND or backend_governed))

        rows = self.sudo().search([('side', '=', column_side(side, tier)), ('tier', '=', tier)])
        for row in rows:
            feature = af.FEATURE_BY_KEY.get(row.feature)
            for op, field in PERM_FIELDS.items():
                if governs(feature, op) and not row[field]:
                    denied.add((row.feature, op))
        for override in self.env['construction.access.override'].sudo().search([('user_id', '=', uid)]):
            feature = af.FEATURE_BY_KEY.get(override.feature)
            if not governs(feature, override.operation):
                continue
            key = (override.feature, override.operation)
            if override.mode == OVERRIDE_DENY:
                denied.add(key)
            else:
                denied.discard(key)
        # 固定規則（af.tier_cap：別家公司的人在後台、手機樣板庫的增改刪）：不管表與個人例外怎麼設都算關
        for feature in af.FEATURES:
            denied.update((feature.key, op) for op in set(feature.ops) - af.tier_cap(feature, tier)
                          if governs(feature, op))
        # 「查」關掉的功能，其餘動作一併視為關掉（看不到就不能做；表上沒有增改刪的唯讀功能也一樣）
        for feature_key in {key for key, op in denied if op == af.OP_READ}:
            denied.update((feature_key, op) for op in af.OPS)
        return frozenset(denied)

    # ── 手機（前台）──────────────────────────────────────────────────────
    @api.model
    @tools.ormcache('uid')
    def _phone_column(self, uid):
        """這個帳號的手機功能照表上哪一欄 (方別, 等級)；手機不受表管回 None（res.users._phone_column，這裡只是快取）。"""
        user = self.env['res.users'].sudo().browse(uid)
        return user._phone_column() if user.exists() else None

    @api.model
    def _phone_allowed(self, user, feature_key, op):
        """表上 user 能不能對手機功能 feature_key 做 op：True／False；這個帳號的手機不受表管（或那一欄還沒接上）回 None。

        功能代號、動作寫錯（清單上沒有）直接丟例外：那是程式寫錯，不能默默放行。
        """
        feature = af.FEATURE_BY_KEY[feature_key]
        if feature.surface != af.SURFACE_PHONE or op not in feature.ops:
            raise ValueError('手機功能「%s」沒有「%s」這個動作' % (feature_key, op))
        column = self._phone_column(user.id)
        if column is None or (af.SURFACE_PHONE, column[1]) not in af.WIRED:
            return None
        return (feature_key, op) not in self._denied_ops(user.id)

    # ── 請求入口（web call_kw／call_button、XML-RPC、JSON-RPC；由 access_gate.enter_rpc 呼叫）──────
    @api.model
    def _entry_verdict(self, model_name, method, args=None, kwargs=None):
        """目前登入者從外部呼叫 model_name.method 會不會被開關表擋：擋回 (功能 key, 動作)，放行回 None。

        * 查：功能的「查」關掉 → 這個模型（含同模組的精靈）只剩 READ_OFF_ALLOWED_METHODS。
        * 審：功能的「審」關掉 → 審核方法（access_features 各功能的 approve）、直接改審核狀態都擋。
        * 巢狀寫入：從這個模型的 x2many 指令去增改刪別的功能的列，照那個功能的開關。
        """
        denied = self._denied_ops(self.env.uid)
        if not denied or model_name not in self.env.registry:
            return None
        if model_name == IMPORT_WIZARD_MODEL and method == IMPORT_WIZARD_METHOD:
            return self._import_wizard_verdict(args, kwargs, denied)
        feature = self._entry_features().get(model_name)
        defaults = {} if method in NON_WRITING_METHODS else context_defaults(kwargs)
        if feature:
            if (feature, af.OP_READ) in denied and method not in READ_OFF_ALLOWED_METHODS:
                return (feature, af.OP_READ)
            if self._approval_denied(model_name, denied) and (
                    method in af.FEATURE_BY_KEY[feature].approve[model_name]
                    or self._changes_approval_state(model_name, method, args, kwargs)
                    or (method == LOAD_METHOD and APPROVAL_STATE_FIELD in import_field_names(args, kwargs, 0))
                    or self._state_differs(model_name, [], defaults)):
                return (feature, af.OP_APPROVE)
        # 巢狀寫入：寫入值裡的 x2many 指令，以及 context 的 default_<x2many>（新增時一樣會建出明細列）
        for vals in entry_vals(method, args, kwargs) + ([defaults] if defaults else []):
            hit = self._nested_verdict(model_name, vals, denied)
            if hit:
                return hit
        return None

    @api.model
    def _approval_denied(self, model_name, denied):
        """model_name 是有審核方法的模型，而且它那個功能的「審」被關掉。"""
        feature = self._model_features().get(model_name)
        return bool(feature and (feature, af.OP_APPROVE) in denied
                    and model_name in af.FEATURE_BY_KEY[feature].approve)

    @api.model
    def _import_wizard_verdict(self, args, kwargs, denied):
        """匯入精靈：目標模型的「審」被關時，匯入檔不能帶審核狀態欄（增、改由 ORM 層照表擋）。"""
        wizard_ids = [value for value in (args[0] if args and isinstance(args[0], (list, tuple)) else [])
                      if isinstance(value, int) and not isinstance(value, bool)]
        for wizard in self.env[IMPORT_WIZARD_MODEL].sudo().browse(wizard_ids).exists():
            target = wizard.res_model
            if target in self.env.registry and self._approval_denied(target, denied) \
                    and APPROVAL_STATE_FIELD in import_field_names(args, kwargs, 1):
                return (self._model_features()[target], af.OP_APPROVE)
        return None

    @api.model
    def _changes_approval_state(self, model_name, method, args, kwargs):
        """這次寫入會不會改到審核狀態欄位。值和現況（新增時是預設值）相同不算——表單存檔會把沒動的欄位一起送來。"""
        ids = entry_ids(method, args)
        return any(self._state_differs(model_name, ids, vals) for vals in entry_vals(method, args, kwargs))

    @api.model
    def _state_differs(self, model_name, ids, vals):
        """vals 帶的審核狀態和現況不同：改既有紀錄（ids）比它現在的值，新增比模型的預設值。沒帶這個欄位回 False。"""
        Model = self.env[model_name]
        if APPROVAL_STATE_FIELD not in vals or APPROVAL_STATE_FIELD not in Model._fields:
            return False
        value = vals[APPROVAL_STATE_FIELD]
        if ids:
            return any(record[APPROVAL_STATE_FIELD] != value for record in Model.sudo().browse(ids).exists())
        return value != Model.default_get([APPROVAL_STATE_FIELD]).get(APPROVAL_STATE_FIELD)

    @api.model
    def _nested_verdict(self, model_name, vals, denied, depth=0):
        """vals 裡的 x2many 指令有沒有對「被關掉的功能」的列做增改刪：有回 (功能 key, 動作)，沒有回 None。"""
        model_class = self.env.registry.get(model_name)
        if model_class is None or depth > NESTED_DEPTH_LIMIT:
            return None
        features = self._model_features()
        for name, commands in vals.items():
            field = model_class._fields.get(name)
            if field is None or field.type not in ('one2many', 'many2many') or not isinstance(commands, (list, tuple)):
                continue
            comodel = field.comodel_name
            feature = features.get(comodel)
            for command in commands:
                if not isinstance(command, (list, tuple)) or not command:
                    continue
                operation = COMMAND_OPERATIONS.get((field.type, command[0]))
                if feature and operation:
                    op = self._table_op(comodel, operation)
                    if (feature, op) in denied:
                        return (feature, op)
                if operation in ('create', 'write') and len(command) > 2 and isinstance(command[2], dict):
                    target_ids = [command[1]] if operation == 'write' and isinstance(command[1], int) else []
                    if self._approval_denied(comodel, denied) and (operation == 'create' or target_ids) \
                            and self._state_differs(comodel, target_ids, command[2]):
                        return (feature, af.OP_APPROVE)     # 從別的表單的明細指令直接改審核狀態
                    hit = self._nested_verdict(comodel, command[2], denied, depth + 1)
                    if hit:
                        return hit
        return None

    # ── 畫面（static/src/access_switch）用：只有工程管理者進得來（存取權表），每個方法先查一次 ──────────
    @api.model
    def _matrix_features(self):
        """畫面上要列的功能：後台功能要有裝到的模型或選單；手機功能要裝了前台模組。"""
        with_models = set(self._model_features().values())
        phone = 'construction_portal' in self.env.registry._init_modules
        shown = []
        for feature in af.FEATURES:
            if feature.surface == af.SURFACE_PHONE:
                if phone:
                    shown.append(feature)
            elif feature.key in with_models or any(
                    self.env.ref(xmlid, raise_if_not_found=False) for xmlid in feature.menus):
                shown.append(feature)
        return shown

    @api.model
    def _cell_state(self, rows, side, tier, feature):
        """一格裡每個動作的狀態；這個等級沒有這個入口回 None。

        'on'／'off'：開、關（可以改）；'pin'：固定開；'lock'：固定規則鎖住（af.tier_cap）；'none'：這個功能沒有這個動作。
        rows：{(方別, 等級, 功能 key): 列}。沒有列的格子視為全開。
        """
        if af.seed_ops(side, tier, feature) is None:
            return None
        row = rows.get((column_side(side, tier), tier, feature.key))
        cap = af.tier_cap(feature, tier)
        state = {}
        for op in af.OPS:
            if op not in feature.ops:
                state[op] = 'none'
            elif feature.read_locked and op == af.OP_READ:
                state[op] = 'pin'
            elif op not in cap:
                state[op] = 'lock'
            else:
                state[op] = 'on' if (row is None or row[PERM_FIELDS[op]]) else 'off'
        return state

    @api.model
    def _feature_info(self, feature):
        return {'key': feature.key, 'surface': feature.surface, 'group': feature.group,
                'label': feature.label, 'hint': feature.hint}

    @api.model
    def get_matrix(self):
        """整張表（兩頁、六欄、所有功能列）。"""
        self.check_access('read')
        rows = {(row.side, row.tier, row.feature): row for row in self.search([])}
        features = []
        for feature in self._matrix_features():
            info = self._feature_info(feature)
            info['cells'] = {f'{side}:{tier}': self._cell_state(rows, side, tier, feature)
                             for side in af.SIDES for tier in af.TIERS}
            features.append(info)
        return {
            'sides': [{'key': side, 'label': af.SIDE_LABELS[side]} for side in af.SIDES],
            'tiers': [{'key': tier, 'label': af.TIER_LABELS[tier], 'shared': tier == af.TIER_OPERATOR}
                      for tier in af.TIERS],
            'ops': [{'key': op, 'label': af.OP_LABELS[op]} for op in af.OPS],
            'surfaces': [{'key': key, 'label': af.SURFACE_LABELS[key]}
                         for key in (af.SURFACE_BACKEND, af.SURFACE_PHONE)],
            'features': features,
            'wired': [f'{surface}:{tier}' for surface, tier in sorted(af.WIRED)],
        }

    @api.model
    def _editable_cell(self, side, tier, feature_key, op):
        """檢查這一格的這個動作可以改，回傳功能；不能改丟 UserError。"""
        feature = af.FEATURE_BY_KEY.get(feature_key)
        if feature is None or side not in af.SIDES or tier not in af.TIERS or op not in af.OPS:
            raise UserError(_('沒有這一格。'))
        row = self.search([('side', '=', column_side(side, tier)), ('tier', '=', tier), ('feature', '=', feature_key)])
        state = self._cell_state({(row.side, row.tier, row.feature): row} if row else {}, side, tier, feature)
        if state is None or state[op] not in ('on', 'off'):
            raise UserError(_('這一格不能改（固定開、固定規則鎖住，或這個等級沒有這個入口）。'))
        return feature

    @api.model
    def set_cell(self, side, tier, feature_key, op, value):
        """改一格的一個動作。"""
        self.check_access('write')
        self._editable_cell(side, tier, feature_key, op)
        stored_side = column_side(side, tier)
        row = self.search([('side', '=', stored_side), ('tier', '=', tier), ('feature', '=', feature_key)])
        if not row:
            row = self.create({'side': stored_side, 'tier': tier, 'feature': feature_key})
        row.write({PERM_FIELDS[op]: bool(value)})
        return True

    @api.model
    def set_column(self, side, tier, value):
        """整欄全開／全關（固定開、鎖住的動作不動）。回傳改了幾列。"""
        self.check_access('write')
        if side not in af.SIDES or tier not in af.TIERS:
            raise UserError(_('沒有這一欄。'))
        changed = 0
        for row in self.search([('side', '=', column_side(side, tier)), ('tier', '=', tier)]):
            feature = af.FEATURE_BY_KEY.get(row.feature)
            state = feature and self._cell_state({(row.side, row.tier, row.feature): row}, side, tier, feature)
            vals = {PERM_FIELDS[op]: bool(value) for op, current in (state or {}).items()
                    if current in ('on', 'off') and (current == 'on') != bool(value)}
            if vals:
                row.write(vals)
                changed += 1
        return changed

    @api.model
    def get_user_choices(self):
        """可以設個人例外的帳號：在表上有位置的（管理員、控台讀取、參觀帳號不在表上）。"""
        self.check_access('read')
        choices = []
        for user in self.env['res.users'].sudo().search([], order='name, id'):
            column = user._access_column()
            if column:
                choices.append({'id': user.id, 'name': user.name, 'login': user.login,
                                'side_label': af.SIDE_LABELS.get(column[0], ''), 'tier_label': af.TIER_LABELS[column[1]]})
        return choices

    @api.model
    def get_user_matrix(self, user_id):
        """一個帳號實際的權限：等級的設定、個人例外、兩者合起來的結果。"""
        self.check_access('read')
        user = self.env['res.users'].sudo().browse(int(user_id)).exists()
        column = user._access_column() if user else None
        if not column:
            raise UserError(_('這個帳號不在權限開關表上（管理員、控台讀取帳號、參觀帳號不受這張表管）。'))
        side, tier = column
        page_side = af.SIDE_SUPERVISION if side == af.SIDE_SHARED else side
        rows = {(row.side, row.tier, row.feature): row for row in self.search([('side', '=', side), ('tier', '=', tier)])}
        overrides = {(row.feature, row.operation): row.mode
                     for row in self.env['construction.access.override'].search([('user_id', '=', user.id)])}
        features = []
        for feature in self._matrix_features():
            state = self._cell_state(rows, page_side, tier, feature)
            if state is None:
                continue
            info = self._feature_info(feature)
            info['cell'] = {}
            for op, current in state.items():
                override = overrides.get((feature.key, op)) if current in ('on', 'off') else None
                effective = current if not override else ('on' if override == OVERRIDE_ALLOW else 'off')
                info['cell'][op] = {'tier': current, 'override': override or False, 'effective': effective}
            features.append(info)
        return {'user': {'id': user.id, 'name': user.name, 'login': user.login, 'side': page_side, 'tier': tier,
                         'side_label': af.SIDE_LABELS.get(side, ''), 'tier_label': af.TIER_LABELS[tier]},
                'features': features}

    @api.model
    def set_user_override(self, user_id, feature_key, op, mode):
        """設個人例外。mode：'deny'（另外關閉）／'allow'（另外開啟）／False（拿掉例外，回到等級的設定）。"""
        Override = self.env['construction.access.override']
        Override.check_access('write')
        user = self.env['res.users'].sudo().browse(int(user_id)).exists()
        column = user._access_column() if user else None
        if not column:
            raise UserError(_('這個帳號不在權限開關表上。'))
        side, tier = column
        self._editable_cell(af.SIDE_SUPERVISION if side == af.SIDE_SHARED else side, tier, feature_key, op)
        existing = Override.search([('user_id', '=', user.id), ('feature', '=', feature_key), ('operation', '=', op)])
        if not mode:
            existing.unlink()
        elif mode not in (OVERRIDE_DENY, OVERRIDE_ALLOW):
            raise UserError(_('例外只有「另外關閉」「另外開啟」兩種。'))
        elif existing:
            existing.write({'mode': mode})
        else:
            Override.create({'user_id': user.id, 'feature': feature_key, 'operation': op, 'mode': mode})
        return True

    @api.model
    def _backend_allowed(self, user, feature_key, op):
        """後台：表上 user 對 feature_key 的 op 是開的——受表管、那一欄已接上、那一格開（含個人例外）、不超過固定規則。

        給「額外放行」用（段 3：範圍規則開寫入、方法閘門放審核方法、選單多開）：不受表管、那一欄還沒接上、
        功能或動作不存在都回 False——寧可不放。不能拿它當「被擋」的判斷（那個看 _denied_ops）。
        """
        feature = af.FEATURE_BY_KEY.get(feature_key)
        if feature is None or feature.surface != af.SURFACE_BACKEND or op not in feature.ops or user.share:
            return False
        column = user._access_column()
        if column is None or (af.SURFACE_BACKEND, column[1]) not in af.WIRED:
            return False
        if op not in af.tier_cap(feature, column[1]):
            return False
        return (feature_key, op) not in self._denied_ops(user.id)

    @api.model
    def _user_denied(self, feature_key, op, user=None):
        """user（預設目前登入者）對某功能的某動作是否被關掉。"""
        uid = user.id if user else self.env.uid
        return (feature_key, op) in self._denied_ops(uid)

    @api.model
    def _deny_error(self, feature_key, op, model_name=None):
        """被開關表擋下時丟的錯誤（訊息給使用者看；同時記一行 log 方便查「為什麼做不了」）。"""
        feature = af.FEATURE_BY_KEY[feature_key]
        _logger.info('%s|deny|uid=%s|feature=%s|op=%s|model=%s', LOG_MARK, self.env.uid, feature_key, op, model_name)
        return AccessError(_(
            '權限開關表：您的帳號目前不能對「%(feature)s」做「%(op)s」。需要開放請洽系統管理員。',
            feature=feature.label, op=af.OP_LABELS[op]))


class ConstructionAccessOverride(models.Model):
    _name = 'construction.access.override'
    _description = '權限開關表：個人例外'
    _order = 'user_id, feature, operation'

    user_id = fields.Many2one('res.users', string='帳號', required=True, ondelete='cascade', index=True)
    feature = fields.Char(string='功能代號', required=True)
    operation = fields.Selection(OP_SELECTION, string='動作', required=True)
    mode = fields.Selection([(OVERRIDE_DENY, '另外關閉'), (OVERRIDE_ALLOW, '另外開啟')], string='例外', required=True)

    _sql_constraints = [
        ('uniq_override', 'unique(user_id, feature, operation)', '同一個帳號、同一個功能、同一個動作只能有一筆例外。'),
    ]

    @api.constrains('feature', 'operation')
    def _check_feature(self):
        for row in self:
            feature = af.FEATURE_BY_KEY.get(row.feature)
            if not feature:
                raise ValidationError(_('沒有這個功能代號：%s', row.feature))
            if row.operation not in feature.ops:
                raise ValidationError(_('「%(feature)s」沒有「%(op)s」這個動作。',
                                        feature=feature.label, op=af.OP_LABELS[row.operation]))

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        self.env['construction.access.switch']._switch_changed()
        return rows

    def write(self, vals):
        result = super().write(vals)
        self.env['construction.access.switch']._switch_changed()
        return result

    def unlink(self):
        result = super().unlink()
        self.env['construction.access.switch']._switch_changed()
        return result


class IrModelAccess(models.Model):
    _inherit = 'ir.model.access'

    @api.model
    def _access_switch_sync(self):
        """開關表改了之後讓存取權跟上。本模組沒有要補的（代操作員、公司員工的群組本來就全開）；
        construction_company_dashboard 覆寫：替別家公司的人（後台角色帳號、舊的營造廠主管）的群組補上表上開了的那幾種。"""
        return self.browse()
