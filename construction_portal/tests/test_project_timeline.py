# -*- coding: utf-8 -*-
"""單一工程的時程彙整（models/project_timeline.py；甘特圖第二段，使用者 2026-12-01）。

公司儀表板的單一工程頁與手機前台的工程時程頁都讀這一份。這裡鎖住：
* 「某一天以前要辦完」那種列的四種情況：準時完成、逾期完成、逾期未完成、還沒到期；
* 工期泳道：契約工期、展延的那一段、實際開工～完工（未完工畫到今天）；
* 缺失泳道：還沒改善的排前面、逾期現算（不讀儲存的逾期旗標）、超過上限時 more 報沒列出來的筆數；
* 選裝模組沒裝的泳道不出現；整個模型讀不到的標 no_access；一條泳道出錯標 error，其他泳道照常；
* 通報單泳道只有預約式工程有，退單不列，還沒復工的停工畫到今天；
* 驗收與保固泳道受限帳號不出現；
* 行事曆的時間以台灣日期畫（資料庫存的是 UTC）。
期望值依夾具寫死，不是拿實作再算一次。
"""
from datetime import date, datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from ..models import project_timeline as tl

FROZEN_NOW = '2026-11-05 04:00:00'       # UTC；台灣 2026-11-05 12:00
TODAY = date(2026, 11, 5)
DEFECT_MODEL = 'general.defect.improvement'
SLIP_MODEL = 'reservation.notification.slip'
SUSPENSION_MODEL = 'reservation.notification.slip.suspension'
EVENT_MODEL = 'construction.calendar.event'      # construction_office（選裝）
PROGRESS_MODEL = 'progress.schedule.line'        # construction_progress（選裝）
ACCEPTANCE_MODEL = 'acceptance.final'            # construction_acceptance（選裝）
MISSING_MODEL = 'cy.timeline.not.installed'
TIMELINE_LOGGER = 'odoo.addons.construction_portal.models.project_timeline'
EXTRA_OVER_LIMIT = 3


def _spans(item):
    """一列的橫條與標記，寫成好核對的樣子。"""
    return ([(b['key'], b['start'], b['end'], b['kind']) for b in item['bars']],
            [(m['key'], m['date'], m['kind']) for m in item['markers']])


