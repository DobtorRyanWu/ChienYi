# -*- coding: utf-8 -*-
"""社區水情頁的版面（4.2.0 起與工程頁同一套總覽版面），靠樣板與 CSS／核心 JS 之間的約定成立。

核心的 water_level_frontend.css 把 #wlSplit 在 ≥1100px 排成左右兩欄：左 .wl-col-detail（選定的池：水位控制、
設備溫度、時間範圍、歷程圖），右 .wl-col-map（地圖、顯示切換、圖例、回看）；手機時地圖排在明細上面。
這些包裝或 id 少了、放錯，CSS 不會報錯、頁面也照樣 200，只是版面默默壞掉或 JS 抓不到節點——所以把約定寫成測試。
放寬寬度只掛在水情頁（.cw-water），社區清單頁不跟著變寬。實際排版在 water-odoo/tools/check_community_layout.py。
"""

from lxml import html

from odoo.tests import HttpCase, new_test_user, tagged

PASSWORD = 'cw-layout-Pass-2026'
DETAIL = "//div[@id='wlSplit']/div[contains(concat(' ', @class, ' '), ' wl-col-detail ')]"
MAP = "//div[@id='wlSplit']/div[contains(concat(' ', @class, ' '), ' wl-col-map ')]"
WATER_APP = "//div[contains(concat(' ', @class, ' '), ' cw-app ') and contains(concat(' ', @class, ' '), ' cw-water ')]"


@tagged('post_install', '-at_install')
class TestCommunityPageLayout(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='cw_layout_user', password=PASSWORD, groups='base.group_portal')
        owner = cls.env['res.partner'].create({'name': '測試管委會（版面）'})
        Site = cls.env['water.level.site']
        cls.site = Site.create({'name': '版面測試甲社區', 'site_type': 'community', 'owner_partner_id': owner.id,
                                'member_user_ids': [(6, 0, [cls.user.id])]})
        # 第二個社區讓 /community 停在清單頁（只有一個社區會被直接導進去）
        Site.create({'name': '版面測試乙社區', 'site_type': 'community', 'owner_partner_id': owner.id,
                     'member_user_ids': [(6, 0, [cls.user.id])]})
        cls.env['water.level.tank'].create({
            'name': '版面一號池', 'site_id': cls.site.id,
            'bottom_elevation': 0.0, 'full_elevation': 3.0, 'effective_volume_m3': 30.0,
        })

    def _page(self, url):
        self.authenticate(self.user.login, PASSWORD)
        res = self.url_open(url)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.url.endswith(url), '前提不成立：沒有停在 %s，實際 %s' % (url, res.url))
        return html.fromstring(res.content)

    def test_water_page_overview_layout(self):
        doc = self._page('/community/%s/water' % self.site.id)
        self.assertEqual(len(doc.xpath(WATER_APP)), 1, '水情頁外框要帶 cw-water，大螢幕的放寬規則才套得上')
        for node_id in ('wlReplayBanner', 'wlSummary', 'wlOverview', 'wlOverviewBody', 'wlSplit'):
            self.assertEqual(len(doc.xpath("//*[@id='wlApp']//*[@id='%s']" % node_id)), 1, '#%s 要恰好一個' % node_id)
        self.assertFalse(doc.xpath("//*[@id='wlTanks']"), '池卡片已換成總覽表')
        self.assertEqual(len(doc.xpath(DETAIL)), 1, '#wlSplit 底下要恰好一個左欄 .wl-col-detail')
        self.assertEqual(len(doc.xpath(MAP)), 1, '#wlSplit 底下要恰好一個右欄 .wl-col-map')
        for node_id in ('wlDetailTitle', 'wlControl', 'wlThermal', 'wlRanges', 'wlChart'):
            self.assertEqual(len(doc.xpath("%s//*[@id='%s']" % (DETAIL, node_id))), 1, '#%s 要在左欄' % node_id)
        for node_id in ('wlMapCard', 'wlMapModes', 'wlMap', 'wlMapLegend', 'wlReplay'):
            self.assertEqual(len(doc.xpath("%s//*[@id='%s']" % (MAP, node_id))), 1, '#%s 要在右欄' % node_id)
        # DOM 順序：狀況列 → 總覽表 → 下半部（明細欄在地圖欄前面；手機上地圖靠 CSS order 排到明細上面）
        order = [el.get('id') for el in doc.xpath(
            "//*[@id='wlSummary' or @id='wlOverview' or @id='wlControl' or @id='wlThermal' or @id='wlRanges'"
            " or @id='wlChart' or @id='wlMapCard']")]
        self.assertEqual(order, ['wlSummary', 'wlOverview', 'wlControl', 'wlThermal', 'wlRanges', 'wlChart', 'wlMapCard'])
        # 沒裝表的池照樣列在總覽表裡
        self.assertEqual(len(doc.xpath("//*[@id='wlOverviewBody']/tr")), 1, '一個池一列')
        # 水位控制、設備溫度、回看橫幅預設收起來：沒資料時不露出空白卡片，由核心 JS 依資料決定要不要打開
        for node_id in ('wlControl', 'wlThermal', 'wlReplayBanner'):
            node = doc.xpath("//*[@id='%s']" % node_id)[0]
            self.assertIsNotNone(node.get('hidden'), '#%s 預設要收起來' % node_id)
        app = doc.xpath("//*[@id='wlApp']")[0]
        self.assertEqual(app.get('data-timeline-endpoint'), '/community/%s/water/timeline' % self.site.id)

    def test_site_list_page_does_not_widen(self):
        doc = self._page('/community')
        self.assertTrue(doc.xpath("//ul[contains(@class, 'cw-site-list')]"), '前提不成立：沒有看到社區清單')
        self.assertFalse(doc.xpath(WATER_APP), '社區清單頁不該帶 cw-water（大螢幕放寬只給水情頁）')
