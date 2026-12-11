# -*- coding: utf-8 -*-
"""權限開關表的「現況對照檔」（2026-12-10）。

使用者定案：換版當下照現在的權限先勾好＝沒有人的權限改變。這支測試把「現在」錄成檔案，改完程式再跑一次逐格比對：

* 手機：每種帳號 × TestRolePhoneMatrix 的每個能力（真的打路由）＝（入口顯示、路由放行、寫入結果）。
* 後台：每種帳號 × 開關表管得到的每個模型 × 查增改刪＝ok／acl（存取權擋）／rule（範圍規則擋），加上看得到的選單。

平常不跑（-standard）：對照檔跟測試庫裝了哪些模組綁在一起。要跑時指定 test-tags access_baseline，並給環境變數
ACCESS_BASELINE_DIR（對照檔資料夾）；ACCESS_BASELINE_RECORD=1＝錄製，否則＝比對。沒給資料夾、或比對時檔案不存在都算失敗。
"""
import json
import logging
import os
import pathlib

from odoo.tests.common import tagged

from odoo.addons.construction_supervision_base.models import access_features as af
from .test_role_accounts import RoleMatrixCase
from .test_role_phone import (
    LEVEL_BOSS, LEVEL_MANAGER, P_VIEWER, SIDE_CONTRACTOR, SIDE_SUPERVISION, TestRolePhoneMatrix,
)
from .test_scope_rules import OPERATOR
from ..models.rule_scope import SWITCH_READ, SWITCH_WRITABLE
from odoo.addons.construction_portal.tests.dash_fixtures import SUPERVISION_USER_VALS, contractor_user_vals

_logger = logging.getLogger(__name__)

# 使用者 2026-12-10 決定、起始值不照現況的地方（手機）：「水位也是大家都可以查」「意見回饋大家都要可以增加」。
# 對照檔上營造方這六個帳號原本看不到水位、看不到意見回饋入口，現在都要看得到；其餘每一格必須和對照檔一模一樣。
PHONE_OPENED_ACCOUNTS = ('boss/contractor/phone', 'boss/contractor/role', 'manager/contractor/phone',
                         'manager/contractor/role', 'field/contractor', 'observer/contractor')
PHONE_OPENED_KEYS = ('water_level.entry', 'water_level.route', 'feedback_entry.entry')
PHONE_EXPECTED_CHANGES = {(account, 'caps', key): True for account in PHONE_OPENED_ACCOUNTS for key in PHONE_OPENED_KEYS}
# 後台：「意見回饋大家都要可以增加」連帶的——營造方的角色帳號要讀得到自己提的客服單與建單要選的類別、發生功能
# （手機的意見回饋清單、建單頁都以本人身分讀）。原本這三個模型對他們是範圍規則全擋（rule），現在讀變成 ok、增改刪照舊沒有；
# 監造方的角色帳號本來就是這個值。客服單只讀得到自己建的（rule_scope ROLE_FEEDBACK_OWN）。
BACKEND_FEEDBACK_MODELS = ('construction.service.ticket', 'construction.service.category',
                           'construction.functional.module')
# 2026-12-11 使用者（舊的營造廠主管不能送意見回饋，要不要處理？）：「處理」——舊的營造廠主管也讀得到自己提的單
BACKEND_EXPECTED_CHANGES = {
    (account, 'models', model): 'ok/acl/acl/acl'
    for account in ('boss/contractor/role', 'manager/contractor/role', 'manager/contractor/legacy')
    for model in BACKEND_FEEDBACK_MODELS}
# 2026-12-11 使用者：文件範本每家公司各一份、誰能改「照權限開關表」——文件編輯者（代操作員、公司員工都隱含）對範本有了增改刪的
# 存取權，記錄規則只放「所屬公司是自己的那一份」（dobtor_doc_editor security/doc_template_company_rules.xml），
# 這裡的量法只分「全擋／不全擋」，所以顯示 ok
DOC_TEMPLATE_MODELS = ('doc.template', 'doc.template.signer', 'doc.template.field', 'doc.template.field.option')
BACKEND_EXPECTED_CHANGES.update({
    (account, 'models', model): 'ok/ok/ok/ok'
    for account in ('operator', 'staff/supervision', 'staff/contractor') for model in DOC_TEMPLATE_MODELS})
