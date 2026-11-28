# -*- coding: utf-8 -*-
"""18.0.3.20.2：樣板唯一鍵放寬到只限預設那份（2026-11-28）。

舊 SQL 約束 unique_default_type_company（template_type, is_default, company_id）已從 _sql_constraints 拿掉，
但 Odoo 升級不會自動刪資料庫裡已存在的約束——不刪的話同公司同類型的非預設樣板仍只能一份。
新的部分唯一索引（只限 is_default）由模型 init() 建立。
升級前已查：dev 沒有任何「同類型、同公司、有兩份預設」的資料（舊約束更嚴，新索引不會被既有資料違反）。
"""
OLD_CONSTRAINT = 'document_template_unique_default_type_company'


def migrate(cr, version):
    if not version:
        return
    cr.execute('ALTER TABLE document_template DROP CONSTRAINT IF EXISTS %s' % OLD_CONSTRAINT)
    # 一併清掉 Odoo 對這條約束的登記，避免日後解除安裝時去刪一條不存在的約束
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE model = 'ir.model.constraint' AND module = 'construction_template' AND name = %s
    """, ('constraint_unique_default_type_company',))
    cr.execute('DELETE FROM ir_model_constraint WHERE name = %s', (OLD_CONSTRAINT,))
