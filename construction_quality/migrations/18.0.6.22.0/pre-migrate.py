# -*- coding: utf-8 -*-
"""18.0.6.22.0：拿掉缺失編號全庫唯一（2026-12-06 使用者決定比照舊系統）。

defect_no_unique 已從 construction.daily.defect.mixin 的 _sql_constraints 拿掉，但 Odoo 升級
**不會**自動刪除資料庫裡已存在的約束 —— 不在這裡刪，兩個工程用同一個前綴、同一天各建第 1 號
照樣會被舊約束擋下。一般式（construction_general 的表）、預約式兩張表都在這裡刪；兩條約束當初
都登記在 construction_quality 底下。同日序號的 unique_sequence_per_day 不動。
"""

TABLES = ('general_defect_improvement', 'reservation_defect_improvement')


def migrate(cr, version):
    if not version:
        return
    for table in TABLES:
        cr.execute('ALTER TABLE IF EXISTS %s DROP CONSTRAINT IF EXISTS %s_defect_no_unique' % (table, table))
    # 一併清掉 Odoo 對這條約束的登記（含早期抽象 mixin 留下的那一筆），避免日後解除安裝時去刪一條不存在的約束
    names = tuple('%s_defect_no_unique' % t for t in TABLES + ('construction_daily_defect_mixin',))
    cr.execute('DELETE FROM ir_model_constraint WHERE name IN %s', (names,))
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE model = 'ir.model.constraint'
           AND module = 'construction_quality'
           AND name IN %s
    """, (tuple('constraint_' + n for n in names),))