# 段 3：照表的後台老闆、主管（別家公司的人）
PARTNER_ACCOUNTS = ('boss/contractor/role', 'manager/contractor/role', 'boss/supervision/role',
                    'manager/supervision/role', 'manager/contractor/legacy')
MODULE = 'construction_company_dashboard'
COMPANY_STAFF = 'construction_supervision_base.group_company_staff'
BASELINE_DIR_ENV = 'ACCESS_BASELINE_DIR'
RECORD_ENV = 'ACCESS_BASELINE_RECORD'
BASELINE_TAG = 'access_baseline'
PHONE_FILE = 'phone.json'
BACKEND_FILE = 'backend.json'
ORM_OPERATIONS = ('read', 'create', 'write', 'unlink')
DENY_LEAF = ('id', '=', 0)
VERDICT_OK, VERDICT_ACL, VERDICT_RULE = 'ok', 'acl', 'rule'
VERDICT_SEP = '/'


def can_do(value):
    """比對用：'ok/acl/rule/acl' 這種判定只看准不准（acl、rule 都是不准）。段 3 起後台老闆主管照表，表上關著的格子
    在表那一層（has_access）就擋，原本是範圍規則擋——擋的地方不同、使用者看到的一樣；其他型別原樣。"""
    if isinstance(value, str) and VERDICT_SEP in value \
            and set(value.split(VERDICT_SEP)) <= {VERDICT_OK, VERDICT_ACL, VERDICT_RULE}:
        return VERDICT_SEP.join('ok' if part == VERDICT_OK else 'no' for part in value.split(VERDICT_SEP))
    return value


class BaselineFile:
    """錄製或比對一份對照檔。"""

    def _baseline(self, filename, data, expected=None, decided=None):
        """expected：{(帳號, 區塊, 鍵): 現在應該的值}——使用者決定要變的格子。這些格子一定要變成那個值，其餘必須和對照檔一模一樣。"""
        expected = dict(expected or {})
        # decided：使用者的決定連帶的格子——一定要是這個值，但對照檔上原本可能就是（例：監造方原本就讀得到水位）。
        # 清單型的區塊（選單）用 (帳號, 區塊) → 應該多出來的那一組，少了任何一個都算錯。
        decided = dict(decided or {})
        base = os.environ.get(BASELINE_DIR_ENV)
        self.assertTrue(base, f'要給環境變數 {BASELINE_DIR_ENV}（對照檔資料夾）')
        path = pathlib.Path(base) / filename
        cells = sum(len(v) for account in data.values() for v in account.values())
        self.assertGreater(cells, 0, '一格都沒有量到')
        text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True)
        if os.environ.get(RECORD_ENV) == '1':
            path.write_text(text, encoding='utf-8')
            _logger.info('ACCESS_BASELINE|recorded|%s|accounts=%s|cells=%s', filename, len(data), cells)
            return
        self.assertTrue(path.exists(), f'對照檔不存在：{path}（先用 {RECORD_ENV}=1 錄一份）')
        old = json.loads(path.read_text(encoding='utf-8'))
        new = json.loads(text)
        diffs = []
        for account in sorted(set(old) | set(new)):
            for part in sorted(set(old.get(account, {})) | set(new.get(account, {}))):
                before, after = old.get(account, {}).get(part), new.get(account, {}).get(part)
                if isinstance(before, dict) and isinstance(after, dict):
                    for key in sorted(set(before) | set(after)):
                        if (account, part, key) in decided:
                            want = decided.pop((account, part, key))
                            want = want(before.get(key)) if callable(want) else want
                            self.assertEqual(can_do(after.get(key)), can_do(want),
                                             f'{account}｜{part}｜{key} 應該照使用者的決定')
                            continue
                        if (account, part, key) in expected:
                            self.assertEqual(can_do(after.get(key)), can_do(expected.pop((account, part, key))),
                                             f'{account}｜{part}｜{key} 應該照使用者的決定改變')
                            self.assertNotEqual(can_do(before.get(key)), can_do(after.get(key)),
                                                f'{account}｜{part}｜{key} 對照檔上本來就是這個值，不該列在預期改變裡')
                            continue
                        if can_do(before.get(key)) != can_do(after.get(key)):
                            diffs.append(f'{account}｜{part}｜{key}：原本 {before.get(key)} → 現在 {after.get(key)}')
                elif (account, part) in decided:
                    gone = sorted(set(before or []) - set(after or []))
                    added = sorted(set(after or []) - set(before or []))
                    check = decided.pop((account, part))
                    self.assertEqual(gone, [], f'{account}｜{part}：不該少')
                    bad = check(added)
                    self.assertEqual(bad, [], f'{account}｜{part}：多出了使用者決定以外的')
                elif before != after:
                    gone = sorted(set(before or []) - set(after or []))
                    added = sorted(set(after or []) - set(before or []))
                    diffs.append(f'{account}｜{part}：少了 {gone}，多了 {added}')
        _logger.info('ACCESS_BASELINE|compared|%s|accounts=%s|cells=%s|diffs=%s', filename, len(new), cells, len(diffs))
        for diff in diffs:
            _logger.info('ACCESS_BASELINE|diff|%s|%s', filename, diff)
        self.assertEqual(diffs, [], f'和對照檔不同（{len(diffs)} 處）')
        self.assertEqual(expected, {}, '預期改變的格子沒有量到')
        self.assertEqual(decided, {}, '使用者決定的格子沒有量到')


