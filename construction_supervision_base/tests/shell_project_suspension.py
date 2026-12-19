# -*- coding: utf-8 -*-
"""工程停工／復工／終止紀錄（6.21.0）—— odoo shell 跑，全程 savepoint rollback：
exec(open('/mnt/extra-addons/construction_supervision_base/tests/shell_project_suspension.py').read())
"""
from datetime import date
from odoo.exceptions import UserError, ValidationError, AccessError

RESULTS = []


def ok(name, cond, extra=''):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {extra}' if extra else ''))


def raises(name, exc, fn, hint=None):
    try:
        with env.cr.savepoint():
            fn()
    except exc as e:
        ok(name, hint is None or hint in str(e), str(e)[:90])
        return
    except Exception as e:  # noqa
        ok(name, False, f'別的例外 {type(e).__name__}: {e}')
        return
    ok(name, False, '沒有擋')


sp = env.cr.savepoint()
try:
    P = env['project.project']
    W = env['supervision.project.state.wizard']
    task_parent = None

    def make(code):
        p = P.create({'name': f'停工測試 {code}', 'code': code,
                      'contract_start_date': date(2026, 1, 1), 'contract_end_date': date(2026, 12, 31)})
        env['project.task'].create({'name': '工項', 'project_id': p.id})
        p.action_approve()
        p.actual_start_date = date(2026, 1, 5)
        return p

    # 畫面
    for model, vt in (('project.project', 'form'), ('supervision.project.state.wizard', 'form')):
        try:
            env[model].get_views([(False, vt)])
            ok(f'get_views {model}', True)
        except Exception as e:  # noqa
            ok(f'get_views {model}', False, str(e))
    arch = P.get_views([(env.ref('construction_supervision_base.view_supervision_project_form').id, 'form')])['views']['form']['arch']
    ok('表單有停工紀錄頁籤與終止日期', 'suspension_ids' in arch and 'termination_date' in arch
       and 'action_open_terminate_wizard' in arch and 'name="action_terminate"' not in arch)

    # 1. 停工 → 復工（精靈）
    p = make('ZZ-SUSP-1')
    act = p.action_open_suspend_wizard()
    w = W.with_context(act['context']).create({'suspend_date': date(2026, 3, 1), 'suspend_reason': '颱風'})
    w.action_confirm()
    ok('停工：狀態＝停工、一筆未復工', p.state == 'suspended' and len(p.suspension_ids) == 1
       and p.suspension_ids.suspend_date == date(2026, 3, 1) and not p.suspension_ids.resume_date
       and p.suspension_ids.reason == '颱風')
    raises('停工中不能刪未復工那筆', UserError, lambda: p.suspension_ids.unlink(), '復工')
    act = p.action_open_resume_wizard()
    w = W.with_context(act['context']).create({'resume_date': date(2026, 3, 11)})
    ok('復工精靈帶出本次停工日', w.open_suspend_date == date(2026, 3, 1) and w.open_suspend_reason == '颱風')
    w.action_confirm()
    s1 = p.suspension_ids
    ok('復工：施工中、復工日、天數 10', p.state == 'construction' and s1.resume_date == date(2026, 3, 11) and s1.days == 10)

    # 2. 手動改日期
    s1.write({'suspend_date': date(2026, 3, 2), 'resume_date': date(2026, 3, 20)})
    ok('手改停工日／復工日、天數重算 18', s1.days == 18)
    raises('復工日早於停工日被擋', ValidationError, lambda: s1.write({'resume_date': date(2026, 3, 1)}), '不可早於停工日')
    raises('停工日早於實際開工日被擋', ValidationError, lambda: s1.write({'suspend_date': date(2026, 1, 1)}), '實際開工日')
    raises('施工中清掉復工日被擋', ValidationError, lambda: s1.write({'resume_date': False}), '請填上復工日')
    # 補登一段已結束的停工
    p.write({'suspension_ids': [(0, 0, {'suspend_date': date(2026, 2, 1), 'resume_date': date(2026, 2, 6), 'reason': '補登'})]})
    ok('補登已結束的停工', len(p.suspension_ids) == 2 and sum(p.suspension_ids.mapped('days')) == 23)
    raises('期間重疊被擋', ValidationError, lambda: p.write({'suspension_ids': [(0, 0, {
        'suspend_date': date(2026, 3, 10), 'resume_date': date(2026, 3, 12), 'reason': 'x'})]}), '重疊')

    # 3. 第二次停工、兩筆未復工被擋
    p.action_suspend(date(2026, 4, 1), '第二次')
    ok('可以多次停工', len(p.suspension_ids) == 3 and p.state == 'suspended')
    raises('兩筆未復工被擋', ValidationError, lambda: p.write({'suspension_ids': [(0, 0, {
        'suspend_date': date(2026, 4, 5), 'reason': 'x'})]}))

    # 4. 停工中終止 → 那一筆留空，天數算到終止日
    act = p.action_open_terminate_wizard()
    W.with_context(act['context']).create({'termination_date': date(2026, 4, 15)}).action_confirm()
    open_line = p.suspension_ids.filtered(lambda s: not s.resume_date)
    ok('停工中終止：終止、終止日期、那筆停工天數 14', p.state == 'terminated'
       and p.termination_date == date(2026, 4, 15) and open_line.days == 14)
    p.termination_date = date(2026, 4, 20)
    ok('手改終止日期、停工天數跟著變 19', open_line.days == 19)
    # 「已終止一定要有終止日期」不在資料庫層擋（別的程式會直接寫 state），只在表單必填：看 arch
    ok('表單上已終止時終止日期必填', "required=\"state == 'terminated'\"" in arch or "required=\"state == 'terminated'\"" in arch)
    raises('終止日期早於停工日被擋', ValidationError, lambda: p.write({'termination_date': date(2026, 3, 25)}), '晚於終止日期')
    raises('終止日期早於實際開工日被擋', ValidationError, lambda: p.write({'termination_date': date(2026, 1, 2)}))
    raises('已終止不能再終止', UserError, lambda: p.action_terminate())

    # 5. 施工中終止（RPC 不帶日期＝今天）
    p2 = make('ZZ-SUSP-2')
    p2.action_terminate()
    ok('不帶日期＝今天', p2.termination_date == date.today())
    p3 = make('ZZ-SUSP-3')
    raises('還沒終止不能填終止日期', ValidationError, lambda: p3.write({'termination_date': date(2026, 5, 1)}), '還沒終止')
    a3 = p3.action_open_suspend_wizard()
    raises('停工沒原因被擋', UserError, lambda: W.with_context(a3['context']).create({}).action_confirm(), '停工原因')
    raises('終止日期早於實際開工日被擋（沒停工過的工程）', ValidationError,
           lambda: p2.write({'termination_date': date(2026, 1, 2)}), '實際開工日')

    # 6. 非 admin 帳號（匯入帳號 test：代操作員）走精靈
    u = env['res.users'].search([('login', '=', 'test')], limit=1)
    if u:
        p4 = make('ZZ-SUSP-4')
        pw = p4.with_user(u)
        act = pw.action_open_suspend_wizard()
        env['supervision.project.state.wizard'].with_user(u).with_context(act['context']).create(
            {'suspend_date': date(2026, 6, 1), 'suspend_reason': 'test 帳號'}).action_confirm()
        act = pw.action_open_resume_wizard()
        env['supervision.project.state.wizard'].with_user(u).with_context(act['context']).create(
            {'resume_date': date(2026, 6, 3)}).action_confirm()
        pw.suspension_ids.write({'resume_date': date(2026, 6, 4)})
        ok('代操作員帳號：停工、復工、手改日期', p4.state == 'construction' and p4.suspension_ids.days == 3)
    else:
        ok('找不到 test 帳號', False)

    # 7. 補登的舊資料
    ok('migration 補登 3 筆', env['supervision.project.suspension'].search_count(
        [('reason', 'like', '系統升級時依狀態變更紀錄補登')]) == 3)
finally:
    sp.close(rollback=True)

fails = [n for n, r in RESULTS if not r]
print(f'\n=== {len(RESULTS) - len(fails)}/{len(RESULTS)} 通過 ===')
for n in fails:
    print('  FAIL', n)
