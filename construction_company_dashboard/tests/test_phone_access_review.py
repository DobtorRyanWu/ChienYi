# -*- coding: utf-8 -*-
"""權限開關表段 2（手機）審查（2026-12-10，第 5 個子代理寫的重現測試，修完後留作回歸）。每支寫成「程式正確時會通過」。

修前失敗、修後通過的三支：
* test_import_replace_needs_write_cell——日誌匯入選「取代」會改掉既有日誌，路由只登記「增」→ 取代另外要「改」（portal_daily_log.py）。
* test_create_entries_hidden_when_cell_off——「增」關掉後列表頁的新增／匯入／上傳入口還在、按了被拒 → 入口加條件。
* test_release_popup_vs_read_cell——「更新公告」的「查」關掉後彈窗每頁都跳、按「知道了」被拒 → 彈窗跟著「查」。
"""
import inspect
import re
from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.website.tools import MockRequest

from odoo.addons.construction_portal.controllers import access_map
from odoo.addons.construction_supervision_base.models import access_features as af

from .test_phone_access import TICKET, TestPhoneAccess

SUP, CON = af.SIDE_SUPERVISION, af.SIDE_CONTRACTOR
STAFF = af.TIER_STAFF


@tagged('post_install', '-at_install', 'phone_review', 'access_switch')
class TestPhoneAccessReview(TestPhoneAccess):
    maxDiff = None

    # ── A：匯入「取代」＝改既有日誌，卻只登記成「增」 ────────────────────────
    def _parsed(self, day, note=''):
        return {
            'log_date': day, 'weather_am': False, 'weather_pm': False,
            'actual_progress': 0.0, 'has_technician_requirement': False,
            'safety_pre_work_education': False, 'safety_labor_insurance_check': False,
            'safety_ppe_check': False, 'safety_other_matters': '',
            'sampling_test_record': '', 'subcontractor_notification': '',
            'important_matters': note,
            'line_rows': [], 'material_rows': [],
        }

    def _import(self, user, parsed, same_day=None):
        self.env.flush_all()
        self.env.invalidate_all()
        upload = MagicMock(filename='pr.xlsm')
        upload.read.return_value = b'xlsm'
        post = {'same_day': same_day} if same_day else {}
        env = self.env(user=user)
        with MockRequest(env) as req, patch(
                'odoo.addons.construction_portal.utils.daily_log_xlsm_parser.parse_daily_log_xlsm',
                return_value=parsed):
            req.httprequest.files.getlist.return_value = [upload]
            env['ir.http']._phone_access_gate('/construction/<int:project_id>/daily-logs/import')
            res = self.ctrl.portal_construction_daily_logs_import_submit(self.p.id, **post)
            details = req.session.get('daily_log_import_failed_details', [])
        return res.headers.get('Location', ''), details

    def test_import_replace_needs_write_cell(self):
        staff = self.accounts['staff/supervision']
        day = fields.Date.today() - timedelta(days=2)
        log = self._log(days_ago=2)
        log.sudo().write({'important_matters': 'ORIGINAL'})
        # 對照：「改」開著時取代成功（證明夾具走得到取代那條）
        sp = self.env.cr.savepoint()
        loc, details = self._import(staff, self._parsed(day, note='REPLACED'), same_day='replace')
        self.assertIn('replaced=1', loc, f'前提：改開著時取代應成功 {details}')
        sp.close(rollback=True)
        self.env.invalidate_all()
        # 把「改」關掉、「增」留著
        self._switch(SUP, STAFF, 'p.daily_log', write=False)
        self.assertTrue(staff._phone_can('p.daily_log', af.OP_CREATE))
        self.assertFalse(staff._phone_can('p.daily_log', af.OP_WRITE))
        loc, details = self._import(staff, self._parsed(day, note='REPLACED2'), same_day='replace')
        self.env.invalidate_all()
        self.assertEqual(log.important_matters, 'ORIGINAL',
                         f'「施工日誌」的「改」關著，匯入取代卻改掉了既有日誌：{loc} {details}')
        # 被擋的樣子：導回匯入頁、說明原因（照這條路由既有的擋法），不是錯誤頁
        self.assertIn('daily-logs/import?failed=1', loc)
        self.assertTrue(any('「改」' in d.get('error', '') for d in details), details)

    # ── G：格子關掉後，列表頁上的新增／匯入入口還在 ──────────────────────────
    def test_create_entries_hidden_when_cell_off(self):
        staff = self.accounts['staff/supervision']
        cases = [
            ('p.defect', self.ctrl.portal_construction_defects, '/defect/new'),
            ('p.defect', self.ctrl.portal_construction_defects, '/defects/import'),
            ('p.inspection', self.ctrl.portal_construction_inspections, '/inspection/new'),
            ('p.inspection', self.ctrl.portal_construction_inspections, '/inspections/import'),
            ('p.daily_log', self.ctrl.portal_construction_daily_logs, '/daily-logs/import'),
            ('p.photo', self.ctrl.portal_construction_photos, '/photo/upload'),
        ]
        failures = []
        for feature, method, needle in cases:
            self._switch(SUP, STAFF, feature, create=False)
            html = self._html(staff, method, self.p.id)
            self.assertTrue(html, f'前提：頁面要渲染得出來 {needle}')
            if needle + '"' in html or needle + '?' in html:
                failures.append(f'{feature} 增＝關，頁面仍有入口 {needle}')
            self._switch(SUP, STAFF, feature, create=True)
        self.assertEqual(failures, [], '按鈕看得到、按了被拒')

    # ── G：更新公告彈窗關不掉 ───────────────────────────────────────────────
    def test_release_popup_vs_read_cell(self):
        if 'construction.release' not in self.env.registry:
            self.skipTest('沒裝 construction_release')
        staff = self.accounts['staff/supervision']
        Release = self.env['construction.release'].sudo()
        release = Release.create({'name': 'v9.9.9', 'announce_title': 'PR 公告', 'announce_body': 'x'})
        release.write({'state': 'published', 'publish_datetime': fields.Datetime.now() + timedelta(minutes=5)})
        # 斷言打在頁面上：彈窗掛在 web.frontend_layout，任何一頁都看得到（這裡用照片列表）
        modal = 'id="cyReleaseAnnouncement"'
        self.assertIn(modal, self._html(staff, self.ctrl.portal_construction_photos, self.p.id),
                      '前提：「查」開著時頁面上有公告彈窗')
        self._switch(SUP, STAFF, 'p.release_note', read=False)
        blocked = False
        try:
            with MockRequest(self.env(user=staff)):
                self.env['ir.http']._phone_access_gate('/construction/announcements/read')
        except AccessError:
            blocked = True
        self.assertTrue(blocked, '前提：「知道了」的路由登記在「更新公告」的「查」')
        self.assertNotIn(modal, self._html(staff, self.ctrl.portal_construction_photos, self.p.id),
                         '「更新公告」的「查」關掉：每頁還是跳公告彈窗，按「知道了」的路由卻被拒，永遠關不掉')

    # ── A/B/C：路由裡的守衛種類與路由登記的那一格要同義（起始值下逐帳號比） ──────────
    def _route_sources(self):
        out = {}
        for rule in self.env['ir.http'].routing_map().iter_rules():
            if rule.rule not in access_map.ROUTES or rule.rule in out:
                continue
            ep = rule.endpoint
            func = getattr(ep, 'original', None) or getattr(ep, 'method', None) or ep
            try:
                out[rule.rule] = inspect.getsource(inspect.unwrap(func))
            except (TypeError, OSError):
                continue
        return out

    # 已知、接受的限制（不算差異）：日誌解鎖照舊規則（鎖 2026-11-25 已拿掉，路由留著；路由裡直接看 _portal_review_visible）
    ACCEPTED_GUARD_DIFFERENCES = frozenset({'/construction/<int:project_id>/daily-log/<int:log_id>/unlock'})

    def test_guard_kind_matches_cell(self):
        sources = self._route_sources()
        self.assertTrue(self.ACCEPTED_GUARD_DIFFERENCES <= set(sources), '接受的例外要真的存在（過時就拿掉）')
        self.assertGreater(len(sources), 80, '抓得到的路由原始碼太少')
        review = re.compile(r'_require_review\(|supervision_only\s*=\s*True|_require_edit_project_info\(|_portal_review_visible\(\)')
        manage = re.compile(r'_run_review_action\(|_require_manage\(')
        write = re.compile(r'_require_write\(')
        diffs = []
        for rule_path, src in sorted(sources.items()):
            feature_key, op = access_map.ROUTES[rule_path]
            ops = op if isinstance(op, tuple) else (op,)
            if ops == (af.OP_READ,) or rule_path in self.ACCEPTED_GUARD_DIFFERENCES:
                continue
            if review.search(src):
                legacy = '_portal_review_visible'
            elif manage.search(src):
                legacy = '_portal_can_manage'
            elif write.search(src):
                legacy = '_portal_can_write'
            else:
                continue
            for key, user in sorted(self.accounts.items()):
                table = any(self.Switch._phone_allowed(user, feature_key, one) for one in ops)
                if table != bool(getattr(user, legacy)()):
                    diffs.append(f'{rule_path} [{feature_key}/{ops}] {key}: 表={table} 路由守衛({legacy})={not table}')
        self.assertEqual(diffs, [], '路由守衛的語意與登記的格子起始值不同')

    # ── 通過的對照：樣板庫「增」與「改」共用 save 路由，各自被分開 ─────────────────
    def _save_type(self, user, **post):
        env = self.env(user=user)
        with MockRequest(env) as req:
            req.httprequest.files.get.return_value = None
            try:
                env['ir.http']._phone_access_gate('/construction/inspection-types/save')
                self.ctrl.portal_inspection_type_save(**post)
            except AccessError:
                return 'denied'
        return 'ok'

    def test_inspection_type_save_split(self):
        staff = self.accounts['staff/supervision']
        Type = self.env['self.inspection.type'].sudo()
        self._switch(SUP, STAFF, 'p.inspection_type', create=False)
        before = Type.search_count([])
        self.assertEqual(self._save_type(staff, name='PR-NEW'), 'denied')
        self.assertEqual(Type.search_count([]), before)
        status = self._save_type(staff, name='PR-EDIT', type_id=str(self.itype.id))
        self.assertNotEqual(status, 'denied')
        self._switch(SUP, STAFF, 'p.inspection_type', create=True, write=False)
        self.assertEqual(self._save_type(staff, name='PR-EDIT2', type_id=str(self.itype.id)), 'denied')
        status = self._save_type(staff, name='PR-NEW2')
        self.assertNotEqual(status, 'denied')
        self.assertEqual(Type.search_count([]), before + 1)

    # ── B：意見回饋——營造方（受限帳號）建單後能看、能驗證 ──────────────────────
    def test_feedback_verify_flow_for_everyone(self):
        if TICKET not in self.env.registry:
            self.skipTest('沒裝 construction_helpdesk')
        from odoo.addons.construction_helpdesk.controllers.portal_feedback import HelpdeskPortal
        ctrl = HelpdeskPortal()
        category = self.env['construction.service.category'].search([], limit=1)
        bad = []
        for key in ('boss/contractor/phone', 'boss/contractor/role', 'field/contractor', 'observer/contractor',
                    'observer/supervision', 'manager/supervision/role', 'staff/contractor', 'operator'):
            user = self.accounts[key]
            subject = f'PR 意見 {key}'
            self._call(user, ctrl.portal_feedback_create, category_id=str(category.id), subject=subject,
                       description='審查')
            ticket = self.env[TICKET].sudo().search([('subject', '=', subject)])
            if len(ticket) != 1:
                bad.append(f'{key}: 建不了單')
                continue
            ticket.write({'state': 'waiting_verify'})
            status, _v = self._call(user, ctrl.portal_feedback_detail, ticket.id, render=False)
            if status != 'render':
                bad.append(f'{key}: 詳情頁 {status}')
            self._call(user, ctrl.portal_feedback_verify, ticket.id, result='resolved')
            self.env.invalidate_all()
            if ticket.state != 'done':
                bad.append(f'{key}: 驗證後 state={ticket.state}')
        self.assertEqual(bad, [])

    # ── B：行事曆、公文入口：起始值下公文的路由放行＝舊規則；行事曆新增 12-11 起所有等級都開 ─────
    def test_calendar_and_official_doc_routes_follow_legacy(self):
        from odoo.addons.construction_office.controllers.portal_calendar import ConstructionCalendarPortal
        from odoo.addons.construction_office.controllers.portal_official_doc import ConstructionOfficialDocPortal
        cal, doc = ConstructionCalendarPortal(), ConstructionOfficialDocPortal()
        bad = []
        for key, user in sorted(self.accounts.items()):
            ok = self._call(user, cal.calendar_new)[0] == 'render'
            # 2026-12-11 使用者（手機上五項要不要也對現場人員、閱覽者開：「要」）：行事曆新增的起始值所有等級都開
            # （access_features.PHONE_SEED_OPEN_TO_ALL），所以這一格每個帳號都放行；公文照舊規則
            if not ok:
                bad.append(f'{key}: calendar/new 沒放行（起始值所有等級都開）')
            ok = self._call(user, doc.official_doc_new, self.p.id)[0] == 'render'
            if ok != bool(user._portal_can_write()):
                bad.append(f'{key}: official-doc/new 放行={ok}，舊規則={user._portal_can_write()}')
        self.assertEqual(bad, [])

    # ── E：個人例外開不出固定規則 ─────────────────────────────────────────────
    def test_override_cannot_open_fixed_rules(self):
        for key in ('field/supervision', 'boss/supervision/phone', 'observer/contractor', 'manager/contractor/role'):
            user = self.accounts[key]
            for op in (af.OP_CREATE, af.OP_WRITE, af.OP_UNLINK):
                self._override(user, 'p.inspection_type', op, 'allow')
                self.assertFalse(user._phone_can('p.inspection_type', op), f'{key} {op}')
