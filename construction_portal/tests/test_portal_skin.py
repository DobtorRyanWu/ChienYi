# -*- coding: utf-8 -*-
"""手機前台換皮膚（外觀，2026-12-23）。

* 選擇：每個人只改得到自己的；不認得的代號不收；沒選過、選回原版、那一款已經收掉＝沒有 data-skin（原版）。
* 頁面：<html data-skin> 由伺服器寫上；沒登入的頁沒有；主選單有「外觀」而且六款都列出來。
* 靜態守則：皮膚的樣式全部掛在 html[data-skin] 底下（沒選的人不受影響）；每一款都有樣式、有深色、有預覽圖；
  用到的圖示、變數都有定義；不可以用 display:none 藏掉按鈕、連結、欄位。
* 夾在句子裡的表情符號（12-24）：有皮膚才多包一層 span，原版輸出跟加皮膚之前一樣；同一個請求只查一次資料庫。
* 原版的老問題（12-24 修）：地圖篩選與看大圖要疊在底部導覽上面、切換工程的清單不可以被裁掉、看大圖的按鈕要疊在照片上面。
* 範圍（12-24）：只套在手機前台（/construction…）與它連得到的帳號、保安頁；別的前台網頁就算選了皮膚也是原版。
"""
import json
import re
from pathlib import Path
from unittest.mock import patch

from odoo import http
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
OTHER_FRONTEND_PAGE = '/my/tasks'   # 專案模組的前台頁：登入就開得到、不在皮膚的範圍裡


