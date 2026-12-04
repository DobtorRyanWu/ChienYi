# -*- coding: utf-8 -*-
"""契約金額新規則（2026-12-02 使用者定案 R1～R7）：把既有資料照新規則重設、重算（18.0.2.9.0）。

對每一個工程都跑（通用規則）：
  M1 原始契約金額
     ・沒有已套用的變更單 → ＝契約金額（重算時 base 的 compute 自己同步）。
     ・有已套用的變更單 → ＝第一張已套用變更單「套用前的契約金額」：
       取那一張計入契約金額的頂層彙總明細原金額合計；沒有頂層明細 → 現在契約金額－新算法的本次合計。
     ・勾了「手動輸入」又有已套用變更單 → 不改、列出（不知道手填是在哪一張之前）。
     ・現在的值跟算出來的不同 → 照 M1 改，逐筆寫進 log（正式站靠這張清單找逐案修正的對象）。
  M2 照新算法重算：變更單本次（預約式只剩發包工程費調整）／變更前／變更後／比率；
     工程契約金額、現行契約金額、累計變更、比率；估驗計價單、結案存著的契約金額（related）。
     一律走 ORM（寫值、modified()）：存著的計算欄位 -u 不會自己重算，SQL 改又不會帶動 related。
  M3 預約式已套用、有發包工程費調整、頂層彙總列完全沒有變動（2.5.0 以前匯入工具補的那一列不含調整）
     → 照 _apply_lump_to_top_line 補上調整（印出來的變更設計詳細表才看得到；金額本身不靠它）。
     頂層彙總列有變動、又不等於調整金額的 → 不動、列出。
  M4 每個工程、每張變更單改前改後寫進 log（升級時導到 db_backups\\_upgrade_<名稱>_<日期>.log）。

放在 end-migrate（所有模組都載入、升級完才跑）：估驗計價單（construction_payment）、結案（construction_acceptance）
排在 contract_change 後面載入，放 post-migrate 時它們還不在 registry 裡，存著的 related 不會跟著工程的契約金額更新
（2026-12-02 pg18 第一次升級時用的是 post-migrate，打出來才改）。

不做的事：逐案資料修正（訂約總價≠工項合計的案子，例：正式站 111-10、111-17、112-07、111-12、112-08）
另用資料修正程式，不放在這裡。
"""

import logging

_logger = logging.getLogger(__name__)
TAG = '[契約金額 2.9.0]'

PROJECT_FIELDS = ('contract_amount', 'original_contract_amount', 'current_contract_amount',
                  'total_change_amount', 'change_rate')
ORDER_FIELDS = ('original_contract_amount', 'change_amount', 'new_contract_amount',
                'change_amount_rate')


def _r(x):
    return round(x or 0.0, 2)


def _differs(a, b, tol=0.005):
    return abs((a or 0.0) - (b or 0.0)) >= tol


def _top_lines(order):
    return order.line_ids.filtered(
        lambda l: l.item_level == 0 and not l.exclude_from_contract_amount)