@tagged('-standard', 'post_install', '-at_install', BASELINE_TAG)
class TestAccessBaselinePhone(TestRolePhoneMatrix, BaselineFile):
    """手機現況。上層的 test_* 不會在這裡重跑（Odoo 的測試載入器只跑類別自己定義的）。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        Users = env['res.users'].with_context(no_reset_password=True)

        def portal(login, group, side):
            vals = {'name': login, 'login': login, 'groups_id': [(6, 0, [env.ref(group).id])],
                    'company_id': cls.co_s.id, 'company_ids': [(6, 0, cls.co_s.ids)]}
            vals.update(contractor_user_vals(cls.co_a) if side == SIDE_CONTRACTOR else SUPERVISION_USER_VALS)
            user = Users.create(vals)
            for project in cls.projects:
                env['supervision.project.member'].create({'project_id': project.id, 'user_id': user.id})
            return user

        def internal(login, group, company, companies, **extra):
            return Users.create({'name': login, 'login': login, 'groups_id': [(6, 0, [env.ref(group).id])],
                                 'company_id': company.id, 'company_ids': [(6, 0, companies.ids)], **extra})

        field_c = cls.field_users.filtered(lambda u: u.sudo().dash_scope_company_id == cls.co_a)
        cls.accounts = {
            'operator': internal('ab_operator', OPERATOR, cls.co_s, cls.co_s | cls.co_a),
            'staff/supervision': cls.staff,
            'staff/contractor': internal('ab_staff_a', COMPANY_STAFF, cls.co_a, cls.co_a | cls.co_s,
                                         dash_scope_company_id=cls.co_a.id),
            'field/contractor': field_c,
            'field/supervision': cls.field_users - field_c,
            'observer/contractor': portal('ab_obs_c', P_VIEWER, SIDE_CONTRACTOR),
            'observer/supervision': portal('ab_obs_s', P_VIEWER, SIDE_SUPERVISION),
        }
        for side in (SIDE_CONTRACTOR, SIDE_SUPERVISION):
            for level in (LEVEL_BOSS, LEVEL_MANAGER):
                cls.accounts[f'{level}/{side}/phone'] = cls.old[(side, level)]
                cls.accounts[f'{level}/{side}/role'] = cls.new[(side, level)]

    def test_phone_baseline(self):
        # 表上的值一律用現在的起始值重建（測試庫裡可能留著舊的列）
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()
        for key, user in self.accounts.items():
            self.assertEqual(len(user), 1, f'夾具帳號 {key} 要剛好一個')
        data = {}
        for key, user in sorted(self.accounts.items()):
            caps = {}
            for cap in self.CAPABILITIES:
                method = getattr(self, f'_cap_{cap}')
                row = self._attempt(lambda m=method, u=user: m(u))
                for column, value in row.items():
                    caps[f'{cap}.{column}'] = None if value is None else bool(value)
            data[key] = {'caps': caps}
        self._baseline(PHONE_FILE, data, expected=PHONE_EXPECTED_CHANGES)


@tagged('-standard', 'post_install', '-at_install', BASELINE_TAG)
class TestAccessBaselineBackend(RoleMatrixCase, BaselineFile):
    """後台現況：存取權＋範圍規則＋選單。紀錄層級的範圍（看得到哪幾筆）由 test_scope_rules、test_role_accounts 把關。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        both = cls.co_s | cls.co_a
        cls.accounts = {
            'operator': cls._user('ab_b_operator', [OPERATOR], company=cls.co_s, companies=both),
            'staff/supervision': cls._user('ab_b_staff_s', [COMPANY_STAFF], company=cls.co_s, companies=cls.co_s),
            'staff/contractor': cls._user('ab_b_staff_a', [COMPANY_STAFF], company=cls.co_a, companies=both,
                                          scope=cls.co_a),
            'boss/contractor/role': cls.cb,
            'manager/contractor/role': cls.cm,
            'boss/supervision/role': cls.sb,
            'manager/supervision/role': cls.sm,
            'manager/contractor/legacy': cls.mgr_a,     # 舊的「營造廠主管」
        }

    def _verdict(self, env, model, operation):
        if not env[model].browse().has_access(operation):
            return VERDICT_ACL
        domain = env['ir.rule']._compute_domain(model, operation)
        if domain and [tuple(leaf) for leaf in domain if not isinstance(leaf, str)] == [DENY_LEAF]:
            return VERDICT_RULE
        return VERDICT_OK

    def _menu_names(self, env):
        ids = env['ir.ui.menu']._visible_menu_ids()
        xmlids = {
            row.res_id: f'{row.module}.{row.name}'
            for row in self.env['ir.model.data'].sudo().search([('model', '=', 'ir.ui.menu'), ('res_id', 'in', list(ids))])
        }
        return sorted(xmlids.get(menu_id, f'id:{menu_id}') for menu_id in ids)

    def test_backend_baseline(self):
        pairs = [(name, getattr(cls, '_original_module', None) or cls._module)
                 for name, cls in self.env.registry.items() if not cls._abstract and not cls._transient]
        model_map = af.build_model_map(pairs)
        self.assertGreater(len(model_map), 100, '開關表管得到的模型數不合理（功能清單對不上 registry？）')
        data = {}
        for key, user in sorted(self.accounts.items()):
            self.assertEqual(len(user), 1, f'夾具帳號 {key} 要剛好一個')
            env = self.env(user=user)
            data[key] = {
                'models': {model: '/'.join(self._verdict(env, model, op) for op in ORM_OPERATIONS)
                           for model in sorted(model_map)},
                'menus': self._menu_names(env),
            }
        # 對照檔要有鑑別力：公司員工改得了日誌、角色帳號改不了
        self.assertEqual(data['staff/supervision']['models']['daily.log.sheet'], 'ok/ok/ok/ok')
        self.assertNotIn('ok', data['boss/contractor/role']['models']['daily.log.sheet'].split('/')[1:])
        installed = {model for model in BACKEND_FEEDBACK_MODELS + DOC_TEMPLATE_MODELS if model in model_map}
        self._baseline(BACKEND_FILE, data, expected={
            key: value for key, value in BACKEND_EXPECTED_CHANGES.items() if key[2] in installed},
            decided=self._partner_decided(model_map))

    def _partner_decided(self, model_map):
        """段 3：後台老闆、主管（別家公司的人）照表之後，使用者 2026-12-10 決定開的格子——
        af.OPEN_TO_ALL（「大家都要能增刪改查」）：有範圍的模型（rule_scope SWITCH_READ）查得到、可寫的（SWITCH_WRITABLE）
        增改刪得到，其餘這些功能的模型照舊不准（例：試算表的操作列、匯出紀錄）；af.READ_OPEN_TO_ALL（「水位大家都可以查」）：
        查得到、增改刪照舊不准。選單只能多出這幾個功能的選單（模組、動作的模型歸這幾個功能）與其上層。"""
        decided_features = af.OPEN_TO_ALL | af.READ_OPEN_TO_ALL
        decided = {}

        def verdict(model, writable):
            def want(before):
                # 沒有範圍的模型（例：試算表操作列、水位警報通道）查照舊；增改刪照舊不准
                before_read = (before or VERDICT_RULE).split(VERDICT_SEP)[0]
                read = VERDICT_OK if model in SWITCH_READ else before_read
                cud = VERDICT_OK if writable and model in SWITCH_WRITABLE else VERDICT_RULE
                return VERDICT_SEP.join([read, cud, cud, cud])
            return want
        def seed_verdict(ops):
            # 2026-12-11 af.ROLE_SEED_OPS（「開，本來就要可以新增工項」）：可寫的模型照起始值開的那幾個動作，查照舊
            def want(before):
                before_read = (before or VERDICT_RULE).split(VERDICT_SEP)[0]
                return VERDICT_SEP.join([before_read] + [VERDICT_OK if op in ops else VERDICT_RULE
                                                         for op in ORM_OPERATIONS[1:]])
            return want
        for account in PARTNER_ACCOUNTS:
            for model, feature in model_map.items():
                if feature in decided_features:
                    decided[(account, 'models', model)] = verdict(model, feature in af.OPEN_TO_ALL)
                elif feature in af.ROLE_SEED_OPS and model in SWITCH_WRITABLE:
                    decided[(account, 'models', model)] = seed_verdict(af.ROLE_SEED_OPS[feature])
            decided[(account, 'menus')] = self._decided_menu_check(decided_features)
        # 段 3b 把核心的 mail.activity 歸到「待辦與行事曆」（access_features b.todo），對照檔原本沒有這一格：
        # 代操作員、公司員工全開＝和原本一樣能用（不受表管時核心本來就給內部帳號增改刪查）
        for account in ('operator', 'staff/supervision', 'staff/contractor'):
            decided[(account, 'models', 'mail.activity')] = VERDICT_SEP.join([VERDICT_OK] * 4)
        return decided

    def _decided_menu_check(self, features):
        """多出來的選單（xmlid 清單）裡，不屬於 features 的那些（應該是空的）。屬於＝選單的模組在功能的 addons、
        動作的模型歸那個功能，或是這種選單的上層。"""
        model_features = self.env['construction.access.switch']._entry_features()
        addons = {addon for key in features for addon in af.FEATURE_BY_KEY[key].addons}

        def belongs(menu, xmlid):
            action_model = getattr(menu.action, 'res_model', None) if menu.action else None
            return xmlid.split('.')[0] in addons or model_features.get(action_model) in features

        def check(added):
            menus = {xmlid: self.env.ref(xmlid) for xmlid in added if not xmlid.startswith('id:')}
            leaves = {xmlid for xmlid, menu in menus.items() if belongs(menu, xmlid)}
            ancestors = {int(i) for xmlid in leaves for i in (menus[xmlid].parent_path or '').split('/') if i}
            return sorted(xmlid for xmlid in added if xmlid not in leaves
                          and (xmlid.startswith('id:') or menus[xmlid].id not in ancestors))
        return check
