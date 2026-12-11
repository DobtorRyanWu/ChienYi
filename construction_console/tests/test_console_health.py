# -*- coding: utf-8 -*-
"""站台健康：replace_health 的整批替換與伺服器端檢查、誰能寫、總燈與過時變灰、點小燈開什麼、畫面與選單。

斷言打在看得到的結果：有哪幾站／哪幾顆燈／哪幾筆明細（逐筆比，兩個方向）、畫面上的字與燈號、
失敗原因、被拒＋訊息、點下去回傳的動作。
"""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

PULLER = 'construction_console.group_console_puller'
MANAGER = 'construction_console.group_console_manager'
VIEWER = 'construction_console.group_console_user'
COMPUTED_AT = '2026-11-05 01:00:00'
COMPUTED_AT_2 = '2026-11-05 02:00:00'
COMPUTED_AT_TAIPEI = '11-05 09:00'       # COMPUTED_AT（UTC）換成 Asia/Taipei、照畫面上的格式
HOURS_JUST_FRESH = 1
HOURS_LONG_AGO = 30
# 與 tools/console_agent/pull_health.py 送來的鍵與類別相同（測試這邊獨立寫一份）
CATEGORIES = ('web', 'version', 'data', 'key', 'project', 'backup', 'cert', 'cron', 'error')   # 正式站、範本庫
HOST_CATEGORIES = ('disk', 'database')                                                         # 主機卡
ALL_CATEGORIES = CATEGORIES + HOST_CATEGORIES
KIND_CATEGORIES = {'site': CATEGORIES, 'template': CATEGORIES, 'host': HOST_CATEGORIES}
PAYLOAD_KEYS = ('computed_at', 'sites', 'lights', 'findings', 'modules',
                'site_count', 'light_count', 'finding_count', 'module_count')
SITE_KEYS = ('name', 'db_name', 'kind', 'sequence', 'db_size_mb')
LIGHT_KEYS = ('site', 'category', 'level', 'value', 'note')
FINDING_KEYS = ('site', 'category', 'title', 'message')
MODULE_KEYS = ('name', 'disk_version', 'installs')
OK_TEXT = '正常'


def make_site(name, kind='site', sequence=10, **overrides):
    row = {'name': name, 'db_name': f'db_{name}', 'kind': kind, 'sequence': sequence, 'db_size_mb': False}
    assert set(row) == set(SITE_KEYS)
    row.update(overrides)
    return row


def make_light(site, category, level='ok', value=OK_TEXT, note=False):
    row = {'site': site, 'category': category, 'level': level, 'value': value, 'note': note}
    assert set(row) == set(LIGHT_KEYS)
    return row


def make_lights(site, kind='site', **custom):
    """一站該有的燈（正式站九顆、主機兩顆）：沒指定的是綠燈「正常」；custom＝{類別: (燈號, 字[, 說明])}。"""
    rows = []
    for category in KIND_CATEGORIES[kind]:
        level, value, *note = custom.get(category, ('ok', OK_TEXT))
        rows.append(make_light(site, category, level, value, note[0] if note else False))
    return rows


def make_finding(site, category, title, message=False):
    row = {'site': site, 'category': category, 'title': title, 'message': message}
    assert set(row) == set(FINDING_KEYS)
    return row


def make_module(name, disk='18.0.1.0.0', installs=()):
    """installs：((站名, 版號或 False), …)"""
    row = {'name': name, 'disk_version': disk,
           'installs': [{'site': site, 'version': version} for site, version in installs]}
    assert set(row) == set(MODULE_KEYS)
    return row


def make_payload(sites, lights=None, findings=(), modules=(), computed_at=COMPUTED_AT, **overrides):
    """lights 沒給：每一站該有的燈全部綠燈。"""
    if lights is None:
        lights = [light for site in sites for light in make_lights(site['name'], site['kind'])]
    findings, modules = list(findings), list(modules)
    payload = {
        'computed_at': computed_at, 'sites': sites, 'lights': lights, 'findings': findings, 'modules': modules,
        'site_count': len(sites), 'light_count': len(lights), 'finding_count': len(findings),
        'module_count': len(modules),
    }
    assert set(payload) == set(PAYLOAD_KEYS)
    payload.update(overrides)
    return payload


