# -*- coding: utf-8 -*-
"""模組版本對照：跟站台健康一起整批寫進來、每一格的版號與顏色、整頁的 HTML（跳脫）、誰能改。

斷言打在看得到的結果：存了哪幾個模組、對照表每一格的版號與狀態、HTML 裡的字與上色的格數、被拒＋訊息。
"""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

from .test_console_health import (
    COMPUTED_AT, COMPUTED_AT_2, COMPUTED_AT_TAIPEI, MANAGER, PULLER, VIEWER, make_module, make_payload, make_site,
)

SITES = ('jt', 'th', 'golden')


@tagged('post_install', '-at_install', 'construction_console')
class TestConsoleModuleVersion(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.puller = Users.create({'name': '拉資料', 'login': 'console_puller_m',
                                   'groups_id': [(6, 0, [cls.env.ref(PULLER).id])]})
        cls.manager = Users.create({'name': '控台管理', 'login': 'console_manager_m',
                                    'groups_id': [(6, 0, [cls.env.ref(MANAGER).id])]})
        cls.viewer = Users.create({'name': '控台檢視', 'login': 'console_viewer_m', 'tz': 'Asia/Taipei',
                                   'groups_id': [(6, 0, [cls.env.ref(VIEWER).id])]})
        # 自己的來源（不碰模組資料建的那一筆：控台庫可能已有真資料）
        cls.source = cls.env['console.health.source'].create({'name': '測試：量測', 'code': 'test_matrix'})

    def _write(self, modules, sites=SITES, computed_at=COMPUTED_AT):
        payload = make_payload([make_site(name, kind='template' if name == 'golden' else 'site', sequence=index)
                                for index, name in enumerate(sites)], modules=modules, computed_at=computed_at)
        result = self.source.with_user(self.puller).replace_health(payload)
        self.env.invalidate_all()
        return result

    def _modules(self):
        return [
            make_module('zz_same', installs=(('jt', '18.0.1.0.0'), ('th', '18.0.1.0.0'), ('golden', False))),
            make_module('mm_db_behind', disk='18.0.2.5.0',
                        installs=(('jt', '18.0.2.5.0'), ('th', '18.0.2.4.0'), ('golden', '18.0.2.3.0'))),
            make_module('aa_not_everywhere', disk='18.0.3.0.0',
                        installs=(('jt', '18.0.3.0.0'), ('th', False), ('golden', '18.0.3.0.0'))),
            make_module('bb_no_disk', disk=False,
                        installs=(('jt', '18.0.1.2.0'), ('th', '18.0.1.2.0'), ('golden', '18.0.1.2.0'))),
        ]

    def test_modules_replaced_as_a_whole_set(self):
        result = self._write(self._modules())
        self.assertEqual((result['ok'], result['modules']), (True, 4))
        rows = {m.name: (m.disk_version, m.installs) for m in self.source.module_ids}
        self.assertEqual(rows['mm_db_behind'], ('18.0.2.5.0', [['jt', '18.0.2.5.0'], ['th', '18.0.2.4.0'],
                                                               ['golden', '18.0.2.3.0']]))
        self.assertEqual(rows['bb_no_disk'][0], False)
        # 第二次：整批換掉，不是附加
        self.assertEqual(self._write([make_module('only_one', installs=(('jt', False),))], sites=('jt',),
                                     computed_at=COMPUTED_AT_2)['ok'], True)
        self.assertEqual(self.source.module_ids.mapped('name'), ['only_one'])

    def test_bad_modules_rejected_and_old_kept(self):
        self.assertEqual(self._write(self._modules())['ok'], True)
        before = sorted(self.source.module_ids.mapped('name'))
        good = make_module('x', installs=(('jt', False), ('th', False), ('golden', False)))
        cases = (
            ([good, dict(good)], 'name 重複'),
            ([make_module('y', installs=(('th', False), ('jt', False), ('golden', False)))], '站台要跟站台清單相同'),
            ([make_module('y', installs=(('jt', False),))], '站台要跟站台清單相同'),
            ([dict(good, installs=[{'site': 'jt'}])], 'installs'),
            ([dict(good, installs=[{'site': 'jt', 'version': 18}])], 'installs'),
            ([dict(good, name='名' * 201)], '太長'),
            ([], '變成 0'),
        )
        for modules, needle in cases:
            result = self._write(modules, computed_at=COMPUTED_AT_2)
            self.assertIs(result['ok'], False, needle)
            self.assertIn(needle, result['reason'])
            self.assertEqual(sorted(self.source.module_ids.mapped('name')), before, f'舊資料要原封保留（{needle}）')

    def test_matrix_marks_what_differs(self):
        """對照表：有不一樣的模組排前面；庫裡跟線上程式不一樣的那一格標出來；沒裝的另外標。"""
        self.assertEqual(self._write(self._modules())['ok'], True)
        matrix = self.source.with_user(self.viewer)._console_module_matrix()
        self.assertEqual(matrix['sites'], list(SITES))
        self.assertEqual([row['name'] for row in matrix['rows']],
                         ['mm_db_behind', 'aa_not_everywhere', 'bb_no_disk', 'zz_same'])
        self.assertEqual(matrix['db_differs'], 1)
        rows = {row['name']: row for row in matrix['rows']}
        cells = {name: [(cell['version'], cell['state']) for cell in row['cells']] for name, row in rows.items()}
        self.assertEqual(cells['mm_db_behind'], [('18.0.2.5.0', 'same'), ('18.0.2.4.0', 'different'),
                                                 ('18.0.2.3.0', 'different')])
        self.assertEqual(cells['aa_not_everywhere'], [('18.0.3.0.0', 'same'), (False, 'none'),
                                                      ('18.0.3.0.0', 'same')])
        self.assertFalse(rows['aa_not_everywhere']['db_differs'], '沒裝的站不算「不一樣」')
        self.assertFalse(rows['bb_no_disk']['db_differs'], '量不到線上程式的版號：比不出來，不標紅')

    def test_matrix_html(self):
        self.assertEqual(self._write(self._modules())['ok'], True)
        html = str(self.source.with_user(self.viewer).module_matrix_html)
        for needle in ('<th>模組</th><th>線上程式</th><th>jt</th><th>th</th><th>golden</th>',
                       f'量測時間 {COMPUTED_AT_TAIPEI}', '4 個模組', '庫裡版號跟線上程式不一樣 1 個',
                       '<td class="o_console_matrix_cell_bad">2.4.0</td>',        # th 的庫沒跟上，版號省略 18.0.
                       '<td class="o_console_matrix_cell_bad">2.3.0</td>',
                       '<td class="o_console_matrix_cell_none">—</td>',           # 沒裝
                       '<td>？</td>'):                                             # 量不到線上程式的版號
            self.assertIn(needle, html)
        self.assertEqual(html.count('o_console_matrix_cell_bad">'), 2, '只有跟線上程式不一樣的那兩格是紅的')
        self.assertEqual(html.count('o_console_matrix_row_diff'), 1)
        self.assertLess(html.index('mm_db_behind'), html.index('zz_same'), '有不一樣的排前面')
        self.assertNotIn('18.0.2.4.0', html)
        self.assertNotIn('repo', html, '這一版沒有 repo 那一欄')

    def test_matrix_html_escapes_and_empty(self):
        empty = str(self.source.with_user(self.viewer).module_matrix_html)
        self.assertIn('還沒有模組版本的資料', empty)
        self.assertNotIn('<table', empty)
        nasty = make_module('<script>alert(1)</script>', disk='<b>1</b>', installs=(('<i>jt</i>', '18.0.1.0.0'),))
        self.assertEqual(self._write([nasty], sites=('<i>jt</i>',))['ok'], True)
        html = str(self.source.module_matrix_html)
        for raw in ('<script>', '<b>1</b>', '<i>jt</i>'):
            self.assertNotIn(raw, html)
        self.assertIn('&lt;i&gt;jt&lt;/i&gt;', html)
        self.assertIn('&lt;script&gt;', html)

    def test_matrix_page_title_and_view(self):
        action = self.env.ref('construction_console.action_console_module_matrix')
        source = self.env['console.health.source'].with_user(self.viewer).browse(action.res_id)
        self.assertEqual(source.code, 'measure')
        self.assertEqual(source.with_context(console_matrix_title=True).display_name, '模組版本對照')
        self.assertEqual(source.display_name, source.name, '其他地方（例：量測狀態）還是來源的名字')
        arch = source.get_views([(action.view_id.id, 'form')])['views']['form']['arch']
        self.assertIn('name="module_matrix_html"', arch)
        self.assertIn('o_console_matrix_form', arch)
        self.assertTrue(source.read(['module_matrix_html', 'display_name']))

    def test_module_table_read_only_for_everyone(self):
        self.assertEqual(self._write(self._modules())['ok'], True)
        module = self.source.module_ids[:1]
        for user in (self.manager, self.puller, self.viewer):
            mine = module.with_user(user)
            self.assertTrue(mine.read(['name', 'installs']), user.login)
            with self.assertRaises(AccessError, msg=f'{user.login} write'):
                mine.write({'disk_version': '18.0.9.9.9'})
            with self.assertRaises(AccessError, msg=f'{user.login} unlink'):
                mine.unlink()
