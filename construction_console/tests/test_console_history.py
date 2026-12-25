# -*- coding: utf-8 -*-
"""站台健康的時間軸（第 C 段，2026-12-11）：每天一筆、新紅燈、連續第 N 天、庫長多快、換版紀錄。

每個案例都要「修前會失敗」：新紅燈（昨天黃今天紅算、昨天紅今天紅不算、第一天不算、同一天重跑不重複）、
第 N 天（中間斷一天從 1 重算）、換版推算（版號變了要記、沒變不記）。
斷言打在拉資料程式與畫面拿到的東西：replace_health 的 new_red、get_board 的格子與站、get_version_history。
"""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged
from odoo.tools import html2plaintext

from .test_console_health import PULLER, VIEWER, make_lights, make_module, make_payload, make_site

SOURCE_CODE = 'test_hist'
HOST = '主機'
NEW_RED_KEYS = {'site', 'category', 'label', 'value'}     # 與 tools/console_agent/pull_health.py 的 NEW_RED_KEYS 相同


def at(day, hour=10):
    """2026-11-<day> 的量測時間（UTC 10:30＝台灣 18:30，跟正式站排程一樣）。"""
    return f'2026-11-{day:02d} {hour:02d}:30:00'


@tagged('post_install', '-at_install', 'construction_console')
class TestConsoleHistory(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.puller = Users.create({'name': '拉資料', 'login': 'console_puller_hist',
                                   'groups_id': [(6, 0, [cls.env.ref(PULLER).id])]})
        cls.viewer = Users.create({'name': '控台檢視', 'login': 'console_viewer_hist', 'tz': 'Asia/Taipei',
                                   'groups_id': [(6, 0, [cls.env.ref(VIEWER).id])]})
        cls.outsider = Users.create({'name': '一般員工', 'login': 'console_outsider_hist',
                                     'groups_id': [(6, 0, [cls.env.ref('base.group_user').id])]})
        cls.source = cls.env['console.health.source'].create({'name': '測試來源', 'code': SOURCE_CODE})

    # ── 工具 ───────────────────────────────────────────────────────────
    def _run(self, day, lights=None, sizes=None, modules=(), sites=('jt', 'golden'), hour=10):
        """量一天：主機＋sites。lights＝{站名: {類別: (燈號, 字)}}；sizes＝{站名: MB}（主機＝各庫合計）。"""
        lights, sizes = lights or {}, sizes or {}
        rows = [make_site(HOST, kind='host', sequence=0, db_name='(host)', db_size_mb=sizes.get(HOST, False))]
        light_rows = make_lights(HOST, kind='host', **lights.get(HOST, {}))
        for index, name in enumerate(sites, start=1):
            kind = 'template' if name == 'golden' else 'site'
            rows.append(make_site(name, kind=kind, sequence=index, db_size_mb=sizes.get(name, False)))
            light_rows += make_lights(name, kind=kind, **lights.get(name, {}))
        result = self.source.with_user(self.puller).replace_health(
            make_payload(rows, light_rows, modules=list(modules), computed_at=at(day, hour)))
        self.assertTrue(result['ok'], result)
        self.env.invalidate_all()
        return result

    def _board(self):
        self.env.invalidate_all()
        return self.env['console.site'].with_user(self.viewer).get_board(SOURCE_CODE)

    def _cell(self, board, site, category):
        row = board['host'] if site == HOST else next(row for row in board['sites'] if row['name'] == site)
        return next(cell for cell in row['lights'] if cell['category'] == category)

    def _row(self, board, site):
        return board['host'] if site == HOST else next(row for row in board['sites'] if row['name'] == site)

    def _days(self):
        return self.env['console.site.day'].search([('source_id', '=', self.source.id)])

    def _history(self):
        self.env.invalidate_all()
        return self.env['console.site.day'].with_user(self.viewer).get_version_history(SOURCE_CODE)

    # ── 每天一筆 ─────────────────────────────────────────────────────────
    def test_one_row_per_site_per_day_rerun_overwrites(self):
        self._run(3, sizes={'jt': 500, HOST: 700})
        rows = self._days()
        self.assertEqual(sorted(rows.mapped('name')), sorted([HOST, 'jt', 'golden']))
        self.assertEqual(set(rows.mapped('day')), {rows[0].day})
        self.assertEqual(str(rows[0].day), '2026-11-03')
        jt = rows.filtered(lambda row: row.name == 'jt')
        self.assertEqual((jt.db_size_mb, jt.levels['web']), (500, 'ok'))
        # 同一天重跑：蓋掉，不會多一份
        self._run(3, lights={'jt': {'web': ('danger', '回 502')}}, sizes={'jt': 510, HOST: 710}, hour=11)
        rows = self._days()
        self.assertEqual(len(rows), 3, '同一天重跑要蓋掉')
        jt = rows.filtered(lambda row: row.name == 'jt')
        self.assertEqual((jt.db_size_mb, jt.levels['web']), (510, 'danger'))

    def test_day_is_taiwan_calendar_day(self):
        """UTC 17:30＝台灣隔天 01:30：算隔天。"""
        self._run(3, hour=17)
        self.assertEqual({str(day) for day in self._days().mapped('day')}, {'2026-11-04'})

    # ── 新紅燈 ───────────────────────────────────────────────────────────
    def test_first_day_reports_nothing(self):
        result = self._run(1, lights={'jt': {'web': ('danger', '回 502')}, HOST: {'disk': ('danger', '已用 95%')}})
        self.assertEqual(result['new_red'], [], '第一天沒有前一天可比，不發')

    def test_new_red_against_previous_day(self):
        self._run(1, lights={'jt': {'web': ('warning', '慢'), 'cron': ('danger', '卡住 2 天')}})
        result = self._run(2, lights={
            HOST: {'disk': ('danger', '已用 92%')},                        # 綠→紅：算
            'jt': {'web': ('danger', '回 502'),                             # 黃→紅：算
                   'cron': ('danger', '卡住 3 天'),                          # 紅→紅：不算
                   'key': ('warning', '還剩 20 天')},                        # 綠→黃：不算（只發紅）
            'golden': {'version': ('danger', '3 個沒升')},                   # 綠→紅：算
        })
        self.assertEqual(result['new_red'], [
            {'site': HOST, 'category': 'disk', 'label': '磁碟', 'value': '已用 92%'},
            {'site': 'jt', 'category': 'web', 'label': '網頁', 'value': '回 502'},
            {'site': 'golden', 'category': 'version', 'label': '版本', 'value': '3 個沒升'},
        ])
        self.assertTrue(all(set(row) == NEW_RED_KEYS for row in result['new_red']))

    def test_new_red_compares_latest_earlier_day_across_gap(self):
        """中間有一天沒量到：跟最近量到的那一天比。"""
        self._run(1, lights={'jt': {'cron': ('danger', '卡住')}})
        result = self._run(3, lights={'jt': {'web': ('danger', '回 502'), 'cron': ('danger', '卡住')}})
        self.assertEqual([(row['site'], row['category']) for row in result['new_red']], [('jt', 'web')])

    def test_same_day_rerun_does_not_repeat(self):
        self._run(1)
        first = self._run(2, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual([(row['site'], row['category']) for row in first['new_red']], [('jt', 'web')])
        again = self._run(2, lights={'jt': {'web': ('danger', '回 502'), 'error': ('danger', '120 筆')}}, hour=11)
        self.assertEqual([(row['site'], row['category']) for row in again['new_red']], [('jt', 'error')],
                         '同一天稍早已經算過的不再算；這次才變紅的照算')

    def test_older_day_reports_nothing(self):
        """補寫比最新一天還舊的資料：不通知過去的事。"""
        self._run(1)
        self._run(5)
        result = self._run(3, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(result['new_red'], [])

    def test_new_site_has_nothing_to_compare(self):
        self._run(1, sites=('jt',))
        result = self._run(2, lights={'th': {'web': ('danger', '回 502')}}, sites=('jt', 'th'))
        self.assertEqual(result['new_red'], [], 'th 昨天還沒有：沒有可比的')

    # ── 站內通知：「小控台」頻道（C2） ───────────────────────────────────
    def _channel_messages(self):
        channel = self.env.ref('construction_console.channel_console')
        return self.env['mail.message'].search([('model', '=', 'discuss.channel'), ('res_id', '=', channel.id),
                                                ('message_type', '=', 'comment')], order='id')

    def test_channel_only_for_console_viewers(self):
        channel = self.env.ref('construction_console.channel_console')
        viewers = self.env.ref(VIEWER)
        self.assertEqual((channel.name, channel.channel_type), ('小控台', 'channel'))
        self.assertEqual(channel.group_public_id, viewers, '只有控台檢視群組的人看得到')
        self.assertIn(viewers, channel.group_ids, '控台檢視群組的人自動加入')
        self.assertIn(self.viewer.partner_id, channel.channel_member_ids.partner_id)
        self.assertNotIn(self.outsider.partner_id, channel.channel_member_ids.partner_id)

    def test_new_red_posted_in_channel(self):
        before = self._channel_messages()
        self._run(1, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(self._channel_messages(), before, '第一天沒有新紅燈：不發')
        self._run(2, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(self._channel_messages(), before, '紅→紅：不發')
        self._run(3, lights={'jt': {'web': ('danger', '回 502'), 'cron': ('danger', '卡住 2 天')}})
        posted = self._channel_messages() - before
        self.assertEqual(len(posted), 1, '一次量測最多一則')
        self.assertEqual(posted.author_id, self.env.ref('base.partner_root'))
        text = html2plaintext(posted.body)
        self.assertIn('小控台新紅燈', text)
        self.assertIn('jt：排程 卡住 2 天', text)
        self.assertNotIn('網頁', text, '昨天就紅的不寫')

    # ── 連續第 N 天 ──────────────────────────────────────────────────────
    def test_streak_counts_consecutive_lit_days(self):
        for day in (1, 2, 3):
            self._run(day, lights={'jt': {'web': ('warning', '慢'),
                                          'cron': ('warning' if day == 1 else 'ok' if day == 2 else 'danger', 'x')}})
        board = self._board()
        self.assertEqual(self._cell(board, 'jt', 'web')['streak_days'], 3)
        self.assertEqual(self._cell(board, 'jt', 'cron')['streak_days'], 1, '中間綠了一天：從 1 重算')
        self.assertEqual(self._cell(board, 'jt', 'key')['streak_days'], 0, '綠的不算')

    def test_streak_resets_after_missing_day(self):
        for day in (1, 2, 3, 5):
            self._run(day, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(self._cell(self._board(), 'jt', 'web')['streak_days'], 1, '11-04 沒量到：從 1 重算')

    def test_streak_yellow_then_red_counts_whole_run(self):
        self._run(1, lights={'jt': {'web': ('warning', '慢')}})
        self._run(2, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(self._cell(self._board(), 'jt', 'web')['streak_days'], 2, '有狀況（黃或紅）連續幾天')

    # ── 觀察期 ───────────────────────────────────────────────────────────
    def _phase(self, site='jt'):
        return self._row(self._board(), site)['phase_text']

    def test_phase_needs_three_days_without_red(self):
        self._run(1, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(self._phase(), '待處理')
        self._run(2, lights={'jt': {'web': ('ok', '正常')}})
        self.assertEqual(self._phase(), '觀察 1／3 天')
        self._run(3, lights={'jt': {'web': ('ok', '正常'), 'cron': ('warning', '慢')}})
        self.assertEqual(self._phase(), '觀察 2／3 天', '黃燈不打斷觀察')
        self._run(4, lights={'jt': {'web': ('ok', '正常')}})
        self.assertEqual(self._phase(), '3 天沒紅燈')
        self._run(5, lights={'jt': {'web': ('danger', '回 502')}})
        self.assertEqual(self._phase(), '待處理', '又紅了：重算')

    def test_phase_restarts_after_missing_or_unmeasured_day(self):
        good = {'jt': {'web': ('ok', '正常')}}
        for day in (1, 2, 3, 5):
            self._run(day, lights=good)
        self.assertEqual(self._phase(), '觀察 1／3 天', '11-04 沒量到：從 1 重算')
        blind = {category: ('muted', '未量') for category in
                 ('web', 'version', 'data', 'key', 'project', 'backup', 'cert', 'cron', 'error')}
        self._run(6, lights={'jt': blind})
        self.assertEqual(self._phase(), '', '整天沒量到：不說好也不說壞')

    # ── 庫長多快 ─────────────────────────────────────────────────────────
    def test_growth_site_seven_days_host_thirty_days(self):
        self._run(1, sizes={'jt': 400, HOST: 1000})
        self._run(2, sizes={'jt': 100, HOST: 1100})
        self._run(9, sizes={'jt': 220, HOST: 1600, 'golden': 82})
        board = self._board()
        self.assertEqual(self._row(board, 'jt')['growth_text'], '近 7 天 +120 MB', '比 7 天內最早的那一天（11-02）')
        self.assertEqual(self._row(board, HOST)['growth_text'], '近 8 天 +600 MB', '主機看 30 天')
        self.assertEqual(self._row(board, 'golden')['growth_text'], '', '之前沒量到大小：不寫')

    def test_growth_shrink_gb_and_single_day(self):
        self._run(1, sizes={'jt': 3000})
        self.assertEqual(self._row(self._board(), 'jt')['growth_text'], '', '只有一天：不寫')
        self._run(2, sizes={'jt': 1900})
        self.assertEqual(self._row(self._board(), 'jt')['growth_text'], '近 1 天 −1.1 GB')
        self._run(3, sizes={'jt': 1900})
        self.assertEqual(self._row(self._board(), 'jt')['growth_text'], '近 2 天 −1.1 GB')

    # ── 換版紀錄 ─────────────────────────────────────────────────────────
    def test_version_history_events_and_behind(self):
        a, b = 'construction_a', 'construction_b'
        # 11-01：線上程式 a 1.0、b 2.0；jt 都一樣
        self._run(1, modules=[make_module(a, '18.0.1.0.0', (('jt', '18.0.1.0.0'), ('golden', '18.0.1.0.0'))),
                              make_module(b, '18.0.2.0.0', (('jt', '18.0.2.0.0'), ('golden', False)))])
        # 11-02：線上程式 a 換成 1.1（推上去了），jt、golden 還沒升 → 落後
        self._run(2, modules=[make_module(a, '18.0.1.1.0', (('jt', '18.0.1.0.0'), ('golden', '18.0.1.0.0'))),
                              make_module(b, '18.0.2.0.0', (('jt', '18.0.2.0.0'), ('golden', False)))])
        history = self._history()
        jt = next(row for row in history['sites'] if row['name'] == 'jt')
        self.assertEqual((jt['behind_count'], jt['behind_modules'], jt['since']), (1, [a], '2026-11-02'))
        self.assertEqual(jt['behind_days'], 1)
        # 11-03：jt 升了 a、拿掉 b、裝了 c；golden 還是舊的；什麼都沒變的 b 線上程式不記
        c = 'construction_c'
        self._run(3, modules=[make_module(a, '18.0.1.1.0', (('jt', '18.0.1.1.0'), ('golden', '18.0.1.0.0'))),
                              make_module(c, '18.0.1.0.0', (('jt', '18.0.1.0.0'), ('golden', False)))])
        history = self._history()
        self.assertEqual([event['day'] for event in history['events']], ['2026-11-03', '2026-11-02'],
                         '新的在前；11-01 是第一天（沒有前一天可比）不列')
        day3, day2 = history['events']
        self.assertEqual(day2['deploy'], [{'name': a, 'old': '1.0.0', 'new': '1.1.0', 'kind': 'up'}])
        self.assertEqual(day2['sites'], [], '11-02 沒有任何一站換版')
        self.assertEqual(day3['deploy'], [], '線上程式沒變')
        self.assertEqual(day3['sites'], [{'sites': ['jt'], 'same_as_deploy': False, 'changes': [
            {'name': a, 'old': '1.0.0', 'new': '1.1.0', 'kind': 'up'},
            {'name': b, 'old': '2.0.0', 'new': '', 'kind': 'remove'},
            {'name': c, 'old': '', 'new': '1.0.0', 'kind': 'install'},
        ]}])
        sites = {row['name']: row for row in history['sites']}
        self.assertEqual(set(sites), {'jt', 'golden'}, '主機不列')
        self.assertEqual((sites['jt']['behind_count'], sites['jt']['since']), (0, ''))
        self.assertEqual((sites['golden']['behind_count'], sites['golden']['since'], sites['golden']['behind_days']),
                         (1, '2026-11-02', 2))
        self.assertEqual(history['first_day'], '2026-11-01')

    def test_behind_since_before_records(self):
        a = 'construction_a'
        self._run(1, modules=[make_module(a, '18.0.1.1.0', (('jt', '18.0.1.0.0'), ('golden', False)))])
        jt = next(row for row in self._history()['sites'] if row['name'] == 'jt')
        self.assertEqual((jt['behind_count'], jt['since'], jt['since_before_records']), (1, '2026-11-01', True))

    def test_downgrade_is_marked(self):
        a = 'construction_a'
        self._run(1, modules=[make_module(a, '18.0.1.10.0', (('jt', '18.0.1.10.0'), ('golden', False)))])
        self._run(2, modules=[make_module(a, '18.0.1.9.0', (('jt', '18.0.1.9.0'), ('golden', False)))])
        event = self._history()['events'][0]
        self.assertEqual(event['deploy'], [{'name': a, 'old': '1.10.0', 'new': '1.9.0', 'kind': 'down'}],
                         '版號照數字比（1.10 比 1.9 新）')
        self.assertEqual(event['sites'][0]['changes'][0]['kind'], 'down')

    def test_same_changes_grouped(self):
        """同一天換的東西一模一樣的站併成一塊；跟線上程式換的完全一樣的標出來（畫面上不再重列模組）。"""
        a, c = 'construction_a', 'construction_c'
        sites = ('jt', 'th', 'golden')
        self._run(1, sites=sites, modules=[
            make_module(a, '18.0.1.0.0', (('jt', '18.0.1.0.0'), ('th', '18.0.1.0.0'), ('golden', '18.0.1.0.0')))])
        self._run(2, sites=sites, modules=[
            make_module(a, '18.0.1.1.0', (('jt', '18.0.1.1.0'), ('th', '18.0.1.1.0'), ('golden', '18.0.1.1.0'))),
            make_module(c, '18.0.1.0.0', (('jt', False), ('th', False), ('golden', '18.0.1.0.0')))])
        event = self._history()['events'][0]
        up_a = {'name': a, 'old': '1.0.0', 'new': '1.1.0', 'kind': 'up'}
        self.assertEqual(event['deploy'], [up_a])
        self.assertEqual(event['sites'], [
            {'sites': ['jt', 'th'], 'same_as_deploy': True, 'changes': [up_a]},
            {'sites': ['golden'], 'same_as_deploy': False,
             'changes': [up_a, {'name': c, 'old': '', 'new': '1.0.0', 'kind': 'install'}]},
        ])

    def test_empty_history(self):
        history = self._history()
        self.assertEqual((history['sites'], history['events'], history['first_day']), ([], [], False))

    # ── 誰讀得到 ─────────────────────────────────────────────────────────
    def test_viewer_reads_only_and_outsider_blocked(self):
        self._run(1)
        Day = self.env['console.site.day']
        rows = Day.with_user(self.viewer).search([('source_id', '=', self.source.id)])
        self.assertEqual(len(rows), 3)
        with self.assertRaises(AccessError):
            rows[0].with_user(self.viewer).write({'db_size_mb': 1})
        with self.assertRaises(AccessError):
            Day.with_user(self.viewer).create({'source_id': self.source.id, 'day': '2026-11-09', 'name': 'x',
                                               'db_name': 'x', 'kind': 'site'})
        with self.assertRaises(AccessError):
            Day.with_user(self.outsider).search([])
        with self.assertRaises(AccessError):
            Day.with_user(self.outsider).get_version_history(SOURCE_CODE)