def run(env):
    """實際做事；回傳報告（測試用）。"""
    from odoo.addons.construction_supervision_base.models.supervision_project import (
        CONTRACT_AMOUNT_SYSTEM_WRITE)

    Project = env['project.project'].with_context(active_test=False)
    Order = env['contract.change.order']
    projects = Project.search([])
    orders = Order.search([('project_id', '!=', False)])
    report = {'original_changed': [], 'manual_locked': [], 'm3_fixed': [], 'm3_listed': [],
              'projects': [], 'orders': []}

    before_p = {p.id: tuple(p[f] for f in PROJECT_FIELDS) for p in projects}
    before_o = {o.id: tuple(o[f] for f in ORDER_FIELDS) for o in orders}
    related_models = [m for m in ('payment.estimate', 'project.closure')
                      if m in env and 'contract_amount' in env[m]._fields]

    # ── M1：先用「改之前」資料庫裡的值算出每個工程的原始契約金額 ──
    targets = {}
    for p in projects:
        applied = p._applied_change_orders()
        if not applied:
            continue                      # 重算時 base 照 R3 同步成契約金額
        if p.contract_amount_manual:
            report['manual_locked'].append((p.id, p.code, _r(p.contract_amount),
                                            _r(p.original_contract_amount)))
            _logger.warning('%s M1 不改：%s（id %s）手動輸入又有已套用變更單，原始契約金額 %.2f、'
                            '契約金額 %.2f，請人工確認', TAG, p.code, p.id,
                            p.original_contract_amount or 0.0, p.contract_amount or 0.0)
            continue
        first = applied[0]
        top = _top_lines(first)
        if top:
            target = sum(top.mapped('original_amount'))
            how = '第一張已套用變更單（%s）頂層彙總明細原金額合計' % first.name
        else:
            target = (p.contract_amount or 0.0) - sum(o._own_change_amount() for o in applied)
            how = '第一張已套用變更單（%s）沒有頂層明細：現在契約金額－本次合計' % first.name
        # 照工程的幣別進位（新台幣 rounding 1 存整數）：不進位的話寫進去會被進位，下一次跑又判成不同、再列一次
        targets[p.id] = (p.currency_id.round(target) if p.currency_id else _r(target), how)

    for p in projects.filtered(lambda r: r.id in targets):
        target, how = targets[p.id]
        if _differs(p.original_contract_amount, target):
            report['original_changed'].append((p.id, p.code, _r(p.original_contract_amount), target, how))
            _logger.info('%s M1 原始契約金額 %s（id %s）：%.2f → %.2f（%s）', TAG, p.code, p.id,
                         p.original_contract_amount or 0.0, target, how)
            p.with_context(**{CONTRACT_AMOUNT_SYSTEM_WRITE: True}).write(
                {'original_contract_amount': target})

    # ── M3：預約式舊頂層彙總列補上調整金額（金額本身不靠它，先做，M2 一起重算） ──
    for o in orders.filtered(lambda r: r.state == 'applied' and r.lump_adjust_amount
                             and r.project_id.project_type == 'reservation'):
        top = o.line_ids.filtered(lambda l: l.is_summary_line and l.item_level == 0
                                  and not l.exclude_from_contract_amount)
        if not top:
            continue
        delta = sum(top.mapped('new_amount')) - sum(top.mapped('original_amount'))
        if not _differs(delta, 0.0):
            o._apply_lump_to_top_line(o.lump_adjust_amount)
            report['m3_fixed'].append((o.id, o.name, _r(o.lump_adjust_amount)))
            _logger.info('%s M3 %s（id %s）頂層彙總列補上發包工程費調整 %.2f', TAG, o.name, o.id,
                         o.lump_adjust_amount)
        elif _differs(delta, o.lump_adjust_amount):
            report['m3_listed'].append((o.id, o.name, _r(delta), _r(o.lump_adjust_amount)))
            _logger.warning('%s M3 不動：%s（id %s）頂層彙總列變動 %.2f ≠ 發包工程費調整 %.2f，請人工確認',
                            TAG, o.name, o.id, delta, o.lump_adjust_amount)

    # ── M2：照新算法全部重算（走 ORM，related 跟著動） ──
    orders.modified(['lump_adjust_amount', 'state', 'line_ids'])
    projects.modified(['contract_amount_manual', 'original_contract_amount', 'task_ids'])
    env.flush_all()

    # ── M4：逐筆寫 log ──
    for p in projects:
        old = before_p[p.id]
        new = tuple(p[f] for f in PROJECT_FIELDS)
        row = (p.id, p.code, p.project_type, old, new)
        report['projects'].append(row)
        if any(_differs(a, b, 0.00005 if i == 4 else 0.005) for i, (a, b) in enumerate(zip(old, new))):
            _logger.info('%s 工程 %s（id %s，%s）：契約金額 %.2f → %.2f、原始 %.2f → %.2f、'
                         '累計變更 %.2f → %.2f', TAG, p.code, p.id, p.project_type,
                         old[0] or 0.0, new[0] or 0.0, old[1] or 0.0, new[1] or 0.0,
                         old[3] or 0.0, new[3] or 0.0)
    for o in orders.sorted(lambda r: (r.project_id.id, r.change_no, r.id)):
        old = before_o[o.id]
        new = tuple(o[f] for f in ORDER_FIELDS)
        report['orders'].append((o.id, o.name, o.state, old, new))
        if any(_differs(a, b, 0.00005 if i == 3 else 0.005) for i, (a, b) in enumerate(zip(old, new))):
            _logger.info('%s 變更單 %s（第 %s 次，%s）：變更前 %.2f → %.2f、本次 %.2f → %.2f、'
                         '變更後 %.2f → %.2f', TAG, o.name, o.change_no, o.state,
                         old[0] or 0.0, new[0] or 0.0, old[1] or 0.0, new[1] or 0.0,
                         old[2] or 0.0, new[2] or 0.0)
    for model in related_models:
        recs = env[model].with_context(active_test=False).search([('project_id', '!=', False)])
        bad = recs.filtered(lambda r: _differs(r.contract_amount, r.project_id.contract_amount))
        report.setdefault('related', {})[model] = (len(recs), len(bad))
        _logger.info('%s %s 存著的契約金額：%s 筆，跟工程不同 %s 筆', TAG, model, len(recs), len(bad))
    _logger.info('%s 工程 %s 個、變更單 %s 張；M1 原始契約金額改 %s 個、手動輸入不改 %s 個；'
                 'M3 補 %s 張、列出 %s 張', TAG, len(projects), len(orders),
                 len(report['original_changed']), len(report['manual_locked']),
                 len(report['m3_fixed']), len(report['m3_listed']))
    return report


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID
    env = api.Environment(cr, SUPERUSER_ID, {})
    run(env)