@tagged('post_install', '-at_install', 'construction_portal')
class TestProjectTimeline(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.general = cls._project('TL 一般式', 'TL-G', 'general', {
            'contract_start_date': date(2026, 9, 1), 'contract_end_date': date(2026, 12, 31),
            'original_contract_end_date': date(2026, 11, 30), 'actual_start_date': date(2026, 9, 3)})
        cls.reservation = cls._project('TL 預約式', 'TL-R', 'reservation', {
            'contract_start_date': date(2026, 9, 1), 'contract_end_date': date(2026, 12, 31)})
        cls.bare = cls._project('TL 沒填工期', 'TL-B', 'general', {})

    @classmethod
    def _project(cls, name, code, project_type, vals):
        project = cls.env['project.project'].create(dict(
            vals, name=name, code=code, project_type=project_type, state='construction'))
        cls.env['defect.improvement.prefix.config'].create({
            'project_id': project.id, 'supervision_prefix': code.replace('-', '') + 'S',
            'contractor_prefix': code.replace('-', '') + 'C'})
        return project

    def _defect(self, project, deadline, state='notified', improved=None, notified=date(2026, 10, 1), text='TL 缺失'):
        return self.env[DEFECT_MODEL].create({
            'project_id': project.id, 'record_type': 'supervision', 'check_type': 'construction',
            'defect_category': 'workmanship', 'defect_description': text, 'defect_location': 'B1',
            'source_type': 'daily_check', 'state': state, 'deadline': deadline, 'improvement_date': improved,
            'found_date': date(2026, 10, 1), 'notification_date': notified})

    def _lanes(self, project):
        data = project._cy_timeline_data()
        return {lane['key']: lane for lane in data['lanes']}, data

    # ── 「某一天以前要辦完」的四種情況 ─────────────────────────────────────
    def test_due_row_four_cases(self):
        args = ('改善期限', '改善完成', date(2026, 10, 1), '通知改善')
        on_time = tl.due_row('r1', '準時', date(2026, 10, 20), date(2026, 10, 18), TODAY, *args)
        self.assertEqual(_spans(on_time), ([('window', '2026-10-01', '2026-10-20', 'planned')],
                                           [('done', '2026-10-18', 'good')]))
        self.assertEqual(on_time['badge'], {'text': '已完成', 'tone': 'good'})
        self.assertEqual(on_time['sublabel'], '改善期限 2026/10/20｜改善完成 2026/10/18')

        late_done = tl.due_row('r2', '逾期完成', date(2026, 10, 20), date(2026, 10, 25), TODAY, *args)
        self.assertEqual(_spans(late_done), ([('window', '2026-10-01', '2026-10-20', 'planned'),
                                              ('late', '2026-10-21', '2026-10-25', 'critical')],
                                             [('done', '2026-10-25', 'good')]))
        self.assertEqual(late_done['badge'], {'text': '逾期 5 天完成', 'tone': 'warning'})

        overdue = tl.due_row('r3', '逾期未完成', date(2026, 11, 1), False, TODAY, *args)
        self.assertEqual(_spans(overdue), ([('window', '2026-10-01', '2026-11-01', 'planned'),
                                            ('late', '2026-11-02', '2026-11-05', 'critical')], []))
        self.assertEqual(overdue['badge'], {'text': '逾期 4 天', 'tone': 'critical'})

        upcoming = tl.due_row('r4', '還沒到期', date(2026, 11, 12), False, TODAY, *args)
        self.assertEqual(_spans(upcoming), ([('window', '2026-10-01', '2026-11-12', 'planned')], []))
        self.assertEqual(upcoming['badge'], {'text': '還有 7 天', 'tone': 'neutral'})
        self.assertEqual(tl.due_row('r5', '今天', TODAY, False, TODAY, *args)['badge'],
                         {'text': '今天到期', 'tone': 'neutral'})
        # 狀態已經是辦完了但沒填辦完的日期：算已完成，不可以畫成逾期
        closed = tl.due_row('r7', '沒填完成日', date(2026, 11, 1), False, TODAY, *args, closed=True)
        self.assertEqual(_spans(closed), ([('window', '2026-10-01', '2026-11-01', 'planned')], []))
        self.assertEqual(closed['badge'], {'text': '已完成', 'tone': 'good'})
        # 沒有起日（送審、材料進場）：期限那天是一個標記，不是橫條
        no_start = tl.due_row('r6', '沒有起日', date(2026, 11, 12), False, TODAY, '送審預定', '送審實際')
        self.assertEqual(_spans(no_start), ([], [('due', '2026-11-12', 'planned')]))

    # ── 工期 ────────────────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_duration_lane(self):
        lanes, data = self._lanes(self.general)
        self.assertEqual(data['today'], '2026-11-05')
        self.assertEqual(data['project'], {'id': self.general.id, 'name': 'TL 一般式'})
        duration = lanes['duration']
        self.assertEqual((duration['status'], duration['total'], duration['more']), ('ok', 2, 0))
        contract, actual = duration['rows']
        # 契約 09-01～12-31、原完工 11-30：契約橫條到 11-30，展延 12-01～12-31（31 天）
        self.assertEqual(_spans(contract), ([('contract', '2026-09-01', '2026-11-30', 'planned'),
                                             ('extension', '2026-12-01', '2026-12-31', 'extension')], []))
        self.assertEqual(contract['sublabel'], '2026/09/01～2026/12/31（122 天）｜展延 31 天')
        # 實際 09-03 開工、還沒完工、施工中：畫到今天
        self.assertEqual(_spans(actual), ([('actual', '2026-09-03', '2026-11-05', 'actual')], []))
        self.assertIn(['實際完工', '施工中（畫到今天）'], actual['bars'][0]['tip']['lines'])
        # 沒填契約工期：這條泳道沒有列，畫面寫 empty 那句話
        bare = self._lanes(self.bare)[0]['duration']
        self.assertEqual((bare['status'], bare['rows'], bare['empty']), ('ok', [], '未設定契約工期'))

    # ── 缺失改善 ────────────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_defect_lane_open_first_and_overdue_computed_now(self):
        overdue = self._defect(self.general, date(2026, 11, 1), text='逾期的')
        upcoming = self._defect(self.general, date(2026, 11, 12), text='還沒到的')
        done = self._defect(self.general, date(2026, 10, 20), state='improved', improved=date(2026, 10, 18), text='改好的')
        undated = self._defect(self.general, date(2026, 10, 15), state='closed', text='結案但沒填改善日的')
        self._defect(self.general, None, text='沒有期限的')     # 沒有期限：畫不出來，不列也不算
        # 儲存的逾期旗標是舊的也不影響（逾期每次現算）
        if 'is_overdue' in overdue._fields and overdue._fields['is_overdue'].store:
            self.env.cr.execute('UPDATE general_defect_improvement SET is_overdue = FALSE WHERE id = %s', [overdue.id])
            overdue.invalidate_recordset(['is_overdue'])
        lane = self._lanes(self.general)[0]['defects']
        self.assertEqual((lane['status'], lane['total'], lane['more']), ('ok', 4, 0))
        ids = [item['id'] for item in lane['rows']]
        self.assertEqual(ids[:2], ['defect-%s-%d' % (DEFECT_MODEL, record.id) for record in (overdue, upcoming)],
                         '逾期的最前面、再來是還沒到期的')
        self.assertEqual(set(ids[2:]), {'defect-%s-%d' % (DEFECT_MODEL, record.id) for record in (done, undated)},
                         '已經辦完的排最後')
        by_id = {item['id']: item for item in lane['rows']}
        closed_row = by_id['defect-%s-%d' % (DEFECT_MODEL, undated.id)]
        self.assertEqual(closed_row['badge'], {'text': '已完成', 'tone': 'good'}, '已結案但沒填改善日：不可以算逾期')
        self.assertEqual([b['key'] for b in closed_row['bars']], ['window'])
        first = lane['rows'][0]
        self.assertEqual(first['badge'], {'text': '逾期 4 天', 'tone': 'critical'})
        self.assertEqual(_spans(first)[0], [('window', '2026-10-01', '2026-11-01', 'planned'),
                                            ('late', '2026-11-02', '2026-11-05', 'critical')])
        self.assertIn('逾期的', first['label'])
        self.assertEqual(by_id['defect-%s-%d' % (DEFECT_MODEL, done.id)]['badge'], {'text': '已完成', 'tone': 'good'})

    @freeze_time(FROZEN_NOW)
    def test_defect_lane_limit_reports_how_many_are_hidden(self):
        for index in range(tl.LANE_ROW_LIMIT + EXTRA_OVER_LIMIT):
            self._defect(self.general, date(2026, 11, 10), text='第 %d 筆' % index)
        lane = self._lanes(self.general)[0]['defects']
        self.assertEqual((len(lane['rows']), lane['total'], lane['more']),
                         (tl.LANE_ROW_LIMIT, tl.LANE_ROW_LIMIT + EXTRA_OVER_LIMIT, EXTRA_OVER_LIMIT))

    # ── 沒安裝、讀不到、出錯 ─────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_lane_of_missing_module_is_skipped(self):
        extra = {'key': 'ghost', 'label': '沒安裝的', 'models': (MISSING_MODEL,), 'builder': '_cy_tl_duration',
                 'empty': ''}
        with patch.object(tl, 'TIMELINE_LANES', tl.TIMELINE_LANES + (extra,)):
            lanes = self._lanes(self.general)[0]
        self.assertNotIn('ghost', lanes)
        self.assertEqual(lanes['duration']['status'], 'ok')
        self.assertEqual(lanes['defects']['status'], 'ok')

    @freeze_time(FROZEN_NOW)
    def test_unreadable_model_marks_lane_no_access(self):
        self._defect(self.general, date(2026, 11, 1))
        Defect = type(self.env[DEFECT_MODEL])
        Reservation = type(self.env['reservation.defect.improvement'])
        with patch.object(Defect, 'has_access', return_value=False), \
                patch.object(Reservation, 'has_access', return_value=False):
            lanes = self._lanes(self.general)[0]
        self.assertEqual((lanes['defects']['status'], lanes['defects']['message'], lanes['defects']['rows']),
                         ('no_access', '無權限查看', []))
        self.assertEqual(lanes['duration']['status'], 'ok', '別的泳道照常')

    @freeze_time(FROZEN_NOW)
    def test_failing_lane_is_isolated(self):
        Project = type(self.env['project.project'])
        with patch.object(Project, '_cy_tl_defects', side_effect=ValueError('boom')), mute_logger(TIMELINE_LOGGER):
            lanes = self._lanes(self.general)[0]
        self.assertEqual((lanes['defects']['status'], lanes['defects']['message']), ('error', '讀取失敗'))
        self.assertEqual(len(lanes['duration']['rows']), 2, '別的泳道照常')

    # ── 通報單：只有預約式工程 ───────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_slip_lane_only_for_reservation_projects(self):
        Slip = self.env[SLIP_MODEL]
        running = Slip.create({'project_id': self.reservation.id, 'location': 'TL 地點一', 'slip_no': 9001})
        running.sudo().write({'state': 'in_progress', 'planned_start_date': date(2026, 10, 1),
                              'planned_end_date': date(2026, 10, 31), 'actual_start_date': date(2026, 10, 3)})
        cancelled = Slip.create({'project_id': self.reservation.id, 'location': 'TL 地點二', 'slip_no': 9002})
        # 退單一定要有原因（notification_slip._check_cancel_fields）：選「其他」並填說明
        cancelled.sudo().write({'state': 'cancelled', 'cancel_reason': 'other', 'cancel_note': 'TL 測試退單'})
        if SUSPENSION_MODEL in self.env:
            # 走系統自己的停工動作：通報單變停工狀態、同時多一筆還沒復工的停工紀錄（兩件事要一起寫才過得了一致性檢查）
            running.sudo().action_suspend(suspend_date=date(2026, 10, 20), reason='TL 停工')
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertNotIn('slips', self._lanes(self.general)[0], '一般式工程沒有通報單泳道')
        lane = self._lanes(self.reservation)[0]['slips']
        self.assertEqual((lane['status'], lane['total']), ('ok', 1), '退單不列也不算')
        item = lane['rows'][0]
        self.assertEqual(item['id'], 'slip-%d' % running.id)
        self.assertEqual(item['tracks'], 2)
        bars = {b['key']: (b['start'], b['end'], b['kind'], b['track']) for b in item['bars']}
        self.assertEqual(bars['actual'], ('2026-10-03', '2026-11-05', 'actual', 1), '施工中、沒填實際完工：畫到今天')
        self.assertEqual(bars['planned'][0], '2026-10-01')
        self.assertEqual(bars['planned'][2:], ('planned', 0))
        if SUSPENSION_MODEL in self.env:
            pause = [value for key, value in bars.items() if key.startswith('pause-')]
            self.assertEqual(pause, [('2026-10-20', '2026-11-05', 'neutral', 1)], '還沒復工的停工畫到今天')

    # ── 驗收與保固：受限帳號不出現 ─────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_staff_only_lane_hidden_for_restricted_accounts(self):
        staff_only = [spec['key'] for spec in tl.TIMELINE_LANES if spec.get('staff_only')]
        self.assertEqual(staff_only, ['acceptance'])
        Users = type(self.env['res.users'])
        with patch.object(Users, '_dash_is_restricted', return_value=True):
            self.assertNotIn('acceptance', self._lanes(self.general)[0])
        if ACCEPTANCE_MODEL in self.env:
            with patch.object(Users, '_dash_is_restricted', return_value=False):
                self.assertIn('acceptance', self._lanes(self.general)[0])

    # ── 行事曆：台灣日期 ─────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_calendar_lane_uses_taiwan_dates(self):
        if EVENT_MODEL not in self.env:
            self.skipTest('construction_office 沒安裝：沒有行事曆泳道')
        # UTC 11-05 17:00 ＝ 台灣 11-06 01:00：要畫在 11-06
        event = self.env[EVENT_MODEL].create({
            'name': 'TL 會勘', 'event_type': 'site_visit', 'project_id': self.general.id,
            'start': datetime(2026, 11, 5, 17, 0), 'stop': datetime(2026, 11, 5, 19, 0)})
        lane = self._lanes(self.general)[0]['calendar']
        item = next(entry for entry in lane['rows'] if entry['id'] == 'event-%d' % event.id)
        self.assertEqual(_spans(item)[0], [('event', '2026-11-06', '2026-11-06', 'planned')])
        self.assertEqual(item['sublabel'], '2026/11/06')

    # ── 進度表：有裝進度模組才有 ─────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_progress_lane_one_row_with_a_bar_per_interval(self):
        if PROGRESS_MODEL not in self.env:
            self.skipTest('construction_progress 沒安裝：沒有進度表泳道')
        lane = self._lanes(self.general)[0]['progress']
        self.assertEqual((lane['status'], lane['rows'], lane['empty']), ('ok', [], '未建進度表'))
        schedule = self.env['progress.schedule'].create({'project_id': self.general.id, 'change_date': date(2026, 9, 1)})
        for sequence, (start, stop, planned) in enumerate((
                (date(2026, 9, 1), date(2026, 9, 30), 30.0), (date(2026, 10, 1), date(2026, 11, 30), 50.0),
                (date(2026, 12, 1), date(2026, 12, 31), 20.0)), 1):
            self.env['progress.schedule.line'].create({
                'schedule_id': schedule.id, 'sequence': sequence * 10, 'planned_progress': planned,
                'date_start': start, 'date_end': stop})
        schedule._do_activate()
        self.env.flush_all()
        self.env.invalidate_all()
        lane = self._lanes(self.general)[0]['progress']
        self.assertEqual((lane['status'], lane['total'], len(lane['rows'])), ('ok', 1, 1))
        item = lane['rows'][0]
        # 三個區間三條橫條：過完的與進行中的沒有任何實際進度 → 落後（紅）；還沒開始的 → 灰
        self.assertEqual([(b['start'], b['end'], b['kind']) for b in item['bars']], [
            ('2026-09-01', '2026-09-30', 'critical'), ('2026-10-01', '2026-11-30', 'critical'),
            ('2026-12-01', '2026-12-31', 'neutral')])
        self.assertEqual(item['badge'], {'text': '落後', 'tone': 'critical'})
        # 今天 11-05 在第 2 段：預定 30 + 50 × 36/61 = 59.51
        self.assertEqual(item['sublabel'], '累計預定 59.51%｜累計實際 0.00%｜進度差 -59.51%')
