# -*- coding: utf-8 -*-
"""權限開關表段 3 審查（2026-12-10）：可重現的失敗案例。每個方法對應審查報告一條；預期「修前會失敗」。"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_access_switch import SwitchTools
from .test_role_accounts import RoleMatrixCase


@tagged('post_install', '-at_install', 'review_stage3')
class TestReviewStage3(RoleMatrixCase, SwitchTools):

    def setUp(self):
        super().setUp()
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()

    def _need(self, model):
        if model not in self.env.registry:
            self.skipTest(f'這個庫沒有 {model}')

    def _claim(self, project, company):
        return self.env['payment.claim'].create({'project_id': project.id, 'company_id': company.id,
                                                 'claim_amount': 100})

    # R1：partner_guard 只檢查 vals；context default_* 補進來的值不經檢查
    def test_r1_context_default_bypasses_assignee_check(self):
        self._need('mail.activity')
        self._need('payment.claim')
        claim = self._claim(self.p_a, self.co_a)
        base = {'res_model_id': self.env['ir.model']._get_id('payment.claim'), 'res_id': claim.id,
                'summary': '段3審查 default 繞過'}
        Activity = self.env['mail.activity'].with_user(self.cb)
        # 對照：直接寫 user_id 指給別家的人會被擋（test_activity_scope_and_assignee 已鎖住）
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                Activity.create(dict(base, user_id=self.sb.id))
        # 同一件事，改用 context default_user_id：vals 裡沒有 user_id，PARTNER_REFS 不檢查
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                activity = Activity.with_context(default_user_id=self.sb.id).create(base)
                self.assertNotEqual(activity.sudo().user_id, self.sb, '待辦被指派給別家公司的人')

    # R2：同一個洞用在「指到哪一筆待辦」——精靈 related 欄位是 sudo 算的，會讀到別人待辦的摘要
    def test_r2_context_default_activity_leaks_summary(self):
        self._need('qy.todo.done.wizard')
        self._need('payment.claim')
        claim = self._claim(self.p_a, self.co_a)
        others = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('payment.claim'), 'res_id': claim.id,
            'summary': '段3審查祕密摘要', 'user_id': self.sb.id})
        Wizard = self.env['qy.todo.done.wizard'].with_user(self.cb).with_context(default_activity_id=others.id)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                wizard = Wizard.create({})
                self.assertNotEqual(wizard.summary, '段3審查祕密摘要', '讀到別人待辦的摘要')

    # R3：qy.mindmap.workbook 的擁有者（user_id）沒列進 PARTNER_REFS，可以把自己公司的活頁簿轉給別家公司的人
    def test_r3_mindmap_owner_cannot_be_foreign_user(self):
        self._need('qy.mindmap.workbook')
        workbook = self.env['qy.mindmap.workbook'].create(
            {'name': '段3審查 轉擁有者', 'company_id': self.co_a.id, 'project_id': self.p_a.id})
        mine = workbook.with_user(self.cb)
        self.assertTrue(mine.search([('id', '=', workbook.id)]), '前提：cb 看得到（自己公司、工程在範圍內）')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'user_id': self.sb.id})
        self.assertNotEqual(workbook.user_id, self.sb)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                self.env['qy.mindmap.workbook'].with_user(self.cb).create(
                    {'name': '段3審查 建給別人', 'user_id': self.sb.id})

    # R4：試算表的寫入範圍＝讀取範圍，讀取範圍含 reader_ids（唯讀被分享者）→ 唯讀者改得動、刪得掉
    def test_r4_spreadsheet_reader_is_read_only(self):
        self._need('spreadsheet.spreadsheet')
        sheet = self.env['spreadsheet.spreadsheet'].create(
            {'name': '段3審查 唯讀分享', 'owner_id': self.sb.id, 'reader_ids': [(6, 0, self.cb.ids)]})
        mine = sheet.with_user(self.cb)
        self.assertTrue(mine.search([('id', '=', sheet.id)]), '前提：被分享為唯讀者，看得到')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'name': '段3審查 唯讀者改名'})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.unlink()
        self.assertTrue(sheet.exists())

    # R5（功能）：被邀請的人回覆邀請。第 1 輪放寬行程的「改」，第 2 輪重現旁路（test_r2_*）→ 撤回。
    # 2026-12-11 使用者「做」：改由 models/calendar_reply.py 只准回覆本人那一列（行程的權限不放寬）。
    def test_r5_invitee_can_reply_own_invitation(self):
        self._need('calendar.event')
        event = self.env['calendar.event'].create({
            'name': '段3審查 邀請', 'start': '2026-12-11 01:00:00', 'stop': '2026-12-11 02:00:00',
            'partner_ids': [(6, 0, (self.cb.partner_id | self.sb.partner_id).ids)]})
        mine = event.attendee_ids.filtered(lambda a: a.partner_id == self.cb.partner_id)
        other = event.attendee_ids.filtered(lambda a: a.partner_id == self.sb.partner_id)
        self.assertTrue(mine and other, '前提：cb、sb 都是出席者')
        mine.with_user(self.cb).do_accept()
        self.assertEqual(mine.state, 'accepted')
        mine.with_user(self.cb).do_tentative()
        self.assertEqual(mine.state, 'tentative')
        # 只能回覆自己那一列：別人的那一列、直接寫狀態都照擋
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                other.with_user(self.cb).do_decline()
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                (mine | other).with_user(self.cb).do_accept()
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.with_user(self.cb).write({'state': 'declined'})
        self.assertEqual((mine.state, other.state), ('tentative', 'needsAction'))
        # 方法閘門：表單上的按鈕（type=object 走閘門）回覆自己的放行、別人的不放
        from ..models.method_gate import gate_verdict
        env = self.env(user=self.cb)
        self.assertEqual(gate_verdict(env, 'calendar.attendee', 'do_accept', [mine.ids]), [])
        self.assertTrue(gate_verdict(env, 'calendar.attendee', 'do_accept', [self._foreign_attendee().ids]),
                        '看不到的行程上的出席者：閘門擋')

    def _foreign_attendee(self):
        """cb 不是出席者、也不是主辦人的行程上的一列出席者（cb 讀不到）。"""
        event = self.env['calendar.event'].create({
            'name': '段3審查 別人的行程', 'start': '2026-12-11 07:00:00', 'stop': '2026-12-11 08:00:00',
            'partner_ids': [(6, 0, self.sb.partner_id.ids)]})
        return event.attendee_ids[:1]

    def test_r5_reply_needs_switch_read(self):
        """表上「待辦與行事曆」的「查」關掉：行程讀不到，回覆也擋。"""
        self._need('calendar.event')
        from odoo.addons.construction_supervision_base.models import access_features as af
        event = self.env['calendar.event'].create({
            'name': '段3審查 查關掉', 'start': '2026-12-11 09:00:00', 'stop': '2026-12-11 10:00:00',
            'partner_ids': [(6, 0, self.cb.partner_id.ids)]})
        mine = event.attendee_ids.filtered(lambda a: a.partner_id == self.cb.partner_id)
        self._switch(af.SIDE_CONTRACTOR, af.TIER_BOSS, 'b.todo', read=False)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.with_user(self.cb).do_accept()
        self.assertEqual(mine.state, 'needsAction')

    # ── 修後的正常案例（原本就該成功的，修法不能弄壞） ──────────────────────────────
    def test_r4_owner_and_contributor_still_work(self):
        """試算表：擁有者能改能刪；被點名可編輯的人能改、不能刪。"""
        self._need('spreadsheet.spreadsheet')
        Sheet = self.env['spreadsheet.spreadsheet']
        shared = Sheet.create({'name': '段3審查 可編輯分享', 'owner_id': self.sb.id,
                               'contributor_ids': [(6, 0, self.cb.ids)]})
        shared.with_user(self.cb).write({'name': '段3審查 可編輯者改名'})
        self.assertEqual(shared.name, '段3審查 可編輯者改名')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                shared.with_user(self.cb).unlink()
        own = Sheet.with_user(self.cb).create({'name': '段3審查 自己的'})
        self.assertEqual(own.owner_id, self.cb)
        own.write({'name': '段3審查 自己的改名'})
        own.unlink()
        self.assertFalse(own.exists())

    def test_r5_reply_from_calendar_and_organizer_only_edits(self):
        """行事曆畫面的回覆（change_attendee_status）可以（2026-12-11 起）；被邀請的人改不了、刪不了行程、
        留不了一般的言；主辦人照常改自己的行程。"""
        self._need('calendar.event')
        event = self.env['calendar.event'].create({
            'name': '段3審查 畫面回覆', 'start': '2026-12-11 03:00:00', 'stop': '2026-12-11 04:00:00',
            'partner_ids': [(6, 0, self.cb.partner_id.ids)]})
        event.with_user(self.cb).change_attendee_status('declined', 'self_only')
        self.assertEqual(event.attendee_ids.filtered(lambda a: a.partner_id == self.cb.partner_id).state, 'declined')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                event.with_user(self.cb).message_post(body='段3審查 被邀請的人留言')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                event.with_user(self.cb).write({'name': '段3審查 被邀請的人改名'})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                event.with_user(self.cb).unlink()
        self.assertEqual(event.name, '段3審查 畫面回覆')
        own = self.env['calendar.event'].with_user(self.cb).create({
            'name': '段3審查 自己主辦', 'start': '2026-12-11 05:00:00', 'stop': '2026-12-11 06:00:00'})
        own.write({'name': '段3審查 自己主辦改名'})
        self.assertEqual(own.name, '段3審查 自己主辦改名')

    # ── 第二輪審查（行程「改」權限含被邀請的行程之後的旁路） ────────────────────────────
    def _r2_event(self, name, hour):
        return self.env['calendar.event'].create({
            'name': name, 'start': f'2026-12-12 {hour:02d}:00:00', 'stop': f'2026-12-12 {hour + 1:02d}:00:00',
            'partner_ids': [(6, 0, self.cb.partner_id.ids)]})

    # R2-1：核心 mail.activity._check_access 對「規則擋下的活動」改看來源單據的寫入權；
    # 行程的寫入權現在含被邀請的人 → 被邀請的人能改、刪主辦人掛在這個行程上的待辦（不經 calendar.event.write，ORGANIZER_ONLY 擋不到）
    def test_r2_invitee_can_change_organizers_activity_on_event(self):
        self._need('calendar.event')
        event = self._r2_event('段3審查二 待辦旁路', 1)
        activity = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('calendar.event'), 'res_id': event.id,
            'summary': '段3審查二 主辦人的待辦', 'user_id': self.sb.id})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                activity.with_user(self.cb).write({'summary': '段3審查二 被改掉'})
        self.assertEqual(activity.summary, '段3審查二 主辦人的待辦')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                activity.with_user(self.cb).unlink()
        self.assertTrue(activity.exists(), '主辦人的待辦被被邀請的人刪掉')

    # R2-2：message_subscribe／message_unsubscribe 只查來源單據的 write；被邀請的人能把任意聯絡人加成行程追蹤者、
    # 也能把主辦人從追蹤者移掉（不經 calendar.event.write）
    def test_r2_invitee_cannot_edit_followers_of_others_event(self):
        self._need('calendar.event')
        event = self._r2_event('段3審查二 追蹤者旁路', 3)
        outsider = self.sb.partner_id
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                event.with_user(self.cb).message_subscribe(partner_ids=outsider.ids)
        self.assertNotIn(outsider, event.sudo().message_partner_ids, '別家公司的人被加成追蹤者')
        event.sudo().message_subscribe(partner_ids=outsider.ids)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                event.with_user(self.cb).message_unsubscribe(partner_ids=outsider.ids)
        self.assertIn(outsider, event.sudo().message_partner_ids, '追蹤者被被邀請的人移除')
