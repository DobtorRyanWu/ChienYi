# -*- coding: utf-8 -*-
"""手機前台換皮膚（外觀，2026-12-23）。

* 選擇：每個人只改得到自己的；不認得的代號不收；沒選過、選回原版、那一款已經收掉＝沒有 data-skin（原版）。
* 頁面：<html data-skin> 由伺服器寫上；沒登入的頁沒有；主選單有「外觀」而且六款都列出來。
* 靜態守則：皮膚的樣式全部掛在 html[data-skin] 底下（沒選的人不受影響）；每一款都有樣式、有深色、有預覽圖；
  用到的圖示、變數都有定義；不可以用 display:none 藏掉按鈕、連結、欄位。
"""
import json
import re
from pathlib import Path
from unittest.mock import patch

from odoo.modules.module import get_manifest
from odoo.tests.common import HttpCase, TransactionCase, tagged

from odoo.addons.construction_portal.controllers import access_map
from odoo.addons.construction_portal.models import portal_skin

MODULE = 'construction_portal'
MODULE_DIR = Path(__file__).resolve().parent.parent
SKIN_DIR = MODULE_DIR / 'static' / 'src' / 'css' / 'skins'
FRONTEND_BUNDLE = 'web.assets_frontend'
ROUTE = '/construction/skin'
CODES = [code for code, _name, _hint in portal_skin.SKINS]
PASSWORD = 'skin-Test-1223'
FIELD = 'construction_supervision_base.group_portal_user'


def make_user(env, login):
    return env['res.users'].with_context(no_reset_password=True).create({
        'name': login, 'login': login, 'password': PASSWORD,
        'groups_id': [(6, 0, [env.ref('base.group_portal').id, env.ref(FIELD).id])]})


@tagged('post_install', '-at_install')
class TestPortalSkinChoice(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.one, cls.two = make_user(cls.env, 'skin_one'), make_user(cls.env, 'skin_two')
        cls.Skin = cls.env['construction.portal.skin']

    def test_choose_only_changes_own(self):
        self.assertFalse(self.Skin.with_user(self.one)._current(), '沒選過就是原版')
        self.assertTrue(self.Skin.with_user(self.one)._choose('glass'))
        self.assertTrue(self.Skin.with_user(self.two)._choose('today'))
        self.assertTrue(self.Skin.with_user(self.one)._choose('card'))
        self.assertEqual(self.Skin.with_user(self.one)._current(), 'card')
        self.assertEqual(self.Skin.with_user(self.two)._current(), 'today')
        self.assertEqual(self.Skin.search_count([('user_id', 'in', (self.one | self.two).ids)]), 2, '一個人只有一筆')

    def test_back_to_original(self):
        self.Skin.with_user(self.one)._choose('widget')
        self.assertTrue(self.Skin.with_user(self.one)._choose(''))
        self.assertFalse(self.Skin.with_user(self.one)._current())
        self.assertFalse(self.Skin.search_count([('user_id', '=', self.one.id)]))

    def test_unknown_code_refused(self):
        self.Skin.with_user(self.one)._choose('glass')
        self.assertFalse(self.Skin.with_user(self.one)._choose('no-such-skin'))
        self.assertEqual(self.Skin.with_user(self.one)._current(), 'glass', '不認得的代號不可以改到原本的選擇')

    def test_retired_skin_falls_back(self):
        """收掉一款（從 SKINS 拿掉）：選過它的人回到原版，不出錯。"""
        self.Skin.with_user(self.one)._choose('glass')
        with patch.object(portal_skin, 'SKIN_CODES', frozenset(CODES) - {'glass'}):
            self.assertFalse(self.Skin.with_user(self.one)._current())

    def test_public_user_has_no_skin(self):
        public = self.env.ref('base.public_user')
        self.assertFalse(self.Skin.with_user(public)._choose('glass'))
        self.assertFalse(self.Skin.with_user(public)._current())

    def test_portal_user_cannot_touch_table_directly(self):
        """選擇只能走 /construction/skin：前台帳號對這張表沒有任何權限，不能替別人改。"""
        self.assertFalse(self.Skin.with_user(self.one).has_access('read'))
        self.assertFalse(self.Skin.with_user(self.one).has_access('write'))
        self.assertFalse(self.Skin.with_user(self.one).has_access('create'))


@tagged('post_install', '-at_install')
class TestPortalSkinHttp(HttpCase):

    def setUp(self):
        super().setUp()
        self.user = make_user(self.env, 'skin_http')

    def _choose(self, code):
        response = self.url_open(ROUTE, data=json.dumps({'jsonrpc': '2.0', 'method': 'call', 'params': {'skin': code}}),
                                 headers={'Content-Type': 'application/json'})
        return response.json()

    def _html_tag(self, url='/construction/announcements'):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200, url)
        return re.search(r'<html[^>]*>', response.text).group(0), response.text

    def test_page_carries_chosen_skin(self):
        self.authenticate(self.user.login, PASSWORD)
        self.assertNotIn('data-skin', self._html_tag('/construction?view=list')[0], '沒選過：原版')
        for code in CODES:
            self.assertEqual(self._choose(code)['result'], {'ok': True}, code)
            self.assertIn(f'data-skin="{code}"', self._html_tag('/construction?view=list')[0])
        self.assertEqual(self._choose('nope')['result'], {'ok': False})
        self.assertIn(f'data-skin="{CODES[-1]}"', self._html_tag('/construction?view=list')[0])
        self.assertEqual(self._choose('')['result'], {'ok': True})
        self.assertNotIn('data-skin', self._html_tag('/construction?view=list')[0], '選回原版')

    def test_not_logged_in(self):
        self.assertNotIn('data-skin', self._html_tag('/web/login')[0])
        answer = self._choose('glass')
        self.assertIn('error', answer, '沒登入不能存')

    def test_drawer_lists_every_choice(self):
        """用一定有主選單的頁（行事曆／樣板庫在別的權限下可能看不到）：直接渲染主選單模板。"""
        self.authenticate(self.user.login, PASSWORD)
        self._choose('today')
        from odoo.addons.website.tools import MockRequest
        with MockRequest(self.env(user=self.user)):
            html = str(self.env(user=self.user)['ir.qweb']._render(f'{MODULE}.portal_skin_picker', {}))
        self.assertEqual(re.findall(r'data-skin-code="([^"]*)"', html), [''] + CODES)
        checked = re.findall(r'data-skin-code="([^"]*)"[^>]*aria-checked="true"', html)
        self.assertEqual(checked, ['today'])


