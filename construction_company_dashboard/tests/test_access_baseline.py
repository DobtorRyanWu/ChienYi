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
BACKEND_EXPECTED_CHANGES = {
    (account, 'models', model): 'ok/acl/acl/acl'
    for account in ('boss/contractor/role', 'manager/contractor/role') for model in BACKEND_FEEDBACK_MODELS}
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


class BaselineFile:
    """錄製或比對一份對照檔。"""

    def _baseline(self, filename, data, expected=None):
        """expected：{(帳號, 區塊, 鍵): 現在應該的值}——使用者決定要變的格子。這些格子一定要變成那個值，其餘必須和對照檔一模一樣。"""
        expected = dict(expected or {})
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
                        if (account, part, key) in expected:
                            self.assertEqual(after.get(key), expected.pop((account, part, key)),
                                             f'{account}｜{part}｜{key} 應該照使用者的決定改變')
                            self.assertNotEqual(before.get(key), after.get(key),
                                                f'{account}｜{part}｜{key} 對照檔上本來就是這個值，不該列在預期改變裡')
                            continue
                        if before.get(key) != after.get(key):
                            diffs.append(f'{account}｜{part}｜{key}：原本 {before.get(key)} → 現在 {after.get(key)}')
                elif before != after:
                    gone = sorted(set(before or []) - set(after or []))
                    added = sorted(set(after or []) - set(before or []))
                    diffs.append(f'{account}｜{part}：少了 {gone}，多了 {added}')
        _logger.info('ACCESS_BASELINE|compared|%s|accounts=%s|cells=%s|diffs=%s', filename, len(new), cells, len(diffs))
        for diff in diffs:
            _logger.info('ACCESS_BASELINE|diff|%s|%s', filename, diff)
        self.assertEqual(diffs, [], f'和對照檔不同（{len(diffs)} 處）')
        self.assertEqual(expected, {}, '預期改變的格子沒有量到')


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
        installed = {model for model in BACKEND_FEEDBACK_MODELS if model in model_map}
        self._baseline(BACKEND_FILE, data, expected={
            key: value for key, value in BACKEND_EXPECTED_CHANGES.items() if key[2] in installed})