def split_selectors(selector):
    """把「a, b:is(c, d), e」拆成一個一個選擇器：括號、引號裡的逗號不算（:is(…var(…)…) 這種巢狀的也對）。"""
    parts, depth, quote, start = [], 0, '', 0
    for i, ch in enumerate(selector):
        if quote:
            if ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
        elif ch in '([':
            depth += 1
        elif ch in ')]':
            depth -= 1
        elif ch == ',' and depth == 0:
            parts.append(selector[start:i])
            start = i + 1
    parts.append(selector[start:])
    return [p.strip() for p in parts if p.strip()]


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

    def test_only_text_codes_accepted(self):
        """代號只收字串：清單、數字、物件都當成不認得，不可以丟例外、也不可以動到已經存好的。"""
        Skin = self.Skin.with_user(self.one)
        self.assertTrue(Skin._choose('card'))
        for junk in (['card'], {'skin': 'card'}, 7, 0, True, ('glass',)):
            self.assertFalse(Skin._choose(junk), repr(junk))
            self.assertEqual(Skin._current(), 'card', repr(junk))
        self.assertTrue(Skin._choose(None), '沒帶代號＝回到原版')
        self.assertFalse(Skin._current())

    def test_retired_skin_falls_back(self):
        """收掉一款（從 SKINS 拿掉）：選過它的人回到原版，不出錯。"""
        self.Skin.with_user(self.one)._choose('glass')
        with patch.object(portal_skin, 'SKIN_CODES', frozenset(CODES) - {'glass'}):
            self.assertFalse(self.Skin.with_user(self.one)._current())

    def test_only_checked_pages_get_a_skin(self):
        """皮膚只套在逐頁驗過的網址；語系前綴（/zh_TW/…）不影響判斷。"""
        applies = portal_skin.skin_applies_to
        for path in ('/construction', '/construction/', '/construction/500/logs', '/zh_TW/construction/500',
                     '/zh_TW/construction', '/my', '/my/', '/my/home', '/my/account', '/zh_TW/my/security',
                     '/my/deactivate_account'):
            self.assertTrue(applies(path), path)
        for path in ('/', '', '/zh_TW', '/my/tasks', '/zh_TW/my/tasks', '/my/invoices/3', '/my/accountx',
                     '/constructionx', '/web/login', '/zh_TW/web/login', '/community/1/water', '/odoo', None, 5,
                     '/my/documents', '/my/spreadsheets', '/my/construction/5'):
            self.assertFalse(applies(path), path)
        # 在 /construction 底下但維持原版的兩種：參觀帳號的專用頁、開場動畫預覽
        for path in ('/construction/visit', '/construction/visit/', '/construction/visit/7/photos',
                     '/zh_TW/construction/visit/doc/3', '/construction/splash-preview', '/zh_TW/construction/splash-preview'):
            self.assertFalse(applies(path), path)
        for path in ('/construction/visitors', '/construction/splash-previewx'):
            self.assertTrue(applies(path), '只排除那兩個網址本身與底下：' + path)

    def test_portal_pages_get_the_early_theme_script(self):
        """<head> 裡提早套深色的那段程式放在手機前台這一帶的網址——參觀帳號的頁、開場動畫預覽也算（它們有深色、只是不套皮膚）；
        別的前台網頁不放。"""
        from odoo.addons.website.tools import MockRequest
        is_portal = portal_skin.portal_path
        for path in ('/construction', '/construction/500/logs', '/zh_TW/construction/500', '/my', '/my/home', '/my/account',
                     '/zh_TW/my/security', '/construction/visit/7/photos', '/construction/splash-preview'):
            self.assertTrue(is_portal(path), path)
        for path in ('/', '', '/my/tasks', '/zh_TW/my/tasks', '/constructionx', '/web/login', '/community/1/water', None, 5):
            self.assertFalse(is_portal(path), path)
        Skin = self.env(user=self.one)['construction.portal.skin']
        self.assertFalse(Skin._page_is_portal(), '沒有請求')
        for path, expected in (('/construction/visit/7/photos', True), ('/my/account', True), ('/my/tasks', False)):
            with MockRequest(Skin.env, path=path):
                self.assertEqual(Skin._page_is_portal(), expected, path)

    def test_page_skin_follows_the_address(self):
        """同一個人、同一個選擇：範圍內的網址回他選的那一款，範圍外回 False（原版）；沒有請求也是 False。"""
        from odoo.addons.website.tools import MockRequest
        env = self.env(user=self.one)
        Skin = env['construction.portal.skin']
        Skin._choose('glass')
        self.assertFalse(Skin._page_skin(), '沒有請求')
        for path, expected in (('/construction/1/logs', 'glass'), ('/zh_TW/my/account', 'glass'),
                               ('/my', 'glass'), ('/zh_TW/my/home', 'glass'),
                               ('/my/tasks', False), ('/', False), ('/construction/visit/3/photos', False)):
            with MockRequest(env, path=path):
                self.assertEqual(Skin._page_skin(), expected, path)

    def test_only_get_pages_may_be_refetched(self):
        """「按上一頁重新抓」的記號只給 GET 來的頁。表單送出後直接畫出來的頁（POST）：皮膚照套，但沒有記號——
        重新抓會變成別的頁（/my/deactivate_account 只收 POST）或洗掉剛填的內容。"""
        from odoo.addons.website.tools import MockRequest
        env = self.env(user=self.one)
        Skin = env['construction.portal.skin']
        Skin._choose('glass')
        self.assertFalse(Skin._page_refetchable(), '沒有請求')
        for path, method, expected in (('/my/security', 'GET', True), ('/my/security', 'POST', False),
                                       ('/my/deactivate_account', 'POST', False), ('/construction/1/logs', 'GET', True),
                                       ('/construction/1/logs', 'HEAD', False), ('/my/tasks', 'GET', False)):
            with MockRequest(env, path=path) as mock:
                mock.httprequest.method = method
                self.assertEqual(Skin._page_refetchable(), expected, f'{method} {path}')
                if path != '/my/tasks':
                    self.assertEqual(Skin._page_skin(), 'glass', f'{method} {path}：皮膚照套')

    def test_native_home_of_backend_people_stays_original(self):
        """/my 首頁看帳號：手機帳號是工程列表（套皮膚）；其他內部帳號是 Odoo 原生的卡片牆，選了皮膚也維持原版。
        同一個內部帳號開手機前台的頁，照樣是他選的那一款。"""
        from odoo.addons.website.tools import MockRequest
        backend = self.env.ref('base.user_admin')
        self.assertFalse(backend._portal_uses_phone_home(), '前提：這個帳號的 /my 是原生卡片牆')
        self.assertTrue(self.one._portal_uses_phone_home(), '前提：前台帳號的 /my 是工程列表')
        env = self.env(user=backend)
        Skin = env['construction.portal.skin']
        Skin._choose('today')
        for path, expected in (('/my', False), ('/zh_TW/my/home', False), ('/my/account', 'today'),
                               ('/construction/1/logs', 'today')):
            with MockRequest(env, path=path):
                self.assertEqual(Skin._page_skin(), expected, path)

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
        self.assertNotIn('data-skin=', self._html_tag('/construction?view=list')[0], '沒選過：原版')
        for code in CODES:
            self.assertEqual(self._choose(code)['result'], {'ok': True}, code)
            self.assertIn(f'data-skin="{code}"', self._html_tag('/construction?view=list')[0])
        self.assertEqual(self._choose('nope')['result'], {'ok': False})
        self.assertIn(f'data-skin="{CODES[-1]}"', self._html_tag('/construction?view=list')[0])
        self.assertEqual(self._choose('')['result'], {'ok': True})
        self.assertNotIn('data-skin=', self._html_tag('/construction?view=list')[0], '選回原版')

    def test_other_frontend_pages_stay_original(self):
        """選了皮膚的人開別的前台網頁（沒逐頁驗過的 Odoo 原生頁，例：專案模組的「任務」）：伺服器不寫 data-skin。
        修前：只要登入的人選過皮膚，每一個前台網頁都寫。"""
        self.authenticate(self.user.login, PASSWORD)
        self.assertEqual(self._choose('glass')['result'], {'ok': True})
        for url in ('/my', '/my/account', '/my/security', '/construction?view=list'):
            tag = self._html_tag(url)[0]
            self.assertIn('data-skin="glass"', tag, url)
            self.assertIn('data-skin-scope="1"', tag, url)
        self.assertNotIn('data-skin', self._html_tag(OTHER_FRONTEND_PAGE)[0], OTHER_FRONTEND_PAGE + '：皮膚與範圍記號都不可以有')
        # 表單送出後直接畫出來的頁（改密碼失敗）：皮膚照套，但沒有範圍記號（不可以被前端用 GET 重新抓）
        response = self.url_open('/my/security', data={
            'csrf_token': http.Request.csrf_token(self), 'op': 'password', 'old': 'not-the-password', 'new1': 'x', 'new2': 'y'})
        self.assertEqual(response.status_code, 200)
        tag = re.search(r'<html[^>]*>', response.text).group(0)
        self.assertIn('data-skin="glass"', tag, 'POST 畫出來的頁')
        self.assertNotIn('data-skin-scope', tag, 'POST 畫出來的頁')
        # 選回原版：皮膚管得到的頁還是有範圍記號（前端靠它判斷按上一頁回來的舊畫面），但沒有 data-skin
        self.assertEqual(self._choose('')['result'], {'ok': True})
        tag = self._html_tag('/construction?view=list')[0]
        self.assertIn('data-skin-scope="1"', tag)
        self.assertNotIn('data-skin=', tag, '原版：沒有皮膚屬性')

    def test_early_theme_script_only_on_portal_pages(self):
        """深色偏好在 <head> 就套上（不然深色模式每次換頁會先閃一下亮色）：手機前台這一帶的頁有那段程式、而且在 </head> 之前；
        別的前台網頁、登入頁沒有。沒選皮膚的人也有（原版的手機外殼頁一樣有深色）。"""
        self.authenticate(self.user.login, PASSWORD)
        for url in ('/construction?view=list', '/my/account'):
            _tag, html = self._html_tag(url)
            head = html[:html.index('</head>')]
            found = re.search(r'<script[^>]*id="cy_theme_early"[^>]*>(.*?)</script>', head, flags=re.S)
            self.assertTrue(found, url + '：要在 </head> 之前')
            self.assertIn("localStorage.getItem('cy_theme') !== 'dark'", found.group(1), url + '：程式內容要原樣輸出')
            self.assertNotIn('&', found.group(1), url + '：不可以有被轉掉的符號')
        for url in (OTHER_FRONTEND_PAGE, '/web/login'):
            self.assertNotIn('cy_theme_early', self._html_tag(url)[1], url)

    def test_not_logged_in(self):
        self.assertNotIn('data-skin', self._html_tag('/web/login')[0])
        # 登入之後再開登入頁也一樣：登入頁不在皮膚的範圍（修前：選了皮膚的人回到登入頁，登入頁也被套上皮膚）
        self.authenticate(self.user.login, PASSWORD)
        self.assertEqual(self._choose('today')['result'], {'ok': True})
        self.assertNotIn('data-skin', self._html_tag('/web/login')[0], '登入頁')
        self.logout()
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

    def test_inline_icon_wrapped_only_with_skin(self):
        """夾在句子裡的表情符號：樣板變數 cy_skin 有值才包一層 span；原版輸出的就是原本那串字，一個標籤都不多。"""
        from lxml import etree
        from odoo.addons.website.tools import MockRequest
        source = ('<t t-name="skin_inline_icon"><b data-ic-lead="pin|📍">'
                  '<span t-if="cy_skin" data-ic="pin" data-ic-w="1">📍</span><t t-else="">📍</t> 地點</b></t>')
        env = self.env(user=self.user)

        def render(path='/construction/1/logs'):
            with MockRequest(env, path=path):
                # 每次都重新解析：QWeb 編譯時會把節點上的屬性拿掉，同一個節點畫第二次就不對了
                return str(env['ir.qweb']._render(etree.fromstring(source), {}))
        plain = '<b data-ic-lead="pin|📍">📍 地點</b>'
        self.assertEqual(render(), plain, '原版')
        env['construction.portal.skin']._choose('glass')
        self.assertEqual(render(), '<b data-ic-lead="pin|📍"><span data-ic="pin" data-ic-w="1">📍</span> 地點</b>', '有皮膚')
        self.assertEqual(render('/my/tasks'), plain, '不套皮膚的網址：這一頁沒有皮膚樣式，就不可以多包那一層')

    def test_no_lookup_until_a_template_asks(self):
        """樣板變數 cy_skin 用到才查：換版時程式先到、資料庫還沒升級（表還沒建、樣板還是舊的）那段時間，
        算樣板變數不可以碰皮膚那張表，否則全站前台 500。"""
        from odoo.addons.website.tools import MockRequest
        env = self.env(user=self.user)
        env['construction.portal.skin']._choose('today')
        with MockRequest(env, path='/construction/1'):
            values = {}
            with patch.object(type(env['construction.portal.skin']), '_current', side_effect=AssertionError('還沒人用到就查了')):
                env['ir.qweb']._prepare_frontend_environment(values)
            self.assertEqual(str(values['cy_skin']), 'today', '用到的時候才查，而且查得到')

    def test_one_lookup_per_request(self):
        """一頁會問好幾次目前的皮膚：同一個請求只查一次；同一個請求裡改了，要拿到新的。"""
        from odoo.addons.website.tools import MockRequest
        env = self.env(user=self.user)
        Skin = env['construction.portal.skin']
        Skin._choose('card')
        with MockRequest(env):
            self.assertEqual(Skin._current(), 'card')
            with self.assertQueryCount(0):
                self.assertEqual(Skin._current(), 'card')
            Skin._choose('glass')
            self.assertEqual(Skin._current(), 'glass')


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
        self.assertEqual(split_selectors('a:is(b, c[x="1,2"]):not(d(e, f)), g ,h'), ['a:is(b, c[x="1,2"]):not(d(e, f))', 'g', 'h'])
        for path in SKIN_DIR.glob('*.css'):
            if path.name == 'skin_picker.css':
                continue
            css = self._css(path.name)
            css = re.sub(r'url\("[^"]*"\)', 'url()', css)
            css = re.sub(r'@(?:media|supports)[^{]*\{', '', css)
            for selector in re.findall(r'([^{}]+)\{[^{}]*\}', css):
                for one in split_selectors(selector):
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

    def test_inline_icons_follow_the_pattern(self):
        """views/ 裡夾在句子裡、給皮膚換圖示用的 span：一定是「有皮膚才輸出」，後面緊跟原版用的同一個字，
        父層有 data-ic-lead 記號（當場切換皮膚時 portal_v10.js 靠它補包或拆掉）。"""
        total = 0
        for path in sorted((MODULE_DIR / 'views').glob('*.xml')):
            text = path.read_text(encoding='utf-8')
            for found in re.finditer(r'<span ([^>]*)data-ic-w="1"([^>]*)>([^<]+)</span>', text):
                total += 1
                attrs, glyph = found.group(1) + found.group(2), found.group(3)
                self.assertIn('t-if="cy_skin"', attrs, f'{path.name}: {glyph}')
                self.assertTrue(text[found.end():].startswith(f'<t t-else="">{glyph}</t>'), f'{path.name}: {glyph}')
                code = re.search(r'data-ic="([\w-]+)"', attrs).group(1)
                self.assertIn(f'data-ic-lead="{code}|{glyph}"', text[:found.start()][-700:], f'{path.name}: {glyph}')
            # 沒有 class、直接包著字的 data-ic span 只可以是「後面緊跟另一個 span」那種（快速新增選單本來就有的那一對）
            loose = re.findall(r'<span data-ic="[\w-]+">[^<]+</span>(?!<span>)', text)
            self.assertFalse(loose, f'{path.name}: 要照「有皮膚才包」的寫法')
        self.assertGreater(total, 0, '一處都沒找到：檢查的寫法跟模板對不上了')
        mobile = (MODULE_DIR / 'static' / 'src' / 'css' / 'portal_mobile.css').read_text(encoding='utf-8')
        self.assertNotIn('display: contents', mobile, '原版不可以靠樣式把多包的那層藏起來（字還是會位移）')

    def test_original_look_fixes_stay(self):
        """原版的老問題（2026-12-24 修）不要再改回去；數值用解析的，不比字串。"""
        css_dir = MODULE_DIR / 'static' / 'src' / 'css'
        mobile = (css_dir / 'portal_mobile.css').read_text(encoding='utf-8')
        photos = (css_dir / 'portal_photos_map.css').read_text(encoding='utf-8')

        def body(css, selector):
            found = re.search(r'(?m)^%s\s*\{([^}]*)\}' % re.escape(selector), css)
            self.assertTrue(found, selector)
            return re.sub(r'/\*.*?\*/', '', found.group(1), flags=re.S)

        def z_index(css, selector):
            return int(re.search(r'z-index:\s*(\d+)', body(css, selector)).group(1))
        nav = z_index(mobile, '.cy-bottom-nav')
        self.assertGreater(z_index(photos, '.cy-filter-modal'), nav, '地圖篩選的「清除」「套用」會被底部導覽蓋住')
        self.assertGreater(z_index(photos, '.cy-lightbox'), nav, '地圖看大圖的照片說明會被底部導覽蓋住')
        self.assertIn('overflow: visible', body(mobile, 'html:not([data-skin]) .cy-hud-top .cy-hud-project.cy-switcher'),
                      '切換工程的清單會被裁掉')
        stacked = body(mobile, '.cy-lightbox-close,\n.cy-lightbox-prev,\n.cy-lightbox-next,\n.cy-lightbox-counter')
        self.assertGreater(int(re.search(r'z-index:\s*(\d+)', stacked).group(1)), 0, '看大圖的「上一張」會被照片那層蓋住')
        toggle = body(mobile, 'html:not([data-skin]) .cy-hud-top > .cy-theme-toggle--inhud')
        self.assertIn('background: var(--wb-bg2)', toggle, '深淺色鈕沒有底，長的工程名稱會壓在它上面、按不到')
        self.assertIn('box-shadow:', toggle, '鈕的旁邊會露出半個字')
        moving = re.search(r'transition:([^;]*);', toggle).group(1)
        self.assertNotIn('background', moving, '換深淺色的那一下，鈕的底會慢慢變色、跟頂列對不上')
        views = (MODULE_DIR / 'views' / 'portal_templates.xml').read_text(encoding='utf-8')
        self.assertEqual(views.count('class="cy-hud-top" t-att-data-day-wide='), views.count('class="cy-hud-day-num"'),
                         '有天數的頂列都要標出四位數，名稱才會讓開')
        self.assertTrue(views.count('class="cy-hud-day-num"'))
        hint = body(mobile, '.cy-event-info .cy-event-desc')
        self.assertIn('white-space: normal', hint, '提示框的說明只剩一行，後半句看不到')
        narrow = re.search(r'@media \(max-width: 359\.98px\) \{\s*@supports \(font-size: 1cqi\) \{(.*?)\n  \}\n\}', mobile, flags=re.S)
        self.assertTrue(narrow, '窄螢幕的儀表板金額')
        self.assertIn('html:not([data-skin]) .cy-dash .cy-dash-kpi-value', narrow.group(1), '只動原版、只動窄螢幕')
        self.assertIn('white-space: nowrap', narrow.group(1), '金額會從數字中間折成兩行')

    def test_scope_marker_is_not_a_style_hook(self):
        """<html data-skin-scope> 只給前端判斷用：原版的頁也有這個屬性，樣式一用到它，原版就會被動到。"""
        for path in sorted((MODULE_DIR / 'static' / 'src' / 'css').rglob('*.css')):
            self.assertNotIn('data-skin-scope', path.read_text(encoding='utf-8'), path.name)

    def test_back_navigation_keeps_the_skin_in_step(self):
        """按上一頁回來的舊畫面要跟上目前的皮膚（portal_v10.js keepSkinInStep）。真的行為由瀏覽器檢查驗
        （交接檔的 bf_check），這裡守住三個不可以被改壞的地方。"""
        js = (MODULE_DIR / 'static' / 'src' / 'js' / 'portal_v10.js').read_text(encoding='utf-8')
        block = re.search(r'\(function keepSkinInStep\(\) \{(.*?)\n    \}\)\(\);', js, flags=re.S)
        self.assertTrue(block, 'keepSkinInStep')
        body = block.group(1)
        self.assertIn("if (!root.hasAttribute('data-skin-scope')) return;", body, '不在皮膚範圍的頁什麼都不做')
        self.assertIn('window.location.replace(here)', body, '用 GET 重新抓')
        self.assertNotIn('.reload(', body, '不用 reload：上一頁是表單送出的結果時會跳「要不要重送」')
        self.assertIn('justRefetched', body, '剛重新抓過的那一頁不再比，才不會一直重載')
        self.assertLess(js.index('function keepSkinInStep'), js.index('function initPortalV10'),
                        '要在「只在手機外殼頁執行」的判斷之前：工程列表、帳號這幾頁沒有外殼')
        for needle in ('rememberSkin(code);', 'rememberSkin(saved);'):
            self.assertIn(needle, js, '換皮膚、存失敗換回來，都要記下目前是哪一款')

    def test_back_navigation_keeps_unsent_input(self):
        """2026-12-25 審查重現：換了皮膚再按上一頁，瀏覽器暫存還原的舊畫面本來連內容一起留著，
        重新抓會把填到一半的表單、待上傳的照片清掉。有還沒送出的內容就不重新抓（那一頁先停在切換前那一款）。
        真的行為由瀏覽器重現腳本驗（交接檔的 back_keep.py）；這裡守住「先看有沒有內容、再決定要不要抓」的順序。"""
        js = (MODULE_DIR / 'static' / 'src' / 'js' / 'portal_v10.js').read_text(encoding='utf-8')
        block = re.search(r'\(function keepSkinInStep\(\) \{(.*?)\n    \}\)\(\);', js, flags=re.S)
        self.assertTrue(block, 'keepSkinInStep')
        refetch = re.search(r'function refetchIfStale\(\) \{(.*?)\n        \}', block.group(1), flags=re.S)
        self.assertTrue(refetch, 'refetchIfStale')
        body = refetch.group(1)
        self.assertIn('if (hasUnsentInput()) return;', body, '有還沒送出的內容就不重新抓')
        self.assertLess(body.index('hasUnsentInput()'), body.index('window.location.replace'), '要在重新抓之前看')
        self.assertLess(body.index('hasUnsentInput()'), body.index('SKIN_REFETCH'),
                        '沒有重新抓就不可以留下「剛重新抓過」的記號：下一次回來會被當成已經抓過')
        guard = re.search(r'function hasUnsentInput\(\) \{(.*?)\n        \}', block.group(1), flags=re.S)
        self.assertTrue(guard, 'hasUnsentInput')
        for needle, why in (
                ('el.value !== el.defaultValue', '打到一半的字'),
                ('el.checked !== el.defaultChecked', '勾選、單選'),
                ('defaultSelected', '下拉選單'),
                ('el.files && el.files.length', '選好還沒送的檔'),
                ("getElementById('photo_batch_grid')", '上傳頁待上傳的照片（只存在那一頁的記憶體）'),
                ("type === 'hidden'", '隱藏欄位由程式填，不算使用者的內容')):
            self.assertIn(needle, guard.group(1), why)
        # 複審重現：只按表單裡的按鈕（寫進隱藏欄位）沒打字，逐欄比不出來 → 另外記「在表單裡動過手」
        self.assertLess(guard.group(1).index('if (touchedForm) return true;'), guard.group(1).index('querySelectorAll'),
                        '在表單裡動過手就算有內容，要排在逐欄比之前')
        touch = re.search(r'function noteFormTouch\(e\) \{(.*?)\n        \}', block.group(1), flags=re.S)
        self.assertTrue(touch, 'noteFormTouch')
        for needle, why in (
                ("el.closest('form')", '只看表單裡面的動作'),
                ("=== 'get'", '查詢用的表單（GET）不算：按一下篩選就再也不跟上新皮膚'),
                ("el.closest('a[href]')", '表單裡的連結是換頁，不算'),
                ('touchedForm = true;', '記下來')):
            self.assertIn(needle, touch.group(1), why)
        self.assertIn("['click', 'input', 'change'].forEach(function (name) { "
                      "document.addEventListener(name, noteFormTouch, true); });", block.group(1),
                      '要在捕捉階段聽：按鈕自己的處理擋掉事件往上傳的話，往上傳的階段收不到')
        upload = (MODULE_DIR / 'views' / 'portal_photo_templates.xml').read_text(encoding='utf-8')
        self.assertIn('id="photo_batch_grid"', upload, '上傳頁的待上傳清單換了 id 的話，上面那個判斷要跟著改')

    def test_native_pages_follow_dark_only_with_a_skin(self):
        """Odoo 原生版面的頁（工程列表、定位、帳號、連線及保安）：有皮膚才跟著深色偏好；原版這幾頁維持沒有深色。"""
        js = (MODULE_DIR / 'static' / 'src' / 'js' / 'portal_v10.js').read_text(encoding='utf-8')
        block = re.search(r"if \(!document\.querySelector\('\.cy-v10-app'\)\) \{(.*?)\n            return;\n        \}", js, flags=re.S)
        self.assertTrue(block, '沒有外殼的頁那一段')
        body = block.group(1)
        self.assertIn("setAttribute('data-theme', 'dark')", body)
        self.assertLess(body.index("hasAttribute('data-skin')"), body.index("setAttribute('data-theme', 'dark')"),
                        '先確認有皮膚才套深色')

    def test_native_opened_states_follow_the_skin(self):
        """Odoo 原生版面的頁有皮膚時會變深色，點開的東西也要跟著（2026-12-24 量到深色底配深色字，對比 1.0～1.2）：
        灰字、沒有樣式的按鈕、紅色的按鈕與視窗標題列、下拉選單。真的對比由瀏覽器檢查量（交接檔的 native_states），
        這裡守住這幾條規則還在、而且只寫在沒有外殼的頁。"""
        css = self._css('skin_base.css')
        native = 'html[data-skin] #wrapwrap:not(:has(.cy-v10-app)) '
        rules = dict((sel.strip(), body) for sel, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css))
        for selector, needle in (
            ('.text-muted', 'color: var(--wb-t2) !important'),
            ('.btn:not([class*="btn-"])', 'color: var(--wb-t1)'),
            ('.btn-danger', 'background: var(--wb-sk-danger)'),
            ('.modal-header.bg-danger', 'background-color: var(--wb-sk-danger) !important'),
            ('.modal-header.bg-danger .modal-title', 'color: var(--wb-sk-on-danger)'),
            ('.dropdown-menu', 'background: var(--wb-bg2)'),
            ('.dropdown-item', 'color: var(--wb-t1)'),
            ('.dropdown-item:is(:hover, :focus)', 'background: var(--wb-bg3)'),
        ):
            self.assertIn(needle, rules.get(native + selector, ''), selector)
        self.assertNotIn('!important', rules[native + '.dropdown-item'],
                         '選到的那一項（.active）要能換成深底淺字，這裡加 !important 會蓋掉它')

    def test_core_dialogs_keep_their_own_look(self):
        """Odoo 自己跳出來的視窗（.o_dialog：資訊安全控制、兩步驟驗證的精靈、錯誤訊息）每一款、亮色深色都是核心的白底深字。
        裡面的字是核心寫死的深色，底色一跟著深色模式變深就看不到（2026-12-24：「忘記密碼？」對比 2.0）。"""
        css = self._css('skin_base.css')
        rule = re.search(r'html\[data-skin\] \.o_dialog \.modal-content \{([^{}]*)\}', css)
        self.assertTrue(rule, '.o_dialog 那一條')
        self.assertIn('background: var(--wb-sk-dialog)', rule.group(1))
        self.assertIn('color: var(--wb-sk-dialog-ink)', rule.group(1))
        self.assertLess(css.index('html[data-skin] .modal-content {'), css.index('html[data-skin] .o_dialog .modal-content {'),
                        '要排在一般視窗那一條後面才蓋得過去')
        for name in ('--wb-sk-dialog', '--wb-sk-dialog-ink'):
            for path in sorted(SKIN_DIR.glob('*.css')):
                found = re.findall(re.escape(name) + r'\s*:', self._css(path.name))
                self.assertEqual(len(found), 1 if path.name == 'skin_base.css' else 0,
                                 f'{name} 只在 skin_base.css 的亮色那一段定義一次（{path.name}）；深色或各款再定義一次就會變色')

    def test_early_theme_script_is_safe_xml(self):
        """<head> 裡那段程式：先確認模型在不在（退版不 500）；內容不可以有小於、大於、and 符號（XML 會轉成 &lt; 這類字，
        瀏覽器在 script 裡不會還原，整段就壞了）；原版只在手機外殼出現時才套深色。"""
        from lxml import etree
        tree = etree.parse(str(MODULE_DIR / 'views' / 'portal_skin_templates.xml'))
        scripts = tree.xpath("//template[@id='frontend_layout_portal_skin']//script")
        self.assertEqual(len(scripts), 1)
        script = scripts[0]
        self.assertTrue(script.get('t-if', '').startswith("'construction.portal.skin' in env and "), script.get('t-if'))
        self.assertEqual(script.getparent().get('expr'), '//head')
        code = script.text or ''
        for ch in '<>&':
            self.assertNotIn(ch, code)
        self.assertIn("if (root.hasAttribute('data-skin')) { root.setAttribute('data-theme', 'dark'); return; }", code)
        self.assertIn("getElementsByClassName('cy-v10-app')", code, '原版：沒有手機外殼的頁不套深色')
        self.assertLess(code.index("!== 'dark') { return; }"), code.index('MutationObserver'), '沒開深色就什麼都不做')

    def test_old_browsers_fall_back_to_original(self):
        """太舊的瀏覽器（不認得 :has()，iOS 15.3／Chrome 104 以前）套皮膚只會套到一半：一律退回原版。
        真的行為由瀏覽器檢查驗（交接檔的 old_browser）；這裡守住：<head> 那段在決定深色之前就先把 data-skin 拿掉、
        portal_v10.js 用同一個判斷而且排在比對「上一頁的皮膚」之前、主選單「外觀」不給選；
        以及皮膚樣式真的還在用 :has()（哪天不用了，這個退路就可以拿掉）。"""
        from lxml import etree
        tree = etree.parse(str(MODULE_DIR / 'views' / 'portal_skin_templates.xml'))
        code = tree.xpath("//template[@id='frontend_layout_portal_skin']//script")[0].text or ''
        probe = "CSS.supports('selector(:has(*))')"
        self.assertIn(probe, code)
        self.assertIn("root.removeAttribute('data-skin')", code)
        self.assertLess(code.index("root.removeAttribute('data-skin')"), code.index("localStorage.getItem('cy_theme')"),
                        '先退回原版，再決定深色怎麼套（原版只有手機外殼的頁有深色）')
        js = (MODULE_DIR / 'static' / 'src' / 'js' / 'portal_v10.js').read_text(encoding='utf-8')
        self.assertIn(probe, js, '兩邊要是同一個判斷')
        self.assertLess(js.index("if (!skinsSupported()) document.documentElement.removeAttribute('data-skin');"),
                        js.index('function keepSkinInStep'), '要在比對「上一頁的皮膚」之前，不然會一直重新抓')
        picker = js[js.index('(function setupSkinPicker() {'):]
        self.assertIn('var tooOld = !skinsSupported();', picker)
        self.assertIn('if (tooOld || code === wanted) return;', picker, '舊瀏覽器不可以換皮膚')
        self.assertIn('grid.hidden = true', picker, '六張預覽收起來')
        self.assertTrue(any(':has(' in self._css(path.name) for path in sorted(SKIN_DIR.glob('*.css'))),
                        '皮膚樣式已經不用 :has() 了：這個退路可以拿掉')

    def test_glass_notices_on_the_sky_get_a_light_base(self):
        """玻璃亮色：內容區最外層、行內樣式寫的淡色框（「工程資訊已儲存」「儲存失敗」「匯入結果」）直接放在天空上，
        紅字綠字的對比只有 4.0～4.3 → 樣式替它墊一層半透明白。真的對比由瀏覽器檢查量（交接檔的 banner_sweep）；
        這裡守住：那條規則還在，而且模板裡這種框的寫法它對得到（寫法一改，規則就默默失效）。"""
        from lxml import etree
        css = self._css('skin_glass.css')
        rule = re.search(r'html\[data-skin="glass"\]:not\(\[data-theme="dark"\]\) \.cy-content > div\[style\*="([^"]+)"\] \{([^}]*)\}', css)
        self.assertTrue(rule, '玻璃亮色替天空上的淡色框墊底的那條規則不見了')
        hook, body = rule.group(1), rule.group(2)
        self.assertIn('background-image: linear-gradient(rgba(255, 255, 255, 0.7), rgba(255, 255, 255, 0.7)) !important', body,
                      '行內樣式的 background 會把圖層清掉，要 !important 才墊得上去')
        self.assertIn('background-blend-mode: multiply', body, '少了這個，原本那層淡色會被白蓋掉')
        found = 0
        for path in sorted((MODULE_DIR / 'views').glob('*.xml')):
            for div in etree.parse(str(path)).iter('div'):
                style = div.get('style') or ''
                if not re.search(r'background(-color)?\s*:\s*rgba\(var\(--wb-', style):
                    continue
                parent = div.getparent()
                while parent is not None and parent.tag == 't':
                    parent = parent.getparent()
                # 最外層＝直接在 .cy-content 底下，或是整個模板的第一層（被別的頁 t-call 進內容區）
                if parent is not None and (parent.tag == 'template' or 'cy-content' in (parent.get('class') or '').split()):
                    found += 1
                    self.assertIn(hook, style, '%s 第 %s 行：內容區最外層的淡色框要寫成「%s…」，玻璃款才找得到它'
                                  % (path.name, div.sourceline, hook))
        self.assertGreaterEqual(found, 10, '模板裡應該找得到這種框（工程資訊、編輯工程、工期展延、各個匯入頁）')

    def test_templates_survive_a_rollback(self):
        """退回舊程式、資料庫還留著皮膚的模板時不可以 500：兩個模板都先確認模型在不在；句子裡的圖示只看樣板變數。"""
        text = (MODULE_DIR / 'views' / 'portal_skin_templates.xml').read_text(encoding='utf-8')
        uses = re.findall(r"env\['construction\.portal\.skin'\]", text)
        guards = re.findall(r"'construction\.portal\.skin' in env", text)
        self.assertGreaterEqual(len(guards), 3, '<html> 的兩個屬性和「外觀」選單各要擋一次')
        html_attrs = re.findall(r'<attribute name="t-att-data-skin[\w-]*">(.*?)</attribute>', text)
        self.assertEqual(len(html_attrs), 2, '<html> 上寫兩個：data-skin、data-skin-scope')
        for expr in html_attrs:
            self.assertTrue(expr.startswith("'construction.portal.skin' in env and "), expr)
        self.assertNotIn("request.env['construction.portal.skin']", text, '用 env，沒有請求的地方（排程寄信）也畫得出來')
        self.assertTrue(uses)
        for path in sorted((MODULE_DIR / 'views').glob('*.xml')):
            if path.name == 'portal_skin_templates.xml':
                continue
            self.assertNotIn('construction.portal.skin', path.read_text(encoding='utf-8'), path.name)

    def test_nothing_clickable_is_hidden(self):
        """皮膚可以不顯示的只有這幾個純裝飾：麵包屑／分隔線的假元素、選單角落的小箭頭、天數底下的 DAY、快速新增的加號。"""
        allowed = ('::before', '::after', '.cy-hud-menu-avatar-chevron', '.cy-hud-day-num + div', ':has(.cy-hud-day-num:empty) .cy-hud-left',
                   '.cy-res-quick > .cy-hud-resbox-val', '::-webkit-scrollbar')
        for path in SKIN_DIR.glob('*.css'):
            for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', self._css(path.name)):
                if not re.search(r'display:\s*none|visibility:\s*hidden', body):
                    continue
                for one in split_selectors(selector):
                    if one.strip().startswith('.cy-skin-mini-'):       # 外觀選單裡的示意小圖，不是真的元件
                        continue
                    self.assertTrue(one.strip().endswith(allowed), f'{path.name}: {one.strip()}')


    def test_script_built_controls_follow_the_skin(self):
        """選了檢查類型、選了照片之後才由程式組出來的按鈕與欄位，尺寸寫死在標籤上（28～42px 高、13px 字）。
        皮膚靠「style 裡有這幾個字」或 class 去對，把可以點的範圍撐到 44px、欄位字級撐到 16px。
        程式那邊的寫法一改，樣式就默默失效，所以兩邊一起守。真的尺寸由瀏覽器實際操作去量（交接檔的 dyn_states、input_font）。"""
        css = self._css('skin_base.css')
        js = (MODULE_DIR / 'static' / 'src' / 'js' / 'portal_v10.js').read_text(encoding='utf-8')

        def px(selector, prop):
            rule = re.search(r'(?m)^html\[data-skin\] %s \{([^}]*)\}' % re.escape(selector), css)
            self.assertTrue(rule, '皮膚少了這條：%s' % selector)
            found = re.search(r'(?<![\w-])%s:\s*(\d+)px' % re.escape(prop), rule.group(1))
            self.assertTrue(found, '%s 沒有寫 %s' % (selector, prop))
            return int(found.group(1))

        # 程式裡寫死的那幾個字 → 樣式拿來對的鉤子（兩邊要一模一樣，含空格）
        for inline, selector in (('min-height: 40px; font-size: 0.85rem;', '.cy-v10-app .form-control[style*="min-height: 40px"]'),
                                 (' min-height: 42px; border: 1px solid var(--wb-line);',
                                  '.cy-v10-app :is([style*="min-height:42px"], [style*="min-height: 42px"])')):
            self.assertIn(inline, js, '程式裡這段寫法變了，皮膚對不到：%s' % inline)
            self.assertGreaterEqual(px(selector, 'min-height'), 44, selector)
        for cls, selector, props in (('measure-val', '.cy-v10-app .measure-val', ('height', 'min-height')),
                                     ('measure-del', '.cy-v10-app .measure-del', ('min-width', 'min-height')),
                                     ('measure-add', '.cy-v10-app .measure-add', ('min-height',)),
                                     ('batch-photo-remove', '.batch-photo-remove', ('width', 'height'))):
            self.assertRegex(js, r'[\'" ]%s[\'"]' % cls, '程式不再用 .%s 這個 class' % cls)
            for prop in props:
                self.assertGreaterEqual(px(selector, prop), 44, '%s 的 %s' % (selector, prop))
        # 地圖資訊欄的收合鈕（資訊欄拉開才出現）
        for prop in ('width', 'height'):
            self.assertGreaterEqual(px('.cy-sheet-collapse', prop), 44, '地圖資訊欄的收合鈕')
        # 欄位字級：寫死在標籤上的小字一律撐到 16px（iPhone 點進小於 16px 的欄位會把整頁放大）
        font = re.search(r'html\[data-skin\] \.cy-v10-app :is\(input:not\(([^)]*)\), select, textarea\)\[style\*="font-size"\] \{ font-size: (\d+)px !important; \}', css)
        self.assertTrue(font, '把寫死的欄位字級撐到 16px 的那條不見了')
        self.assertGreaterEqual(int(font.group(2)), 16)
        for kind in ('checkbox', 'radio', 'range', 'file', 'hidden'):
            self.assertIn('[type="%s"]' % kind, font.group(1), '不是打字用的欄位不要動')
        # 改工程編號：按了筆才出現的欄位與「儲存」「取消」。程式用 display: inline-flex 打開它，皮膚靠這幾個字認「正在編輯」
        self.assertIn("edit.style.display = 'inline-flex'", js, '改工程編號那一組的開法變了，皮膚認不到「正在編輯」')
        self.assertGreaterEqual(px('.cy-v10-app .cy-code-input', 'min-height'), 44)
        self.assertGreaterEqual(px('.cy-v10-app :is(.cy-code-save-btn, .cy-code-cancel-btn)', 'min-height'), 44)
        self.assertIn('.cy-code-edit[style*="inline-flex"]', css)
        # 欄位把寬度交給 flex（基準寬 0）只可以寫在「程式用 inline-flex 打開」的那個狀態底下。
        # 不分狀態都寫的話，區塊一旦用別的方式顯示，欄位就只剩內距那麼寬（2026-12-24 量到 26px）
        for selectors, body in re.findall(r'(?m)^(html\[data-skin\][^{\n]*\.cy-code-input[^{\n]*) \{([^}]*)\}', css):
            if re.search(r'(?<![\w-])width:\s*0(?![\w.%])', body):
                self.assertIn('.cy-code-edit[style*="inline-flex"] > .cy-code-input', selectors, '「寬度 0」要跟著 inline-flex 那個狀態')
        # 照片地圖搜尋列的「清除」（打了字才出現）
        for prop in ('min-width', 'min-height'):
            self.assertGreaterEqual(px('.cy-map-search-clear', prop), 44, '照片地圖搜尋列的清除鈕')
        # 時程圖點橫條的日期框：右上角的「×」是 44px 見方，框至少要一樣高，「×」才不會露到深色框外面
        # （沒有內容的框只有 24px 高，白色的「×」有一半落在頁面底色上，2026-12-24 量到對比 1.2）
        timeline = (MODULE_DIR / 'static' / 'src' / 'css' / 'portal_timeline.css').read_text(encoding='utf-8')
        close = re.search(r'\.cy-tl-tip-close \{[^}]*?width: (\d+)px; height: (\d+)px', timeline)
        self.assertTrue(close, '時程圖日期框的關閉鈕寫法變了')
        self.assertGreaterEqual(px('.cy-tl-tip', 'min-height'), int(close.group(2)))

    def test_water_level_controls_are_big_enough(self):
        """水位頁的按鈕（24 小時／7 天／30 天、自訂區間、地圖的顯示切換、回看的 ‹ ›、回到現在）原本 36～38px，
        自訂區間的日期與時 13px 字。瀏覽器檢查以前把 wl- 開頭的元件整個跳過，2026-12-24 補量後補到 44px、欄位 16px。
        樣式寫在別的模組（water_level_core），這裡守住皮膚那幾條，以及模板還在用這些 class。"""
        css = self._css('skin_base.css')
        views = (MODULE_DIR / 'views' / 'portal_water_level_templates.xml').read_text(encoding='utf-8')

        def rule(selector):
            found = re.search(r'(?m)^html\[data-skin\] %s \{([^}]*)\}' % re.escape(selector), css)
            self.assertTrue(found, '皮膚少了這條：%s' % selector)
            return found.group(1)

        def px(body, prop):
            found = re.search(r'(?<![\w-])%s:\s*(\d+)px' % re.escape(prop), body)
            self.assertTrue(found, '沒有寫 %s：%s' % (prop, body))
            return int(found.group(1))

        buttons = ':is(.wl-range, .wl-custom-toggle, .wl-custom-apply, .wl-custom-clear, .wl-map-mode, .wl-replay-exit)'
        self.assertGreaterEqual(px(rule(buttons), 'min-height'), 44)
        fields = rule(':is(.wl-custom-date, .wl-custom-hour)')
        self.assertGreaterEqual(px(fields, 'min-height'), 44)
        self.assertGreaterEqual(px(fields, 'font-size'), 16, 'iPhone 點進小於 16px 的欄位會把整頁放大')
        step = rule('.wl-replay-step')
        self.assertGreaterEqual(px(step, 'width'), 44)
        self.assertGreaterEqual(px(step, 'height'), 44)
        self.assertGreaterEqual(px(rule('.wl-replay-range'), 'min-height'), 44)
        self.assertGreaterEqual(px(rule('.wl-chart-empty-cta'), 'min-height'), 44, '圖上沒有資料時的「改看最近 7 天」')
        # 標題列的小鈕：看起來不變，可以點的範圍用 ::after 往上下撐開（30px＋上下各 11px）
        grow = rule(':is(.wl-export-btn, .wl-table-toggle)::after')
        inset = re.search(r'inset:\s*-(\d+)px', grow)
        self.assertTrue(inset, grow)
        self.assertGreaterEqual(22 + 2 * int(inset.group(1)), 44, '「水位歷程資料」那顆只有 22px 高')
        self.assertIn('position: relative', rule(':is(.wl-export-btn, .wl-table-toggle)'))
        for cls in ('wl-range', 'wl-custom-toggle', 'wl-custom-apply', 'wl-custom-clear', 'wl-map-mode', 'wl-replay-exit',
                    'wl-custom-date', 'wl-custom-hour', 'wl-replay-step', 'wl-replay-range', 'wl-export-btn', 'wl-table-toggle',
                    'wl-chart-empty-cta'):
            self.assertRegex(views, r'class="[^"]*\b%s\b' % cls, '水位頁不再用 .%s，皮膚那條對不到東西' % cls)

    def test_glass_sky_keeps_text_readable(self):
        """玻璃款的天空是固定不動的一層，每一段字都會捲到天空最深（亮色）或最亮（深色）的位置上。
        2026-12-24 用最不利的位置重量：亮色 19 頁、深色 65 頁有字不到 4.5——左邊那朵雲太深（0.5）、深色兩團光太亮（0.55／0.5）、
        深色卡片只是疊一層 13% 的淡色（底幾乎就是天空）。這裡守住調過之後的上限，並拿當時量到的最不利顏色驗文字色；
        真的畫面由瀏覽器檢查量（交接檔的 sky_worst、SKY_WORST=1）。"""
        css = self._css('skin_glass.css')

        def block(selector):
            found = re.search(r'(?m)^%s \{(.*?)\n\}' % re.escape(selector), css, flags=re.S)
            self.assertTrue(found, selector)
            return dict((name, ' '.join(value.split())) for name, value in re.findall(r'(--wb-[\w-]+):\s*(.*?);', found.group(1), flags=re.S))

        def rgb(text):
            text = text.strip()
            if text.startswith('#'):
                return [int(text[i:i + 2], 16) for i in (1, 3, 5)], 1.0
            parts = [float(x) for x in re.match(r'rgba?\(([^)]*)\)', text).group(1).split(',')]
            return parts[:3], (parts[3] if len(parts) > 3 else 1.0)

        def lum(color):
            chan = [c / 255 for c in color]
            chan = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in chan]
            return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2]

        def contrast(one, two):
            high, low = max(lum(one), lum(two)), min(lum(one), lum(two))
            return (high + 0.05) / (low + 0.05)

        def over(top, alpha, bottom):
            return [t * alpha + b * (1 - alpha) for t, b in zip(top, bottom)]

        def layers(sky):
            """每一層漸層：(位置, 第一個顏色, 透明度)。"""
            out = []
            for kind, body in re.findall(r'(radial|linear)-gradient\(((?:[^()]|\([^()]*\))*)\)', sky):
                where = body.split(',')[0].strip()
                color, alpha = rgb(re.search(r'rgba?\([^)]*\)|#[0-9A-Fa-f]{6}', body).group(0))
                out.append((kind, where, color, alpha))
            return out

        text_names = ('--wb-t1', '--wb-t2', '--wb-t3', '--wb-amber', '--wb-blue', '--wb-red', '--wb-green',
                      '--wb-warn', '--wb-orange', '--wb-teal', '--wb-notice')

        # ── 亮色 ──
        light = block('html[data-skin="glass"]')
        sky = layers(light['--wb-sk-sky'])
        linear = [layer for layer in sky if layer[0] == 'linear']
        self.assertEqual(len(linear), 1)
        self.assertGreaterEqual(lum(linear[0][2]), 0.58, '亮色天空最上面那一段不可以再深')
        clouds = [layer for layer in sky if layer[0] == 'radial' and lum(layer[2]) < lum(linear[0][2])]
        self.assertEqual(len(clouds), 2, '亮色天空有兩朵比底色深的雲')
        left = [layer for layer in clouds if 'at -' in layer[1]]
        self.assertEqual(len(left), 1, '左邊那朵雲（圓心在畫面左邊外面）')
        self.assertLessEqual(left[0][3], 0.22, '左邊那朵雲是整片天空最深的地方：再加深，直接寫在天空上的字就不到 4.5')
        self.assertLessEqual(max(layer[3] for layer in clouds), 0.45)
        drop = re.findall(r'rgba\([^)]*\)', light['--wb-sk-shadow'])[-1]
        self.assertLessEqual(rgb(drop)[1], 0.4, '卡片下緣的陰影會把緊貼在卡片下面的小字壓暗')
        sky_floor = [177, 202, 230]            # 2026-12-24 量到的最深處 #B1CAE6（四種寬度裡最深的）
        for name in text_names:
            self.assertGreaterEqual(contrast(rgb(light[name])[0], sky_floor), 4.9,
                                    '亮色 %s 直接寫在天空最深處要留得住 4.5（卡片陰影還會再壓暗一點，所以抓 4.9）' % name)

        # ── 深色 ──
        dark = block('html[data-skin="glass"][data-theme="dark"]')
        for kind, where, color, alpha in layers(dark['--wb-sk-sky']):
            if kind == 'radial':
                self.assertLessEqual(alpha, 0.3, '深色天空的光再亮，字捲到那裡就不到 4.5（%s）' % where)
        sky_ceiling = [54, 80, 113]            # 2026-12-24 量到的最亮處 #365071（四種寬度裡最亮的，含等高線）
        card, card_alpha = rgb(dark['--wb-sk-card'])
        self.assertGreaterEqual(card_alpha, 0.6, '深色卡片要夠實：只疊一層淡色的話，底幾乎就是天空')
        on_card = over(card, card_alpha, sky_ceiling)
        tint, tint_alpha = rgb(dark['--wb-sk-btn2'])
        button_on_card = over(tint, tint_alpha, on_card)
        button_on_sky = over(tint, tint_alpha, sky_ceiling)
        for name in text_names:
            color = rgb(dark[name])[0]
            self.assertGreaterEqual(contrast(color, sky_ceiling), 4.7, '深色 %s 直接寫在天空最亮處' % name)
            self.assertGreaterEqual(contrast(color, on_card), 4.7, '深色 %s 寫在卡片上（卡片後面是天空最亮處）' % name)
            self.assertGreaterEqual(contrast(color, button_on_card), 4.5, '深色 %s 寫在卡片裡的淡色按鈕上' % name)
        ink = rgb(dark['--wb-sk-btn2-ink'])[0]
        self.assertGreaterEqual(contrast(ink, button_on_sky), 4.7, '直接放在天空上的次要按鈕（拍照、從相簿選擇）的字')
        # 行內樣式上色的標籤（✓ 合格 5／✗ 缺失 0）直接放在亮色天空上：跟提示條同一個做法墊底
        badge = re.search(r'html\[data-skin="glass"\]:not\(\[data-theme="dark"\]\) \.cy-badge\[style\*="([^"]+)"\] \{([^}]*)\}', css)
        self.assertTrue(badge, '替天空上的行內上色標籤墊底的那條不見了')
        self.assertIn('background-blend-mode: multiply', badge.group(2))
        views = (MODULE_DIR / 'views' / 'portal_inspection_templates.xml').read_text(encoding='utf-8')
        self.assertIn('class="cy-badge" style="%s' % badge.group(1), views, '模板裡那一排標籤的寫法變了，玻璃款對不到')

    def test_water_level_state_colours_carry_their_text(self):
        """水位頁的狀態色（正常、三級～一級、低水位、離線、未知）是標籤與圓點的底色，上面的字皮膚統一用 --wb-on-brand；
        「那個時段沒有讀值」的淡灰例外，字用 --wb-t1。水位模組自己的顏色配白字有幾個不到 4.5（低水位三級 2.6、二級 3.7、沒有讀值 1.9），
        皮膚在 skin_base.css「水位監測」那一段蓋掉。這裡把兩邊的顏色讀出來算：每個底色配它上面的字都要 ≥ 4.5。
        水位模組加新的狀態色、或改了顏色，這支會先知道。"""
        source = MODULE_DIR.parent / 'water_level_core' / 'static' / 'src' / 'css' / 'water_level_frontend.css'
        if not source.exists():
            self.skipTest('這個環境沒有 water_level_core 的原始碼')
        module_css = re.sub(r'/\*.*?\*/', '', source.read_text(encoding='utf-8'), flags=re.S)
        css = self._css('skin_base.css')

        def variables(text, selector):
            """同一個選擇器的每一塊合起來（後面的蓋前面的）。"""
            found = {}
            for body in re.findall(r'(?m)^%s \{([^}]*)\}' % re.escape(selector), text):
                found.update(re.findall(r'(--wb-[\w-]+):\s*(#[0-9A-Fa-f]{6})\b', body))
            return found

        def lum(color):
            chan = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            chan = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in chan]
            return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2]

        def contrast(one, two):
            high, low = max(lum(one), lum(two)), min(lum(one), lum(two))
            return (high + 0.05) / (low + 0.05)

        nodata_rule = re.search(r'(?m)^html\[data-skin\] :is\(([^)]*)\) \{ color: var\(--wb-t1\); \}', css)
        self.assertTrue(nodata_rule, '「沒有讀值」的淡灰標籤改用一般文字色的那條不見了')
        for hook in ('.wl-marker.is-nodata', '.wl-ov-tag.is-nodata', '.wl-status.is-nodata', '.wl-chip-nodata'):
            self.assertIn(hook, nodata_rule.group(1))
            self.assertIn(hook + ' ', module_css.replace(',', ' ').replace('{', ' { '), '水位模組不再用 %s' % hook)

        themes = (
            ('亮色', variables(module_css, ':root'), variables(css, 'html[data-skin]:not([data-theme="dark"])'), variables(css, 'html[data-skin]')),
            ('深色', variables(module_css, '[data-theme="dark"]'), variables(css, 'html[data-skin][data-theme="dark"]'),
             variables(css, 'html[data-skin][data-theme="dark"]')),
        )
        checked = 0
        for theme, module_vars, skin_vars, base_vars in themes:
            on_brand, text = base_vars['--wb-on-brand'], base_vars['--wb-t1']
            states = [name for name in module_vars if name.startswith('--wb-wl-')
                      and name not in ('--wb-wl-water', '--wb-wl-pump-start', '--wb-wl-pump-stop')]   # 這三個是線與小字的顏色，不當底
            self.assertGreaterEqual(len(states), 10, '水位模組的狀態色讀不到，這支測試要跟著它的寫法改')
            for name in states:
                colour = skin_vars.get(name, module_vars[name])
                ink = text if name == '--wb-wl-nodata' else on_brand
                self.assertGreaterEqual(contrast(colour, ink), 4.5,
                                        '%s %s（%s）配上面的字 %s 不到 4.5：在 skin_base.css「水位監測」替皮膚另外給一個顏色' % (theme, name, colour, ink))
                checked += 1
        self.assertGreaterEqual(checked, 20)
        # 每一款自己換掉 --wb-on-brand 或 --wb-t1 的話，上面只驗共用的那一組就不夠了
        for path in SKIN_DIR.glob('skin_*.css'):
            if path.name in ('skin_base.css', 'skin_picker.css', 'skin_icons.css'):
                continue
            self.assertNotIn('--wb-on-brand:', self._css(path.name), '%s 自己換了 --wb-on-brand：這支測試要把它也算進去' % path.name)

    def test_glass_sky_sits_behind_everything(self):
        """玻璃款的天空是固定的一層（.cy-v10-app::before／::after，position: fixed）。它必須排在所有內容後面：
        .cy-v10-app 自己另開一層（isolation、z-index、transform…）的話，天空會連同整個 .cy-v10-app 疊到它前面的兄弟元素上，
        公告模組掛在 <main> 前面的維護預告橫幅就整條被蓋住（2026-12-24 量到）。外層的底色也要拿掉，不然會畫在天空上面。
        瀏覽器裡的樣子要真的建一筆維護預告去量（交接檔的 release_states）；這裡守住寫法。"""
        layered = ('isolation', 'z-index', 'transform', 'filter', 'backdrop-filter', 'opacity', 'will-change', 'contain',
                   'mix-blend-mode', 'clip-path', 'mask', 'perspective')

        def top_level(text):
            """用逗號拆選擇器，括號裡的逗號（:is(a, b)）不算。"""
            parts, depth, start = [], 0, 0
            for index, char in enumerate(text):
                depth += (char == '(') - (char == ')')
                if char == ',' and not depth:
                    parts.append(text[start:index])
                    start = index + 1
            return parts + [text[start:]]

        def is_app_itself(selector):
            """這個選擇器選到的是 .cy-v10-app 本身（不是它裡面的東西）。"""
            selector = selector.strip()
            if re.search(r'\.cy-v10-app$', selector):
                return True
            group = re.search(r':(?:is|where)\(([^()]*)\)$', selector)
            return bool(group and any(item.strip() == '.cy-v10-app' for item in group.group(1).split(',')))

        seen = 0
        for name in ('skin_base.css', 'skin_glass.css'):
            text = re.sub(r'/\*.*?\*/', '', self._css(name), flags=re.S)
            for selectors, body in re.findall(r'([^{}]+)\{([^{}]*)\}', text):
                for selector in top_level(selectors):
                    if not is_app_itself(selector):
                        continue
                    seen += 1
                    for prop in layered:
                        self.assertNotRegex(body, r'(?<![\w-])%s\s*:' % re.escape(prop),
                                            '%s 的「%s」讓 .cy-v10-app 自己另開一層（%s）' % (name, selector.strip(), prop))
        self.assertGreaterEqual(seen, 2, '找不到 .cy-v10-app 的規則，這支測試要跟著寫法改')
        css = self._css('skin_glass.css')
        for pseudo in ('before', 'after'):
            layer = re.search(r'(?m)^html\[data-skin="glass"\] \.cy-v10-app::%s \{([^}]*)\}' % pseudo, css)
            self.assertTrue(layer, '天空那一層（::%s）不見了' % pseudo)
            self.assertRegex(layer.group(1), r'position:\s*fixed')
            depth = re.search(r'z-index:\s*(-?\d+)', layer.group(1))
            self.assertTrue(depth and int(depth.group(1)) < 0, '天空那一層要用負的 z-index 排到內容後面')
        outer = re.search(r'(?m)^html\[data-skin="glass"\] #wrapwrap:has\(\.cy-v10-app\),\n'
                          r'html\[data-skin="glass"\] #wrapwrap:has\(\.cy-v10-app\) > main \{([^}]*)\}', css)
        self.assertTrue(outer, '外層 #wrapwrap、main 的底色要拿掉（不然會畫在天空上面）')
        self.assertRegex(outer.group(1), r'background:\s*none')

    def test_release_popup_button_follows_the_skin(self):
        """公告模組的「系統更新公告」跳窗掛在每一頁的 <main> 後面（不在 .cy-v10-app 裡）。有外殼的頁面上「原生頁」那組
        按鈕樣式對不到它，「知道了」是核心的紫色、35px 高（2026-12-24 量到 68×35）。皮膚靠 #cyReleaseAnnouncement 去對，
        而且要跟原生頁上的主要按鈕同一個樣子（同一個跳窗在兩種頁面不該長得不一樣）。"""
        css = self._css('skin_base.css')
        button = re.search(r'(?m)^html\[data-skin\] #cyReleaseAnnouncement \.btn \{([^}]*)\}', css)
        self.assertTrue(button, '跳窗按鈕那條不見了')
        height = re.search(r'min-height:\s*(\d+)px', button.group(1))
        self.assertTrue(height and int(height.group(1)) >= 44, '「知道了」要有 44px 高')
        primary = re.search(r'(?m)^html\[data-skin\] #cyReleaseAnnouncement \.btn-primary \{([^}]*)\}', css)
        native = re.search(r'(?m)^html\[data-skin\] #wrapwrap:not\(:has\(\.cy-v10-app\)\) \.btn-primary \{([^}]*)\}', css)
        self.assertTrue(primary and native, '主要按鈕的顏色那兩條少了一條')
        self.assertEqual(primary.group(1).strip(), native.group(1).strip(), '跳窗的「知道了」要跟原生頁的主要按鈕同一個樣子')
        template = MODULE_DIR.parent / 'construction_release' / 'views' / 'portal_announcement_templates.xml'
        if template.exists():      # 公告模組那邊的寫法變了，皮膚對不到，這裡要先知道
            xml = template.read_text(encoding='utf-8')
            self.assertIn('id="cyReleaseAnnouncement"', xml)
            self.assertRegex(xml, r'class="btn btn-primary" id="cyReleaseAnnouncementAck"')

    def test_switcher_menu_goes_over_the_bottom_nav(self):
        """切換工程的選單畫在頂列的層裡（頂列的 z-index 是 100），底部導覽是 1030：選單的下緣伸到導覽那邊就被蓋住。
        直的手機碰不到；橫放（844×390）選單最後一項有一半在導覽後面，玻璃款連中間都點不到（2026-12-24 量到）。
        選單開著的時候頂列要排到導覽上面，而且不可以高過主選單的遮罩。"""
        css = self._css('skin_base.css')
        mobile = (MODULE_DIR / 'static' / 'src' / 'css' / 'portal_mobile.css').read_text(encoding='utf-8')
        nav = int(re.search(r'(?m)^\.cy-bottom-nav \{[^}]*?z-index:\s*(\d+)', mobile).group(1))
        backdrop = int(re.search(r'(?m)^\.offcanvas-backdrop \{[^}]*?z-index:\s*(\d+)', mobile).group(1))
        rule = re.search(r'(?m)^(html\[data-skin\] [^{\n]*:has\(\.cy-switcher-menu:not\(\[hidden\]\)\)) \{([^}]*)\}', css)
        self.assertTrue(rule, '選單開著時把頂列往上排的那條不見了')
        for bar in ('.cy-hud,', '.cy-home .cy-hud-top'):     # 首頁固定在上面的是 .cy-hud-top（.cy-hud 攤平了），其他頁是 .cy-hud
            self.assertIn(bar, rule.group(1))
        level = int(re.search(r'z-index:\s*(\d+)', rule.group(2)).group(1))
        self.assertGreater(level, nav, '要高過底部導覽')
        self.assertLess(level, backdrop, '不可以高過主選單的遮罩')
        # 這條靠「選單有沒有 hidden」判斷開著沒有：樣板與程式的寫法要對得上
        self.assertRegex((MODULE_DIR / 'views' / 'portal_templates.xml').read_text(encoding='utf-8'), r'class="cy-switcher-menu"[^>]*hidden="hidden"')
        script = (MODULE_DIR / 'static' / 'src' / 'js' / 'portal_v10.js').read_text(encoding='utf-8')
        self.assertIn('menu.hidden = false', script)
        self.assertIn('menu.hidden = true', script)

    def test_map_buttons_stay_reachable_on_short_screens(self):
        """照片地圖右下的兩顆圓鈕從底部往上直排（106px）、右上的圖例鈕從頂部往下排。手機橫放時地圖只剩一百多 px 高，
        圓鈕會疊到圖例鈕上面、圖例點不到（原版也是；2026-12-24 用 844×390 量到），360 高的時候上面那顆圓鈕還會被篩選列蓋住。
        皮膚在畫面很矮的時候：圓鈕改橫排，圖例鈕往左讓出所有圓鈕，圖例內容橫排放在鈕的左邊。"""
        css = self._css('skin_base.css')
        photo_map = (MODULE_DIR / 'static' / 'src' / 'css' / 'portal_photos_map.css').read_text(encoding='utf-8')
        group = re.search(r'(?m)^\.cy-map-fab-group \{([^}]*)\}', photo_map).group(1)
        fab = re.search(r'(?m)^\.cy-map-fab \{([^}]*)\}', photo_map).group(1)
        edge = int(re.search(r'right:\s*(\d+)px', group).group(1))
        gap = int(re.search(r'gap:\s*(\d+)px', group).group(1))
        width = int(re.search(r'width:\s*(\d+)px', fab).group(1))
        template = (MODULE_DIR / 'views' / 'portal_photo_map_templates.xml').read_text(encoding='utf-8')
        count = len(re.findall(r'class="cy-map-fab[ "]', template))
        self.assertGreaterEqual(count, 2, '照片地圖圓鈕的寫法變了')
        block = re.search(r'@media \(max-height: (\d+)px\) \{\s*((?:html\[data-skin\] \.cy-map-(?:fab-group|legend-chip)[^{]*\{[^}]*\}\s*)+)\}', css)
        self.assertTrue(block, '畫面很矮時重排地圖按鈕的那一段不見了')
        # 直的手機最矮也有 568（iPhone SE 第一代）：這一段不可以在直的手機生效；橫放的大手機（430 高）要算進去
        self.assertLess(int(block.group(1)), 568)
        self.assertGreaterEqual(int(block.group(1)), 430)
        row = re.search(r'html\[data-skin\] \.cy-map-fab-group \{([^}]*)\}', block.group(2))
        self.assertTrue(row and re.search(r'flex-direction:\s*row\b', row.group(1)), '圓鈕要改成橫排')
        chip = re.search(r'html\[data-skin\] \.cy-map-legend-chip \{([^}]*)\}', block.group(2))
        self.assertTrue(chip, '圖例鈕往左讓的那條不見了')
        right = re.search(r'right:\s*calc\(([^)]*)\)', chip.group(1))
        self.assertTrue(right, '圖例鈕往左讓多少要寫成算式（圓鈕靠右的距離＋每顆圓鈕的寬與間隔）')
        shift = sum(int(n) for n in re.findall(r'(\d+)px', right.group(1)))
        # 橫排的圓鈕佔：靠右的距離＋每顆的寬＋中間的間隔；圖例鈕要在它們左邊再留一點空
        self.assertGreaterEqual(shift, edge + count * width + (count - 1) * gap + 8, '圖例鈕要讓出所有圓鈕（加了新的圓鈕要一起改）')
        body = re.search(r'html\[data-skin\] \.cy-map-legend-chip\.open \.cy-legend-body \{([^}]*)\}', block.group(2))
        self.assertTrue(body and 'grid' in body.group(1), '圖例內容要橫排（往下排會伸到資訊欄後面）')

    def test_dark_logo_underlay_keeps_the_bar_height(self):
        """原生頁（工程列表、帳號）深色時，公司標誌墊一塊淺底才看得到。墊的那一圈不可以把頂欄撐高：
        2026-12-24 量到深色的頂欄比亮色高 8px，切深色時整頁往下跳。上下的內距要用一樣大的負外距抵掉。"""
        css = self._css('skin_base.css')
        rule = re.search(r'(?m)^html\[data-skin\]\[data-theme="dark"\] #wrapwrap > header \.navbar-brand\.logo img \{([^}]*)\}', css)
        self.assertTrue(rule, '深色標誌墊底的那條不見了')
        padding = re.search(r'padding:\s*(\d+)px', rule.group(1))
        margin = re.search(r'margin:\s*-(\d+)px 0', rule.group(1))
        self.assertTrue(padding and margin, '上下的內距要用負的外距抵掉')
        self.assertEqual(padding.group(1), margin.group(1))
        self.assertIn('box-sizing: content-box', rule.group(1))

    def test_empty_chart_words_are_not_crossed_by_chart_lines(self):
        """水位歷程圖沒有資料時，說明（兩行字＋「改看最近 7 天」）是疊在圖上的透明層；圖照樣畫格線與警戒線，線會從字的後面穿過去。
        2026-12-24 電腦寬度量到「改看最近 7 天」剛好壓在一條格線上，卡片藍只剩 4.36。
        三段字都要墊一塊實色的底，顏色跟所在的卡片一樣（平常看不出來），而且不可以因此改變排版。"""
        css = self._css('skin_base.css')
        words = ('.wl-chart-empty-title', '.wl-chart-empty-sub', '.wl-chart-empty-cta')
        covered = set()
        for selector, body in re.findall(r'(?m)^html\[data-skin\] ([^{\n]+) \{([^}]*)\}', css):
            if re.search(r'(?<![\w-])background:\s*var\(--wb-bg2\)', body):
                covered.update(word for word in words if re.search(re.escape(word) + r'(?![\w-])', selector))
        self.assertEqual(covered, set(words), '空圖說明的三段字都要墊卡片色的底')
        # 墊的底要是實色：每一款、亮色與深色的 --wb-bg2 都是六碼色（半透明的話線還是透得過來）
        for name in ('skin_base.css', 'skin_card.css', 'skin_glass.css', 'skin_widget.css', 'skin_today.css'):
            values = re.findall(r'--wb-bg2:\s*([^;]+);', self._css(name))
            for value in values:
                self.assertRegex(value.strip(), r'^#[0-9A-Fa-f]{6}$', '%s 的 --wb-bg2 不是實色' % name)
        self.assertTrue(re.findall(r'--wb-bg2:', self._css('skin_base.css')), '共用檔要有 --wb-bg2')
        # 兩行字用外擴的影子墊寬，不加內距、不加邊框（會讓長的說明提早換行、把按鈕往下推）
        halo = re.search(r'(?m)^html\[data-skin\] :is\(\.wl-chart-empty-title, \.wl-chart-empty-sub\) \{([^}]*)\}', css)
        self.assertTrue(halo, '兩行說明外擴墊底的那條不見了')
        self.assertRegex(halo.group(1), r'box-shadow:\s*0 0 0 \d+px var\(--wb-bg2\)')
        for prop in ('padding', 'margin', 'border:', 'border-width'):
            self.assertNotIn(prop, halo.group(1))
        # 卡片的底色寫在別的模組（water_level_core）：它換了顏色，這裡墊的顏色要跟著換
        core = MODULE_DIR.parent / 'water_level_core' / 'static' / 'src' / 'css' / 'water_level_frontend.css'
        if core.exists():
            self.assertRegex(core.read_text(encoding='utf-8'), r'(?m)^\.wl-card \{[^}]*background:\s*var\(--wb-bg2\)')
        views = (MODULE_DIR / 'views' / 'portal_water_level_templates.xml').read_text(encoding='utf-8')
        for word in words:
            self.assertIn('class="%s"' % word[1:], views)

    def test_dashboard_ratio_view_follows_the_skin(self):
        """儀表板「施工進度表」的百分比看法是別的模組（construction_company_dashboard，2026-12-24）加的：每個工程一張卡、兩條尺。
        它自己的樣式是原版的（實色白卡、0.72rem 的小字、工程名稱連結只有一行字高）；選了皮膚要跟著這一款走。"""
        css = self._css('skin_base.css')

        def body(selector):
            found = re.search(r'(?m)^html\[data-skin\] \.cy-dash %s \{([^}]*)\}' % re.escape(selector), css)
            self.assertTrue(found, '皮膚少了這一條：%s' % selector)
            return found.group(1)

        def px(text, prop):
            found = re.search(r'(?<![\w-])%s:\s*(-?[\d.]+)px' % re.escape(prop), text)
            self.assertTrue(found, '%s 要寫成 px（%s）' % (prop, text.strip()))
            return float(found.group(1))

        card = body('.cy-ratio-row')
        for want in ('background: var(--wb-sk-card)', 'box-shadow: var(--wb-sk-shadow)', 'border-radius: var(--wb-sk-r)', 'border: 0'):
            self.assertIn(want, card, '百分比看法的卡片要跟各款的卡片同一個樣子')
        # 工程名稱（連結）：一行字高＋上下內距至少 44；內距要用等量的負邊距抵掉，卡片才不會變高
        name = body('.cy-ratio-name')
        pad, pull, size = px(name, 'padding-block'), px(name, 'margin-block'), px(name, 'font-size')
        line = float(re.search(r'line-height:\s*([\d.]+);', name).group(1))
        self.assertGreaterEqual(size * line + pad * 2, 44, '工程名稱的可點範圍不到 44')
        self.assertEqual(pull, -pad, '內距沒有被抵掉，卡片會變高')
        self.assertGreaterEqual(px(name, 'min-width'), 44)
        # 小字不小於 13；說明與日期的左緣＝「工期／進度」的欄寬＋那一列的間距（8px，寫在儀表板模組）
        small = re.search(r'(?m)^html\[data-skin\] \.cy-dash :is\(\.cy-ratio-legend, \.cy-ratio-kind, \.cy-ratio-dates\) \{([^}]*)\}', css)
        self.assertTrue(small, '圖例、「工期／進度」、日期的字級那一條不見了')
        self.assertGreaterEqual(px(small.group(1), 'font-size'), 13)
        self.assertGreaterEqual(px(body('.cy-ratio-text'), 'font-size'), 13)
        indent = px(body('.cy-ratio-kind'), 'width') + 8
        self.assertEqual(px(body('.cy-ratio-text'), 'margin-left'), indent)
        self.assertEqual(px(body('.cy-ratio-dates'), 'margin-left'), indent)
        # 疊在上面的那一條要跟底下的分得開（實色的卡片色）：已過工期右端一道縫、實際進度的細線描一圈邊
        self.assertRegex(body('.cy-ratio-k-elapsed'), r'box-shadow:\s*[\d.]+px 0 0 var\(--wb-bg2\)')
        self.assertRegex(body('.cy-ratio-k-actual'), r'box-shadow:\s*0 0 0 [\d.]+px var\(--wb-bg2\)')
        # 儀表板模組改了 class 名稱或那一列的間距，這裡的樣式會落空：有裝那個模組就對一次
        dash = MODULE_DIR.parent / 'construction_company_dashboard'
        if dash.exists():
            views = (dash / 'views' / 'portal_dashboard_templates.xml').read_text(encoding='utf-8')
            for word in ('cy-ratio-row', 'cy-ratio-name', 'cy-ratio-legend', 'cy-ratio-kind', 'cy-ratio-text', 'cy-ratio-dates', 'cy-ratio-track'):
                self.assertRegex(views, r'class="%s[" ]' % word, '儀表板模組的 %s 不見了' % word)
            self.assertIn('cy-ratio-k-#{', views)
            own = (dash / 'static' / 'src' / 'portal' / 'dashboard.css').read_text(encoding='utf-8')
            self.assertRegex(own, r'(?m)^\.cy-dash \.cy-ratio-line \{[^}]*gap:\s*8px')
            for kind in ('elapsed', 'actual'):
                self.assertRegex(own, r'(?m)^\.cy-dash \.cy-ratio-k-%s \{' % kind)
