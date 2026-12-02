# -*- coding: utf-8 -*-
"""進度表區間的橫條資料（甘特圖第二段，2026-12-01；models/supervision_project.py get_progress_bar_data）。

使用者：進度表以曲線為主、可以切換成橫條。橫條上的數字必須和曲線同一份：
* 每一段「期末累計預定」＝曲線在那一段結束日的預定；
* 已經開始的區間，累計實際與進度差算到「結束日與今天較早的那一天」，數字＝曲線那一天的點；
* 還沒開始的區間沒有實際（None），狀態是 future，不拿 0 冒充；
* 狀態門檻與單一工程頁的進度摘要同一把尺（差距超過 1 個百分點才算超前／落後）；
* 草稿的進度表不畫（和曲線同一個條件）。
期望值依夾具寫死，不是拿實作再算一次。
"""
from datetime import timedelta

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_supervision_base.utils.local_date import local_today


@tagged('post_install', '-at_install', 'construction_progress')
class TestProgressBarData(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.co = cls.env.company
        cls.employee = cls.env['hr.employee'].create({'name': '橫條資料測試員工', 'company_id': cls.co.id})

    def _project(self, code, d0, segments, end, activate=True):
        project = self.env['project.project'].create({
            'name': '橫條資料 ' + code, 'code': code, 'project_type': 'general', 'state': 'draft',
            'company_id': self.co.id, 'contract_start_date': d0, 'contract_end_date': d0 + timedelta(days=end)})
        sched = self.env['progress.schedule'].create({'project_id': project.id, 'change_date': d0})
        for seq, (start, stop, planned) in enumerate(segments, 1):
            self.env['progress.schedule.line'].create({
                'schedule_id': sched.id, 'sequence': seq * 10, 'planned_progress': planned,
                'date_start': d0 + timedelta(days=start), 'date_end': d0 + timedelta(days=stop)})
        if activate:
            sched._do_activate()
            project.write({'state': 'construction'})
        return project, sched

    def _log(self, project, day, pct):
        sheet = self.env['daily.log.sheet'].create({
            'supervision_project_id': project.id, 'company_id': self.co.id,
            'employee_id': self.employee.id, 'log_date': day, 'daily_actual_progress': pct})
        sheet.write({'state': 'filled'})
        return sheet

    def _fresh(self):
        self.env.flush_all()
        self.env.invalidate_all()

    def _chart_on(self, project, day):
        data = project.get_progress_chart_data()
        points = [(p, a) for d, p, a in zip(data['dates'], data['planned'], data['actual']) if d == day.isoformat()]
        return points[-1]

    def test_lines_match_curve_and_future_has_no_actual(self):
        """今天在第 2 段中間：三段各自的數字寫死核對，並且等於曲線同一天的點。"""
        today = local_today()
        d0 = today - timedelta(days=15)
        project, sched = self._project('BAR-MID', d0, [(0, 9, 10.0), (10, 19, 20.0), (20, 29, 30.0)], 29)
        for n, v in ((2, 1.0), (4, 2.0), (12, 3.0), (14, 5.0)):
            self._log(project, d0 + timedelta(days=n), v)
        self._fresh()
        data = project.get_progress_bar_data()
        self.assertEqual(data['today'], today.isoformat())
        self.assertEqual(data['schedule'], {'id': sched.id, 'version': sched.version})
        self.assertEqual(data['change_days'], [])
        first, second, third = data['lines']
        end1 = d0 + timedelta(days=9)
        # 第 1 段：已經過完。期末累計預定 10；實際 1+2 = 3；差 −7 → 落後
        self.assertEqual(
            (first['date_start'], first['date_end'], first['planned'], first['cum_planned'], first['as_of'],
             first['cum_planned_as_of'], first['cum_actual'], first['variance'], first['status'], first['status_label'],
             first['current']),
            (d0.isoformat(), end1.isoformat(), 10.0, 10.0, end1.isoformat(), 10.0, 3.0, -7.0, 'delayed', '落後', False))
        self.assertEqual(self._chart_on(project, end1), (10.0, 3.0))
        # 第 2 段：今天在裡面（第 16 天）。期末累計預定 30；到今天預定 10 + 20 × 6/10 = 22；實際 1+2+3+5 = 11；差 −11
        self.assertEqual(
            (second['planned'], second['cum_planned'], second['as_of'], second['cum_planned_as_of'],
             second['cum_actual'], second['variance'], second['status'], second['current']),
            (20.0, 30.0, today.isoformat(), 22.0, 11.0, -11.0, 'delayed', True))
        self.assertEqual(self._chart_on(project, today), (22.0, 11.0))
        # 第 3 段：還沒開始。期末累計預定 60；沒有實際，不是 0
        self.assertEqual(
            (third['planned'], third['cum_planned'], third['as_of'], third['cum_planned_as_of'], third['cum_actual'],
             third['variance'], third['status'], third['status_label'], third['current']),
            (30.0, 60.0, False, None, None, None, 'future', '還沒開始', False))

    def test_status_uses_same_tolerance_as_progress_summary(self):
        """差距在 1 個百分點以內算正常；超過才算超前／落後（門檻與單一工程頁的進度摘要相同）。"""
        today = local_today()
        d0 = today - timedelta(days=25)
        # 三段都過完了：各段結束日的累計預定 10／30／60
        project, _sched = self._project('BAR-TOL', d0, [(0, 4, 10.0), (5, 9, 20.0), (10, 14, 30.0)], 14)
        self._log(project, d0 + timedelta(days=1), 9.5)      # 第 1 段末實際 9.5：差 −0.5 → 正常
        self._log(project, d0 + timedelta(days=6), 22.0)     # 第 2 段末實際 31.5：差 +1.5 → 超前
        self._log(project, d0 + timedelta(days=11), 27.5)    # 第 3 段末實際 59：差 −1.0 → 正常（剛好等於門檻不算落後）
        self._fresh()
        lines = project.get_progress_bar_data()['lines']
        self.assertEqual([(line['cum_actual'], line['variance'], line['status'], line['status_label']) for line in lines],
                         [(9.5, -0.5, 'on_track', '正常'), (31.5, 1.5, 'ahead', '超前'), (59.0, -1.0, 'on_track', '正常')])
        self.assertEqual([line['current'] for line in lines], [False, False, False])

    def test_draft_schedule_is_not_drawn(self):
        """只有草稿進度表：不畫（空的），不報錯。"""
        d0 = local_today() - timedelta(days=5)
        project, _sched = self._project('BAR-DRAFT', d0, [(0, 9, 10.0)], 9, activate=False)
        self._fresh()
        data = project.get_progress_bar_data()
        self.assertEqual((data['schedule'], data['lines'], data['change_days']), (False, [], []))
        self.assertEqual(project.get_progress_chart_data()['dates'], [], '曲線也不畫草稿：兩邊同一個條件')
