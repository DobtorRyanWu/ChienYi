# -*- coding: utf-8 -*-
"""站台健康頁（檢查表／待處理／站卡三種長相共用）的資料：console.site.get_board()。

斷言打在畫面上看得到的東西：有哪幾站、照什麼順序、每一格的燈號與字、說明與第一筆明細、
幾顆紅幾顆黃、最上面的提醒；以及誰讀得到。
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

from .test_console_health import (
    CATEGORIES, COMPUTED_AT_TAIPEI, HOST_CATEGORIES, HOURS_LONG_AGO, MANAGER, PULLER, VIEWER,
    make_finding, make_lights, make_payload, make_site,
)

SOURCE_CODE = 'test_board'
BOARD_KEYS = {'computed_at', 'state', 'stale', 'note', 'host', 'sites', 'counts', 'categories'}
ROW_KEYS = {'id', 'name', 'kind', 'db_name', 'subtitle', 'db_size_text', 'overall_level', 'overall_value',
            'danger_count', 'warning_count', 'lights', 'growth_text', 'stale', 'phase', 'phase_text'}
CELL_KEYS = {'category', 'label', 'level', 'value', 'note', 'finding_count', 'first_finding', 'streak_days'}
SITE_LABELS = ('網頁', '版本', '資料', '金鑰', '工程', '備份', '憑證', '排程', '錯誤')


@tagged('post_install', '-at_install', 'construction_console')
class TestConsoleBoard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.puller = Users.create({'name': '拉資料', 'login': 'console_puller_b',
                                   'groups_id': [(6, 0, [cls.env.ref(PULLER).id])]})
        cls.viewer = Users.create({'name': '控台檢視', 'login': 'console_viewer_b', 'tz': 'Asia/Taipei',
                                   'groups_id': [(6, 0, [cls.env.ref(VIEWER).id])]})
        cls.manager = Users.create({'name': '控台管理', 'login': 'console_manager_b',
                                    'groups_id': [(6, 0, [cls.env.ref(MANAGER).id])]})
        cls.outsider = Users.create({'name': '一般員工', 'login': 'console_outsider_b',
                                     'groups_id': [(6, 0, [cls.env.ref('base.group_user').id])]})
        cls.source = cls.env['console.health.source'].create({'name': '測試來源', 'code': SOURCE_CODE})

    def _board(self, user=None):
        self.env.invalidate_all()
        return self.env['console.site'].with_user(user or self.viewer).get_board(SOURCE_CODE)

    def _seed(self):
        """主機＋jt（版本紅、金鑰黃，有說明與兩筆明細）＋golden（範本庫，全綠）。"""
        sites = [make_site('golden', kind='template', sequence=20, db_size_mb=82),
                 make_site('jt', sequence=10, db_size_mb=597),
                 make_site('主機', kind='host', sequence=0, db_name='(host)')]
        lights = (make_lights('jt', version=('danger', '2 個沒升', '庫裡跟線上程式不一樣的模組\n第二行'),
                              key=('warning', '還剩 20 天'))
                  + make_lights('golden', kind='template')
                  + make_lights('主機', kind='host', disk=('ok', '已用 33%')))
        findings = [make_finding('jt', 'version', 'mod_b', 'jt 庫裡 2.48；線上程式 2.49'),
                    make_finding('jt', 'version', 'mod_a', 'jt 庫裡 1.0；線上程式 1.1\n第二行細節'),
                    make_finding('主機', 'database', 'jt', '庫 597 MB')]
        result = self.source.with_user(self.puller).replace_health(make_payload(sites, lights, findings))
        self.assertTrue(result['ok'], result)

    def test_shape_and_order(self):
        """主機另外放；站台照量測的順序；每一格照類別的順序、帶中文名稱。"""
        self._seed()
        board = self._board()
        self.assertEqual(set(board), BOARD_KEYS)
        self.assertEqual(board['host']['name'], '主機')
        self.assertEqual([cell['category'] for cell in board['host']['lights']], list(HOST_CATEGORIES))
        self.assertEqual([row['name'] for row in board['sites']], ['jt', 'golden'], '主機不在站台清單裡')
        self.assertEqual([(row['name'], row['kind']) for row in board['sites']], [('jt', 'site'), ('golden', 'template')])
        jt = board['sites'][0]
        self.assertEqual(set(jt), ROW_KEYS)
        self.assertEqual([cell['category'] for cell in jt['lights']], list(CATEGORIES))
        self.assertEqual([cell['label'] for cell in jt['lights']], list(SITE_LABELS))
        self.assertEqual(set(jt['lights'][0]), CELL_KEYS)
        self.assertEqual([(c['code'], c['label']) for c in board['categories']], list(zip(CATEGORIES, SITE_LABELS)))
        self.assertEqual((jt['db_size_text'], board['sites'][1]['db_size_text']), ('庫 597 MB', '庫 82 MB'))
        self.assertEqual(board['host']['db_size_text'], '', '主機沒有庫大小')

    def test_cells_counts_notes_and_first_finding(self):
        """每一格：燈號、字、說明（只留第一行）、明細筆數與第一筆（照對象排序、只留訊息第一行）。"""
        self._seed()
        board = self._board()
        jt = {cell['category']: cell for cell in board['sites'][0]['lights']}
        self.assertEqual((jt['version']['level'], jt['version']['value']), ('danger', '2 個沒升'))
        self.assertEqual(jt['version']['note'], '庫裡跟線上程式不一樣的模組')
        self.assertEqual(jt['version']['finding_count'], 2)
        self.assertEqual(jt['version']['first_finding'], 'mod_a：jt 庫裡 1.0；線上程式 1.1')
        self.assertEqual((jt['key']['level'], jt['key']['value'], jt['key']['note']), ('warning', '還剩 20 天', ''))
        self.assertEqual((jt['web']['level'], jt['web']['finding_count'], jt['web']['first_finding']), ('ok', 0, ''))
        row = board['sites'][0]
        self.assertEqual((row['overall_level'], row['overall_value']), ('danger', '異常 1｜注意 1'))
        self.assertEqual((row['danger_count'], row['warning_count']), (1, 1))
        self.assertEqual(board['counts'], {'danger': 1, 'warning': 0, 'ok': 1, 'muted': 0}, '主機不算在幾站裡')
        host = {cell['category']: cell for cell in board['host']['lights']}
        self.assertEqual((host['disk']['value'], host['database']['finding_count']), ('已用 33%', 1))
        self.assertEqual(board['computed_at'], COMPUTED_AT_TAIPEI, '照看的人的時區')
        self.assertEqual((board['state'], board['stale'], board['note']), ('ok', False, False))

    def test_subtitle_is_tenant_host_or_kind(self):
        """站名下面那一行：有登錄租戶就寫它的網址（只留主機名稱），範本庫寫「範本庫」，其他空白。"""
        self._seed()
        self.env['console.tenant'].create({'name': '測試站', 'db_name': 'db_jt', 'url': 'https://jt.example.tw/'})
        board = self._board()
        self.assertEqual([row['subtitle'] for row in board['sites']], ['jt.example.tw', '範本庫'])

    def test_stale_mutes_every_cell_and_says_so(self):
        """超過 26 小時沒有新的量測：每一格與總燈變灰（字還在），最上面的提醒寫出最後一次量測。"""
        self._seed()
        self.source.sudo().write({'last_success_at': fields.Datetime.now() - timedelta(hours=HOURS_LONG_AGO)})
        board = self._board()
        cells = [cell for row in board['sites'] + [board['host']] for cell in row['lights']]
        self.assertEqual({cell['level'] for cell in cells}, {'muted'})
        jt = board['sites'][0]
        self.assertEqual(jt['lights'][1]['value'], '2 個沒升', '字還在')
        self.assertEqual((jt['overall_level'], jt['danger_count'], jt['warning_count']), ('muted', 0, 0))
        self.assertEqual(board['counts'], {'danger': 0, 'warning': 0, 'ok': 0, 'muted': 2})
        self.assertTrue(board['stale'])
        self.assertIn('量測過時', board['note'])
        self.assertIn(COMPUTED_AT_TAIPEI, board['note'])

    def test_failed_measure_note(self):
        """上次量測失敗：燈照舊（還沒過時），提醒寫失敗原因的第一行。"""
        self._seed()
        self.source.with_user(self.puller).record_pull_failure('量測檔太舊\n第二行細節')
        board = self._board()
        self.assertEqual(board['sites'][0]['overall_level'], 'danger')
        self.assertIn('量測檔太舊', board['note'])
        self.assertNotIn('第二行細節', board['note'])

    def test_empty(self):
        """還沒量過：沒有站、沒有主機、沒有量測時間；畫面顯示「還沒有量測資料」。"""
        board = self._board()
        self.assertEqual((board['sites'], board['host'], board['computed_at']), ([], False, False))
        self.assertEqual((board['state'], board['stale']), ('never', True))
        self.assertEqual(board['counts'], {'danger': 0, 'warning': 0, 'ok': 0, 'muted': 0})
        unknown = self.env['console.site'].with_user(self.viewer).get_board('no_such_source')
        self.assertEqual((unknown['sites'], unknown['host'], unknown['state']), ([], False, 'never'))

    def test_only_console_users_can_read(self):
        """控台檢視、控台管理讀得到；沒有控台權限的員工讀不到。"""
        self._seed()
        self.assertEqual(len(self._board(self.manager)['sites']), 2)
        with self.assertRaises(AccessError):
            self._board(self.outsider)

    def test_light_click_methods_exist_for_every_cell(self):
        """畫面點一格會呼叫 action_open_<類別>：每一類都要有，而且回傳的是動作。"""
        self._seed()
        board = self._board()
        Site = self.env['console.site'].with_user(self.viewer)
        for row in board['sites'] + [board['host']]:
            site = Site.browse(row['id'])
            for cell in row['lights']:
                action = getattr(site, f"action_open_{cell['category']}")()
                self.assertIn(action['type'], ('ir.actions.act_window', 'ir.actions.client'), cell['category'])
                if cell['finding_count']:
                    self.assertEqual(action['type'], 'ir.actions.act_window')
                    found = self.env['console.site.finding'].with_user(self.viewer).search(action['domain'])
                    self.assertEqual(len(found), cell['finding_count'], (row['name'], cell['category']))