@tagged('post_install', '-at_install')
class TestPortalSkinStatic(TransactionCase):

    def _css(self, name):
        return re.sub(r'/\*.*?\*/', '', (SKIN_DIR / name).read_text(encoding='utf-8'), flags=re.S)

    def test_route_registered(self):
        self.assertIn(ROUTE, access_map.UNGATED)

    def test_files_in_bundle_in_order(self):
        bundle = get_manifest(MODULE)['assets'][FRONTEND_BUNDLE]
        names = [Path(p).name for p in bundle if '/css/skins/' in p]
        self.assertEqual(names[:3], ['skin_picker.css', 'skin_icons.css', 'skin_base.css'])
        self.assertEqual(sorted(names), sorted(p.name for p in SKIN_DIR.glob('*.css')), '資料夾裡的每一支都要登記')
        others = [i for i, p in enumerate(bundle) if p.endswith('.css') and '/css/skins/' not in p]
        first = min(i for i, p in enumerate(bundle) if '/css/skins/' in p)
        self.assertGreater(first, max(others), '皮膚要排在其他前台樣式後面')

    def test_every_rule_is_scoped(self):
        """沒選皮膚的人完全不受影響：除了外觀選單本身，每一條規則的每一個選擇器都要從 html[data-skin 開始。"""
        for path in SKIN_DIR.glob('*.css'):
            if path.name == 'skin_picker.css':
                continue
            css = self._css(path.name)
            css = re.sub(r'url\("[^"]*"\)', 'url()', css)
            css = re.sub(r'@(?:media|supports)[^{]*\{', '', css)
            for selector in re.findall(r'([^{}]+)\{[^{}]*\}', css):
                for one in re.split(r',(?![^(]*\))', selector):
                    if one.strip():
                        self.assertTrue(one.strip().startswith('html[data-skin'), f'{path.name}: {one.strip()[:80]}')

    def test_each_skin_has_light_dark_and_preview(self):
        everything = ''.join(self._css(p.name) for p in sorted(SKIN_DIR.glob('*.css')))
        for code in CODES:
            self.assertIn(f'.cy-skin-mini-{code}', everything, f'{code} 沒有小預覽圖')
            self.assertIn(f'[data-skin="{code}"]', everything, f'{code} 沒有樣式')
        self.assertIn('html[data-skin][data-theme="dark"]', everything)

    def test_variables_and_icons_defined(self):
        """用到的 --wb-… 變數、模板裡的 data-ic 代號都要有定義；不可以用舊的 --cy-…。"""
        css = ''.join(p.read_text(encoding='utf-8') for p in (MODULE_DIR / 'static/src/css').rglob('*.css'))
        self.assertNotIn('--cy-', css)
        defined = set(re.findall(r'(--wb-[\w-]+)\s*:', css)) | {'--wb-act', '--wb-plan'}      # 這兩個由首頁模板寫進 style
        skins = ''.join(self._css(p.name) for p in SKIN_DIR.glob('*.css'))
        self.assertFalse(set(re.findall(r'var\((--wb-[\w-]+)', skins)) - defined)
        icons = set(re.findall(r'--wb-ic-([\w-]+):', css))
        for view in (MODULE_DIR / 'views').glob('portal_*.xml'):
            used = set(re.findall(r'data-ic="([\w-]+)"', view.read_text(encoding='utf-8')))
            self.assertFalse(used - icons, view.name)

    def test_nothing_clickable_is_hidden(self):
        """皮膚可以不顯示的只有這幾個純裝飾：麵包屑／分隔線的假元素、選單角落的小箭頭、天數底下的 DAY、快速新增的加號。"""
        allowed = ('::before', '::after', '.cy-hud-menu-avatar-chevron', '.cy-hud-day-num + div', ':has(.cy-hud-day-num:empty) .cy-hud-left',
                   '.cy-res-quick > .cy-hud-resbox-val', '::-webkit-scrollbar')
        for path in SKIN_DIR.glob('*.css'):
            for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', self._css(path.name)):
                if not re.search(r'display:\s*none|visibility:\s*hidden', body):
                    continue
                for one in re.split(r',(?![^(]*\))', selector):
                    if one.strip().startswith('.cy-skin-mini-'):       # 外觀選單裡的示意小圖，不是真的元件
                        continue
                    self.assertTrue(one.strip().endswith(allowed), f'{path.name}: {one.strip()}')