@tagged('post_install', '-at_install', 'construction_console')
class TestConsoleHealth(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.puller = Users.create({'name': '拉資料', 'login': 'console_puller_h',
                                   'groups_id': [(6, 0, [cls.env.ref(PULLER).id])]})
        cls.manager = Users.create({'name': '控台管理', 'login': 'console_manager_h',
                                    'groups_id': [(6, 0, [cls.env.ref(MANAGER).id])]})
        cls.viewer = Users.create({'name': '控台檢視', 'login': 'console_viewer_h', 'tz': 'Asia/Taipei',
                                   'groups_id': [(6, 0, [cls.env.ref(VIEWER).id])]})
        # 自己的來源（不碰模組資料建的那一筆：控台庫可能已有真資料）
        Source = cls.env['console.health.source']
        cls.source = Source.create({'name': '測試來源', 'code': 'test_src', 'sequence': 90})
        cls.other = Source.create({'name': '別的來源', 'code': 'test_other', 'sequence': 91})

    # ── 工具 ───────────────────────────────────────────────────────────
    def _replace(self, payload, source=None, user=None):
        result = (source or self.source).with_user(user or self.puller).replace_health(payload)
        self.env.invalidate_all()
        return result

    def _state(self, source=None):
        """這個來源現在存了什麼：(站台, 燈號, 明細, 模組)，每一種都是可以整個拿來比的 dict。"""
        source = source or self.source
        self.env.invalidate_all()
        sites = source.site_ids
        return (
            {site.name: (site.db_name, site.kind, site.sequence, site.db_size_mb) for site in sites},
            {(light.site_id.name, light.category): (light.level, light.value, light.note or False)
             for light in sites.light_ids},
            {(finding.site_id.name, finding.category, finding.title): finding.message or False
             for finding in sites.finding_ids},
            {module.name: (module.disk_version, module.installs) for module in source.module_ids},
        )

    def _seed(self):
        """先放一份：jt（版本紅、有兩筆明細）、golden（範本庫），1 個模組。之後的拒寫要保留它。"""
        payload = make_payload(
            [make_site('jt', sequence=1), make_site('golden', kind='template', sequence=9)],
            make_lights('jt', version=('danger', '2 個沒升', '庫裡跟線上程式不一樣的模組')) + make_lights('golden'),
            [make_finding('jt', 'version', 'mod_a', 'jt 庫裡 1.0；線上程式 1.1'),
             make_finding('jt', 'version', 'mod_b')],
            [make_module('mod_a', installs=(('jt', '18.0.1.0.0'), ('golden', False)))])
        self.assertEqual(self._replace(payload),
                         {'ok': True, 'sites': 2, 'lights': 18, 'findings': 2, 'modules': 1, 'new_red': []})
        return self._state()

    def _good(self):
        """一份合格的資料（被拒的案例都從這份改一個地方）。"""
        return make_payload([make_site('th'), make_site('hj')],
                            findings=[make_finding('th', 'web', '登入頁', '回 502')],
                            modules=[make_module('mod_x', installs=(('th', '18.0.1.0.0'), ('hj', False)))])

    def _assert_rejected(self, payload, needle, before):
        result = self._replace(payload)
        self.assertIs(result['ok'], False, needle)
        self.assertIn(needle, result['reason'])
        self.assertEqual(self._state(), before, f'拒寫時舊資料原封保留（{needle}）')
        self.assertEqual(self.source.last_failure_reason, result['reason'], '拒寫原因記在來源上')
        return result

    def _site(self, name, source=None):
        site = (source or self.source).site_ids.filtered(lambda row: row.name == name)
        self.assertEqual(len(site), 1, name)
        return site

    # ── 模組資料 ────────────────────────────────────────────────────────
    def test_module_data_measure_source_only(self):
        source = self.env.ref('construction_console.health_source_measure')
        self.assertEqual(source.code, 'measure')
        others = self.env['console.health.source'].search([('id', 'not in', (self.source | self.other).ids)])
        self.assertEqual(others, source, '模組只建一個來源：正式站主機量測')

    # ── 整批替換 ────────────────────────────────────────────────────────
    def test_replace_success_replaces_whole_set(self):
        self._seed()
        self.assertEqual(self._replace(self._good())['ok'], True)
        sites, lights, findings, modules = self._state()
        self.assertEqual(sites, {'th': ('db_th', 'site', 10, 0), 'hj': ('db_hj', 'site', 10, 0)}, '舊的兩站整批換掉，不是附加')
        self.assertEqual(set(lights), {(site, category) for site in ('th', 'hj') for category in CATEGORIES})
        self.assertEqual(findings, {('th', 'web', '登入頁'): '回 502'})
        self.assertEqual(modules, {'mod_x': ('18.0.1.0.0', [['th', '18.0.1.0.0'], ['hj', False]])})
        self.assertEqual(self.source.data_computed_at, fields.Datetime.to_datetime(COMPUTED_AT))
        self.assertEqual(self.source.pull_state, 'ok')

    def test_other_source_not_touched(self):
        self._seed()
        self.assertEqual(self._replace(self._good(), source=self.other)['ok'], True)
        before = self._state()
        self.assertEqual(self._replace(make_payload([make_site('qy')], modules=[
            make_module('mod_y', installs=(('qy', False),))], computed_at=COMPUTED_AT_2), source=self.other)['ok'], True)
        self.assertEqual(self._state(), before, '換另一個來源，這個來源的資料不動')

    def test_good_payload_is_really_good(self):
        """被拒的案例都是從 _good() 改一個地方：先確認它本身是合格的。"""
        self.assertEqual(self._replace(self._good())['ok'], True)

    def test_counts_must_match(self):
        before = self._seed()
        for key in ('site_count', 'light_count', 'finding_count', 'module_count'):
            payload = self._good()
            payload[key] += 1
            self._assert_rejected(payload, '筆數不符', before)
        payload = self._good()
        payload['site_count'] = -1
        self._assert_rejected(payload, '不是非負整數', before)

    def test_zero_sites_rejected(self):
        before = self._seed()
        self._assert_rejected(make_payload([]), '0 站', before)

    def test_modules_drop_to_zero_rejected(self):
        before = self._seed()
        self._assert_rejected(make_payload([make_site('th')]), '變成 0', before)
        # 從來沒有模組時，0 個不擋（第一次量測、或只看站台）
        self.assertEqual(self._replace(make_payload([make_site('th')]), source=self.other)['ok'], True)

    def test_bad_payload_keys_and_types_rejected(self):
        before = self._seed()
        payload = self._good()
        payload['cards'] = []
        self._assert_rejected(payload, '鍵不符', before)
        self._assert_rejected(['不是物件'], '鍵不符', before)
        payload = self._good()
        payload['computed_at'] = '昨天'
        self._assert_rejected(payload, 'computed_at', before)
        payload = self._good()
        payload['lights'] = '不是清單'
        self._assert_rejected(payload, '必須都是清單', before)
        cases = (
            ('sites', 0, dict(make_site('th'), extra=1), '鍵不符'),
            ('sites', 0, dict(make_site('th'), sequence='1'), 'sequence'),
            ('sites', 0, dict(make_site('th'), db_size_mb='1 GB'), 'db_size_mb'),
            ('sites', 0, {key: value for key, value in make_site('th').items() if key != 'db_size_mb'}, '鍵不符'),
            ('lights', 0, dict(make_light('th', 'web'), value=''), 'value'),
            ('lights', 0, dict(make_light('th', 'web'), note=3), 'note'),
            ('findings', 0, dict(make_finding('th', 'web', '登入頁'), title=False), 'title'),
            ('modules', 0, dict(make_module('mod_x'), installs='不是清單'), 'installs'),
            ('modules', 0, dict(make_module('mod_x'), disk_version=18), 'disk_version'),
        )
        for key, index, row, needle in cases:
            payload = self._good()
            payload[key][index] = row
            self._assert_rejected(payload, needle, before)

    def test_unknown_kind_category_level_rejected(self):
        before = self._seed()
        payload = self._good()
        payload['sites'][0]['kind'] = 'mystery'
        self._assert_rejected(payload, '種類不認得', before)
        payload = self._good()
        payload['lights'][0]['category'] = 'weather'
        self._assert_rejected(payload, '類別不認得', before)
        payload = self._good()
        payload['lights'][0]['level'] = 'purple'
        self._assert_rejected(payload, '燈號的值不認得', before)
        payload = self._good()
        payload['findings'][0]['category'] = 'weather'
        self._assert_rejected(payload, '類別不認得', before)

    def test_each_site_needs_all_its_lights(self):
        """每站該有的燈要齊全：少一顆、多一顆同類的都拒（畫面一格一顆燈，缺了會讓人以為那一類正常）。"""
        before = self._seed()
        for category, label in (('backup', '備份'), ('error', '錯誤')):
            payload = self._good()
            payload['lights'] = [light for light in payload['lights']
                                 if (light['site'], light['category']) != ('hj', category)]
            payload['light_count'] = len(payload['lights'])
            result = self._assert_rejected(payload, '該有的燈要齊全', before)
            self.assertIn(f'hj 少了{label}', result['reason'])
        payload = self._good()
        payload['lights'].append(make_light('th', 'key', 'danger', '已過期'))
        payload['light_count'] += 1
        self._assert_rejected(payload, '出現多次', before)
        payload = self._good()
        payload['lights'].append(make_light('nowhere', 'web'))
        payload['light_count'] += 1
        self._assert_rejected(payload, '燈號指到不存在的站', before)

    def test_findings_must_point_to_a_site(self):
        before = self._seed()
        payload = self._good()
        payload['findings'].append(make_finding('nowhere', 'web', 'x'))
        payload['finding_count'] += 1
        self._assert_rejected(payload, '明細指到不存在的站', before)

    # ── 主機卡 ──────────────────────────────────────────────────────────
    def _with_host(self):
        """_good() 再加一張主機卡（排第一）。"""
        payload = self._good()
        payload['sites'].insert(0, make_site('主機', kind='host', sequence=0, db_name='(host)'))
        payload['lights'] = make_lights('主機', 'host', disk=('warning', '已用 85%')) + payload['lights']
        payload['site_count'], payload['light_count'] = len(payload['sites']), len(payload['lights'])
        return payload

    def test_host_card_accepted_and_kept_out_of_module_columns(self):
        """主機卡兩顆燈（磁碟、資料庫）；模組版本對照一庫一欄，主機卡不是庫、不在欄裡。"""
        self.assertEqual(self._replace(self._with_host())['ok'], True)
        sites, lights, _findings, modules = self._state()
        self.assertEqual(sites['主機'], ('(host)', 'host', 0, 0))
        self.assertEqual({category for site, category in lights if site == '主機'}, set(HOST_CATEGORIES))
        self.assertEqual(modules, {'mod_x': ('18.0.1.0.0', [['th', '18.0.1.0.0'], ['hj', False]])})
        payload = self._with_host()
        payload['modules'][0]['installs'].insert(0, {'site': '主機', 'version': False})
        self._assert_rejected(payload, '主機卡除外', self._state())

    def test_host_and_site_lights_must_fit_their_kind(self):
        """主機卡只有磁碟、資料庫；站台沒有這兩類；主機卡最多一張、不能只有主機卡、庫大小不能是負的。"""
        before = self._seed()
        payload = self._with_host()
        payload['lights'] = [light for light in payload['lights'] if light['category'] != 'database']
        payload['light_count'] = len(payload['lights'])
        self.assertIn('主機 少了資料庫', self._assert_rejected(payload, '該有的燈要齊全', before)['reason'])
        payload = self._with_host()
        payload['lights'].append(make_light('th', 'disk'))
        payload['light_count'] += 1
        self._assert_rejected(payload, '跟站的種類不合', before)
        payload = self._with_host()
        payload['lights'].append(make_light('主機', 'web'))
        payload['light_count'] += 1
        self._assert_rejected(payload, '跟站的種類不合', before)
        payload = self._with_host()
        payload['findings'].append(make_finding('th', 'database', 'x'))
        payload['finding_count'] += 1
        self._assert_rejected(payload, '明細的類別跟站的種類不合', before)
        payload = self._with_host()
        payload['sites'].append(make_site('主機2', kind='host', db_name='(host2)'))
        payload['lights'] += make_lights('主機2', 'host')
        payload['site_count'], payload['light_count'] = len(payload['sites']), len(payload['lights'])
        self._assert_rejected(payload, '主機卡最多 1 張', before)
        only_host = make_payload([make_site('主機', kind='host', db_name='(host)')],
                                 modules=[make_module('mod_a')])     # 有模組：確定是「只有主機卡」擋的，不是模組變 0
        self._assert_rejected(only_host, '只有主機卡', before)
        payload = self._good()
        payload['sites'][0]['db_size_mb'] = -1
        self._assert_rejected(payload, '庫大小是負的', before)

    def test_host_card_shown(self):
        """主機卡：總燈只看自己的兩顆；站台那九類在主機卡上是灰、沒有字；標題旁不寫庫大小。"""
        self.assertEqual(self._replace(self._with_host())['ok'], True)
        host = self._site('主機').with_user(self.viewer)
        self.assertEqual((host.overall_level, host.overall_value), ('warning', '注意 1'))
        self.assertEqual((host.disk_level, host.disk_value), ('warning', '已用 85%'))
        self.assertEqual((host.database_level, host.database_value), ('ok', OK_TEXT))
        self.assertEqual({(host[f'{c}_level'], host[f'{c}_value']) for c in CATEGORIES}, {('muted', False)})
        self.assertFalse(host.db_size_text)
        th = self._site('th').with_user(self.viewer)
        self.assertEqual({(th[f'{c}_level'], th[f'{c}_value']) for c in HOST_CATEGORIES}, {('muted', False)},
                         '站台上沒有磁碟、資料庫')
        self.assertEqual(self.source.site_ids.mapped('name')[0], '主機', '主機卡排第一')

    def test_db_size_text(self):
        """卡片標題旁的庫大小：1 GB 以上寫 GB（一位小數），以下寫 MB，沒量到不寫。"""
        payload = make_payload([make_site('a', db_size_mb=1536), make_site('b', db_size_mb=800),
                                make_site('c', db_size_mb=1024), make_site('d')])
        self.assertEqual(self._replace(payload)['ok'], True)
        shown = {name: self._site(name).with_user(self.viewer).db_size_text for name in 'abcd'}
        self.assertEqual(shown, {'a': '庫 1.5 GB', 'b': '庫 800 MB', 'c': '庫 1.0 GB', 'd': False})

    def test_duplicate_site_rejected(self):
        before = self._seed()
        payload = self._good()
        payload['sites'][1]['name'] = 'th'
        self._assert_rejected(payload, '重複', before)
        payload = self._good()
        payload['sites'][1]['db_name'] = 'db_th'
        self._assert_rejected(payload, '重複', before)

    def test_module_columns_must_match_sites(self):
        """模組版本對照一站一欄：每一列的站台要跟站台清單一樣、順序也一樣。"""
        before = self._seed()
        for installs in ((('hj', False), ('th', False)), (('th', False),), (('th', False), ('hj', False), ('qy', False))):
            payload = self._good()
            payload['modules'].append(make_module('mod_z', installs=installs))
            payload['module_count'] += 1
            self._assert_rejected(payload, '站台要跟站台清單相同', before)
        payload = self._good()
        payload['modules'].append(make_module('mod_x', installs=(('th', False), ('hj', False))))
        payload['module_count'] += 1
        self._assert_rejected(payload, 'name 重複', before)

    def test_nul_and_too_long_rejected(self):
        """資料庫收不下的字（NUL）、超過上限的長度：先拒，不讓交易寫到一半才炸。"""
        before = self._seed()
        payload = self._good()
        payload['findings'][0]['message'] = '前\x00後'
        self._assert_rejected(payload, 'message', before)
        payload = self._good()
        payload['lights'][0]['value'] = '字' * 201
        self._assert_rejected(payload, '太長', before)
        payload = self._good()
        payload['findings'][0]['title'] = '字' * 201
        self._assert_rejected(payload, '太長', before)
        payload = self._good()
        payload['findings'][0]['message'] = '字' * 2001
        self._assert_rejected(payload, 'message', before)

    def test_replace_is_one_transaction(self):
        """建新資料途中出錯 → 刪掉的舊站台、燈號、明細也回來（同一個交易）。"""
        before = self._seed()
        Finding = type(self.env['console.site.finding'])

        # 用一般函式，不用 MagicMock（原因見 test_console_snapshot.test_replace_is_one_transaction）
        def broken_create(model, vals_list):
            raise RuntimeError('寫到一半')
        with patch.object(Finding, 'create', broken_create), self.assertRaises(RuntimeError):
            self.source.with_user(self.puller).replace_health(self._good())
        self.assertEqual(self._state(), before)

    # ── 誰能寫 ─────────────────────────────────────────────────────────
    def test_only_puller_can_write(self):
        empty = self._state()
        for user in (self.manager, self.viewer):
            with self.assertRaises(AccessError, msg=user.login) as ctx:
                self.source.with_user(user).replace_health(self._good())
            self.assertIn('控台拉資料', str(ctx.exception))
            with self.assertRaises(AccessError, msg=user.login):
                self.source.with_user(user).sudo().replace_health(self._good())
            with self.assertRaises(AccessError, msg=user.login):
                self.source.with_user(user).record_pull_failure('假的失敗')
        self.assertEqual(self._state(), empty)
        self.assertFalse(self.source.last_failure_at)
        # 放行的方向：拉資料帳號寫得進去
        self.assertEqual(self._replace(self._good())['ok'], True)

    def test_tables_read_only_for_everyone(self):
        """五張表所有帳號只能讀（拉資料帳號也只能走方法）。"""
        self._seed()
        site = self._site('jt')
        records = ((self.source, {'name': 'x'}), (site, {'name': 'x'}), (site.light_ids[:1], {'value': 'x'}),
                   (site.finding_ids[:1], {'title': 'x'}), (self.source.module_ids[:1], {'disk_version': 'x'}))
        creates = (('console.health.source', {'name': 'x', 'code': 'x'}),
                   ('console.site', {'source_id': self.source.id, 'name': 'x', 'db_name': 'x'}),
                   ('console.site.light', {'site_id': site.id, 'category': 'web', 'level': 'ok'}),
                   ('console.site.finding', {'site_id': site.id, 'category': 'web', 'title': 'x'}),
                   ('console.module.version', {'source_id': self.source.id, 'name': 'x'}))
        for user in (self.manager, self.puller, self.viewer):
            for record, vals in records:
                mine = record.with_user(user)
                self.assertTrue(mine.read(['display_name']), f'{user.login} 讀得到 {record._name}')
                with self.assertRaises(AccessError, msg=f'{user.login} write {record._name}'):
                    mine.write(vals)
                with self.assertRaises(AccessError, msg=f'{user.login} unlink {record._name}'):
                    mine.unlink()
            for model, vals in creates:
                with self.assertRaises(AccessError, msg=f'{user.login} create {model}'):
                    self.env[model].with_user(user).create(vals)

    def test_record_pull_failure_keeps_data(self):
        before = self._seed()
        self.assertTrue(self.source.with_user(self.puller).record_pull_failure('量測檔太舊'))
        self.assertEqual(self._state(), before)
        self.assertEqual(self.source.last_failure_reason, '量測檔太舊')
        self.assertEqual(self.source.pull_state, 'failed')
        with self.assertRaises(ValidationError):
            self.source.with_user(self.puller).record_pull_failure('')

    # ── 畫面上顯示什麼 ──────────────────────────────────────────────────
    def _shown(self, name):
        self.env.invalidate_all()
        site = self._site(name).with_user(self.viewer)
        return {category: (site[f'{category}_level'], site[f'{category}_value']) for category in CATEGORIES}

    def test_nine_lights_shown_per_category(self):
        self._seed()
        self.assertEqual(self._shown('jt'), {
            'web': ('ok', OK_TEXT), 'version': ('danger', '2 個沒升'), 'data': ('ok', OK_TEXT),
            'key': ('ok', OK_TEXT), 'project': ('ok', OK_TEXT), 'backup': ('ok', OK_TEXT),
            'cert': ('ok', OK_TEXT), 'cron': ('ok', OK_TEXT), 'error': ('ok', OK_TEXT)})
        jt = self._site('jt').with_user(self.viewer)
        self.assertEqual((jt.overall_level, jt.overall_value, jt.is_stale, jt.note), ('danger', '異常 1', False, False))

    def test_overall_takes_the_worst_and_ignores_grey(self):
        cases = (
            ({}, ('ok', '正常')),
            ({'key': ('warning', '還剩 20 天')}, ('warning', '注意 1')),
            ({'web': ('danger', '回 502'), 'version': ('danger', '1 個沒升'), 'key': ('warning', '還剩 20 天')},
             ('danger', '異常 2｜注意 1')),
            ({'backup': ('muted', '未量'), 'data': ('muted', '不拉')}, ('ok', '正常')),
            ({category: ('muted', '不適用') for category in CATEGORIES}, ('muted', '未量')),
        )
        for index, (custom, want) in enumerate(cases):
            name = f's{index}'
            payload = make_payload([make_site(name)], make_lights(name, **custom), computed_at=COMPUTED_AT_2)
            self.assertEqual(self._replace(payload, source=self.other)['ok'], True)
            site = self._site(name, source=self.other).with_user(self.viewer)
            self.assertEqual((site.overall_level, site.overall_value), want, custom)

    def test_stale_turns_grey(self):
        """超過 26 小時沒有新的量測：每顆燈與總燈全部變灰（字還在），提醒寫出最後一次量測的時間。"""
        self._seed()
        now = fields.Datetime.now()
        self.source.sudo().write({'last_success_at': now - timedelta(hours=HOURS_JUST_FRESH)})
        self.assertEqual(self._shown('jt')['version'], ('danger', '2 個沒升'))
        self.source.sudo().write({'last_success_at': now - timedelta(hours=HOURS_LONG_AGO)})
        shown = self._shown('jt')
        self.assertEqual({level for level, _value in shown.values()}, {'muted'})
        self.assertEqual(shown['version'][1], '2 個沒升', '字還在（只是變灰）')
        jt = self._site('jt').with_user(self.viewer)
        self.assertEqual((jt.overall_level, jt.overall_value, jt.is_stale), ('muted', '過時', True))
        self.assertIn('量測過時', jt.note)
        self.assertIn(COMPUTED_AT_TAIPEI, jt.note, '照看的人的時區寫出最後一次量測')

    def test_failed_measure_keeps_lights_and_says_so(self):
        """上次量測失敗：舊燈號照常顯示（還在 26 小時內），提醒寫出失敗原因的第一行。"""
        self._seed()
        self.source.with_user(self.puller).record_pull_failure('量測檔太舊\n第二行細節')
        self.assertEqual(self._shown('jt')['version'], ('danger', '2 個沒升'))
        jt = self._site('jt').with_user(self.viewer)
        self.assertIn('量測檔太舊', jt.note)
        self.assertNotIn('第二行細節', jt.note)

    def test_tenant_linked_by_db_name(self):
        self._seed()
        tenant = self.env['console.tenant'].create({'name': '測試站', 'db_name': 'db_jt'})
        self.env.invalidate_all()
        self.assertEqual(self._site('jt').tenant_id, tenant)
        self.assertFalse(self._site('golden').tenant_id)

    def test_order(self):
        """站台照量測的順序；一站的燈照類別的順序。"""
        payload = make_payload([make_site('late', sequence=5), make_site('early', sequence=1)])
        self.assertEqual(self._replace(payload)['ok'], True)
        self.assertEqual(self.source.site_ids.mapped('name'), ['early', 'late'])
        self.assertEqual(tuple(self._site('early').light_ids.mapped('category')), CATEGORIES)

    # ── 點小燈開什麼 ────────────────────────────────────────────────────
    def test_light_click_opens_its_findings(self):
        self._seed()
        jt = self._site('jt').with_user(self.viewer)
        action = jt.action_open_version()
        self.assertEqual((action['res_model'], action['name'], action['display_name']),
                         ('console.site.finding', 'jt：版本', 'jt：版本'), '清單的抬頭（麵包屑）是站名＋類別')
        opened = self.env['console.site.finding'].with_user(self.viewer).search(action['domain'])
        self.assertEqual({(f.site_id.name, f.category, f.title) for f in opened},
                         {('jt', 'version', 'mod_a'), ('jt', 'version', 'mod_b')}, '只開這一站這一類的明細，不多不少')

    def test_light_without_findings_says_what_it_shows(self):
        self._seed()
        jt = self._site('jt').with_user(self.viewer)
        for method in ('action_open_web', 'action_open_data', 'action_open_key', 'action_open_project',
                       'action_open_backup', 'action_open_cert', 'action_open_cron', 'action_open_error'):
            action = getattr(jt, method)()
            self.assertEqual((action['type'], action['tag']), ('ir.actions.client', 'display_notification'), method)
            self.assertIn(OK_TEXT, action['params']['message'])
            self.assertTrue(action['params']['title'].startswith('jt：'))

    def test_new_lights_open_their_findings(self):
        """這一段新加的五類（憑證、排程、錯誤、磁碟、資料庫）點下去也是只開那一站那一類。"""
        payload = self._with_host()
        payload['findings'] += [make_finding('th', 'cron', '郵件排程', '拖了 3 小時'),
                                make_finding('th', 'error', 'odoo.http', '昨天 4 筆'),
                                make_finding('主機', 'disk', '/data', '已用 85%')]
        payload['finding_count'] = len(payload['findings'])
        self.assertEqual(self._replace(payload)['ok'], True)
        for name, method, want in (('th', 'action_open_cron', {('th', 'cron', '郵件排程')}),
                                   ('th', 'action_open_error', {('th', 'error', 'odoo.http')}),
                                   ('主機', 'action_open_disk', {('主機', 'disk', '/data')})):
            action = getattr(self._site(name).with_user(self.viewer), method)()
            opened = self.env['console.site.finding'].with_user(self.viewer).search(action['domain'])
            self.assertEqual({(f.site_id.name, f.category, f.title) for f in opened}, want, method)
        action = self._site('主機').with_user(self.viewer).action_open_database()
        self.assertEqual((action['tag'], action['params']['title']), ('display_notification', '主機：資料庫'))

    # ── 畫面與選單 ──────────────────────────────────────────────────────
    def test_views_load_for_viewer(self):
        self._seed()
        Site = self.env['console.site'].with_user(self.viewer)
        views = Site.get_views([(False, 'list'), (False, 'form'), (False, 'search')])['views']
        for category in ALL_CATEGORIES:
            # 首頁（client action）點一格就是呼叫這個方法；清單一欄一顆燈
            self.assertTrue(callable(getattr(Site, f'action_open_{category}')), category)
            self.assertIn(f'name="{category}_value"', views['list']['arch'])
            self.assertIn(f'name="{category}_level"', views['list']['arch'])
        for needle in ('name="overall_value"', 'name="note"', 'name="db_size_text"', 'name="is_stale"'):
            self.assertIn(needle, views['list']['arch'])
        for needle in ('name="light_ids"', 'name="finding_ids"', 'name="tenant_id"'):
            self.assertIn(needle, views['form']['arch'])
        Finding = self.env['console.site.finding'].with_user(self.viewer)
        Finding.get_views([(False, 'list'), (False, 'form'), (False, 'search')])
        self.env['console.health.source'].with_user(self.viewer).get_views([(False, 'form')])
        # 清單真的讀得到每一列要顯示的欄位
        names = ['name', 'kind', 'is_stale', 'note', 'overall_level', 'overall_value', 'db_size_text'] + [
            f'{category}_{part}' for category in ALL_CATEGORIES for part in ('level', 'value')]
        rows = Site.search_read([('source_id', '=', self.source.id)], names)
        self.assertEqual([row['name'] for row in rows], ['jt', 'golden'])

    def test_menus(self):
        """控台 › 站台健康｜模組版本對照｜換版紀錄｜工程總覽｜客戶使用度｜每週摘要｜租戶｜量測狀態。"""
        root = self.env.ref('construction_console.menu_console_root')
        xmlids = ('menu_console_site', 'menu_console_module_matrix', 'menu_console_version_history',
                  'menu_console_project', 'menu_console_usage', 'menu_console_weekly', 'menu_console_tenant',
                  'menu_console_measure_source')
        menus = [self.env.ref(f'construction_console.{xmlid}') for xmlid in xmlids]
        ordered = self.env['ir.ui.menu'].search([('parent_id', '=', root.id)])
        self.assertEqual(list(ordered), menus, '控台底下就這八個，照這個順序')
        board = self.env.ref('construction_console.action_console_site_board')
        self.assertEqual(menus[0].action, board, '站台健康開的是三種長相的首頁')
        self.assertEqual(board.tag, 'construction_console.site_health_board')
        site_list = self.env.ref('construction_console.action_console_site')
        self.assertEqual((site_list.res_model, site_list.view_mode), ('console.site', 'list,form'),
                         '首頁的「清單」鈕開這裡；舊的看板拿掉了')
        self.assertFalse(self.env.ref('construction_console.view_console_site_kanban', raise_if_not_found=False))
        history = self.env.ref('construction_console.action_console_version_history')
        self.assertEqual((menus[2].action, history.tag), (history, 'construction_console.version_history'))
        measure = self.env.ref('construction_console.health_source_measure')
        for menu in (menus[1], menus[7]):
            self.assertEqual((menu.action.res_model, menu.action.res_id), ('console.health.source', measure.id),
                             menu.name)
