# -*- coding: utf-8 -*-
{
    'name': 'ChienYi × dobtor_doc_editor 整合橋接',
    # 1.1.0: 缺失改善橋接從 supervision.defect(NCR) 改指 general.defect.improvement
    # 1.3.0: 一般式自主檢查的承攬廠商改為純文字（construction_quality 4.6.0）——
    #        協作者不再含承攬廠商的 user_ids，render context 改吃 contractor_name
    #        （與預約式版本一致）
    # 1.4.0: 預約式 render context 移除 subcontractor（協力廠商欄已從模型移除；
    #        已確認 doc_template 內沒有該佔位符）
    'version': '18.0.1.7.0',  # 1.7.0（2026-12-11）：文件範本每家公司各一份——營造方帳號「自己的公司」是範圍公司（models/doc_template_company.py；搭配 dobtor_doc_editor 2.5.0）。沒有資料庫欄位異動。 1.6.0（2026-11-28）：後台角色帳號（唯讀）按「開啟線上文件」——文件已建好開唯讀預覽頁（/construction/linked-doc/<模型>/<id>），還沒建只提示，不建文件、不寫單據（models/linked_doc_role_readonly.py；閘門放行在公司儀表板 2.20.0）。其他帳號不變。 1.5.3（2026-11-27）：送審文件範本的「實際送審日」（代號 final_date）改給實際送審日期（review_date），原本給的 final_review_date 是審查日期。代號名稱不變，資料庫裡的範本不用動。 1.5.2（2026-11-22）：預約式自主檢查是全工區時，文件的通報單（slip_no）寫「全工區」
    'category': 'Construction/Integration',
    'summary': '把 doc.linked.mixin 真實植入 ChienYi 模型（Sprint 21）',
    'description': """
ChienYi × dobtor_doc_editor Bridge
====================================

Sprint 21 P1-2 second leg：讓 ChienYi 模組能透過 dobtor_doc_editor 的
``doc.linked.mixin`` 開啟線上協作文件，補上原規劃唯一剩下的 P 級缺口。

設計原則
--------
* **Bridge 模組**：本身不修改 construction_quality 或 dobtor_doc_editor 任一個原始檔，
  只在 ``_inherit`` 鏈上插入 mixin；兩邊單獨安裝皆不受影響。
* **Pull-on-demand**：用戶在後台點「開啟線上文件」按鈕才建立 doc.document，
  避免一堆空白文件污染 DB。
* **Hook overrides**：依 docs/chienyi_integration_examples.md §3 的模式覆寫
  ``_doc_default_template_xml_id`` / ``_doc_initial_name`` / ``_doc_collaborators``
  / ``_doc_render_context``。

植入範圍
--------
* general.self.inspection — 一般式自主檢查（Sprint 21）
* reservation.self.inspection — 預約式自主檢查（Sprint 22）
* general.defect.improvement — 一般式缺失改善（原掛 supervision.defect，NCR 移除後改指）
* payment.estimate — 估驗計價（Sprint 22）
* construction.meeting.record — 監造會議記錄（Sprint 24，搭配 construction_meeting_record 模組）

Sprint 24 後 4 個 dobtor 預設樣板（self_inspection / defect_improvement /
payment_estimate / meeting_record）全部有 host model 引用，引用率達 100%。
    """,
    'author': 'ChienYi × dobtor_doc_editor',
    'license': 'LGPL-3',
    'depends': [
        'dobtor_doc_editor',
        'construction_quality',
        'construction_general',   # general.defect.improvement 橋接（NCR 移除後改指）
        'construction_payment',
        'construction_meeting_record',
        'construction_review',
    ],
    'data': [
        'security/doc_role_bridge.xml',
        'views/general_self_inspection_views.xml',
        'views/reservation_self_inspection_views.xml',
        'views/general_defect_improvement_views.xml',
        'views/payment_estimate_views.xml',
        'views/meeting_record_views.xml',
        'views/review_application_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
