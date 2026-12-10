# 受限帳號 runbook（公司儀表板 S3，2026-11-11）

給要對某個站「降版、回退、解除安裝公司儀表板、上 S3」的人。指令裡的 `<DB>` 換成那個站的資料庫名；
帳密不要寫進指令列歷史（用環境變數或互動輸入）。

「受限帳號」＝讀取範圍被本模組（`rule_scope`）收窄的帳號：營造廠主管、控台讀取、後台角色帳號（營造老闆／營造主管／
監造老闆／監造主管），以及**前台營造帳號**。本模組一旦不見（解除安裝、降版到沒有這些程式的版本），
它們的範圍限制就跟著不見：內部帳號只剩隱含的「內部使用者」＝看得到整家公司；前台營造帳號回到
「Portal 老闆 (1=1)」看整家監造公司（跨營造廠）。

## 1. 列出受限帳號（唯一清單）

hook、換版工具與本 runbook 用同一個函式：`res.users.dash_restricted_account_logins()`（`models/restricted_accounts.py`）。
換版工具 `tools/qytech_deploy/qd.py` 的降版硬擋已經改成呼叫它（odoo18-docker `34d6265`）：先判斷有沒有降版，有才呼叫；
清單任一桶非空、呼叫失敗（非系統管理者、群組定義不完整、舊版站沒有這個方法）或回傳格式不對一律擋。
控台「下載」、NAS 手動換包不經 qd.py，那兩條路降版前仍要手動跑本節。

- 只有系統管理者能呼叫，其他人一律 AccessError；唯讀。
- 回傳 `{'internal': [login, …], 'portal': [login, …]}`：`res.users._dash_is_restricted()`（全系統唯一一份判斷，含前台營造帳號）
  為真的帳號，各含啟用中與**已封存**的，依 login 排序；前台（share）在 portal、其餘在 internal；超級使用者排除。
- **fail-closed**：判斷函式靠 5 個受限群組（`group_contractor_manager`、`group_console_reader`、`group_role_boss`、
  `group_role_manager`、`group_role_supervision`，`models/res_users_guard.py` 的 `CARRIER_GROUP_XMLIDS`）認人；任一個的 xmlid
  找不到（半套解除安裝、手動刪）就 UserError「受限群組定義不完整，無法確認受限帳號」，不回殘缺的清單。先把群組資料修好再列。

odoo shell（本機 dev 或站上容器裡，一行）：

```bash
echo "print(env['res.users'].dash_restricted_account_logins()); env.cr.rollback()" \
  | docker exec -i odoo18 odoo shell -c /etc/odoo/odoo.conf -d <DB> --no-http --log-level=warn
```

RPC（系統管理者帳號；密碼從環境變數讀，不要打在指令列）：

```bash
python3 -c "import os,xmlrpc.client as x; u='https://<站>'; db='<DB>'; who=os.environ['ODOO_LOGIN']; pw=os.environ['ODOO_PASSWORD']; uid=x.ServerProxy(u+'/xmlrpc/2/common').authenticate(db,who,pw,{}); print(x.ServerProxy(u+'/xmlrpc/2/object').execute_kw(db,uid,pw,'res.users','dash_restricted_account_logins',[]))"
```

## 2. 回退、降版、解除安裝之前

**清單（含已封存）必須是空的。** 不空時：

- 解除安裝：`uninstall_hook` 直接拒絕（UserError 會列出兩段 login 與本檔路徑），不會替人封存；清單本身 UserError（群組定義不完整）也拒絕。
- 降版：qd.py 的 `downgrade_block` 會自動擋（先判斷有沒有降版，有才呼叫本函式；清單非空或呼叫失敗一律擋，見第 1 節）。
  不經 qd.py 的降版（控台「下載」、NAS 手動換包）請手動跑第 1 節，清單（含已封存）為空才降版。

逐一處置：

| 帳號 | 處置 |
|---|---|
| 後台角色帳號（`demo_role_*` 這類，內部） | 使用者表單 → 動作 →「改回前台角色帳號」（S2 的伺服器動作，同一個 user id 逐欄寫回轉換前設定、清掉 `dash_role_origin`）。改回後若是**營造方**前台帳號，仍會列在 portal（見下一列）；監造方改回後不再列出。 |
| 營造廠主管、控台讀取（內部） | 移除載體群組並清掉範圍公司（等於收回這個帳號的身分，先跟使用者確認），或刪除帳號。**只封存不夠**（見下）。<br>判斷依據是 `res.users._dash_is_restricted()`（`construction_supervision_base/models/res_users.py`）：控台讀取、營造方、後台角色帳號任一成立就受限；營造方是「營造廠主管群組、勾營造組織（`is_contractor_org`）、營造組織群組（`group_contractor_org`）、範圍公司是營造廠、**主要公司（`company_id`）是營造廠**」任一個成立。所以**主要公司本身是營造廠**的營造廠主管，只移除群組、清掉範圍公司**仍會被列出**——要一併把主要公司（與允許公司）改成非營造廠、取消勾選營造組織。處置完再跑第 1 節確認不在清單上。 |
| 前台營造帳號（portal） | 沒有安全的「轉換」：拿掉營造標記等於把它變成另一種帳號。實務上**只要庫裡還有營造廠前台帳號，儀表板模組就不能解除安裝**——這是刻意的。真的要拆，先和使用者確認每個帳號要刪除或改成監造方。 |
| 已封存的受限帳號 | 照它原本的種類處置（上面三列）；**只封存不夠**（見下）。 |

**為什麼只封存不夠**：清單含已封存的帳號，所以封存之後 hook（與之後的 qd.py）照樣擋。這樣擋是對的——限制它的群組、規則與
`rule_scope` 都屬於本模組，解除安裝或降版後它們全都不在了；之後只要有人把這個帳號解封，它就是一個看得到整家公司的內部帳號
（前台營造帳號則看整家監造公司），而且沒有任何東西會再提醒。封存只是「現在登不進來」，不是「這個帳號不再受限」。

**放行條件：清單（含已封存）為空。** 處置完再跑一次第 1 節，確認 `{'internal': [], 'portal': []}`。

### hook 拒絕之後（已知副作用；S3 fix1 依核心原始碼更正）

- hook 在核心刪模組資料之前執行（`odoo/modules/loading.py` STEP 5），raise 會讓**這次解除安裝**回滾。
- 載入失敗時核心呼叫 `reset_modules_state()`（`odoo/modules/registry.py` 的 `Registry.new` → `loading.py` `reset_modules_state`），
  把「待解除安裝」「待升級」一律改回「已安裝」：**只失敗這一次**，模組不會卡在待解除安裝，之後的 `-u` 不會因為這道檢查失敗，
  也沒有「取消解除安裝」要按。
- **只有「同一輪同時有 `-u` 與待解除安裝」時**另有副作用（從介面單純解除安裝、沒有同時升級時，這一輪沒有被升級的模組，下面這些都不會跑）。
  行號是 Odoo 18 核心 `odoo/modules/loading.py`：各模組的資料在載入時**逐模組 commit**（`:255`），但每個模組的「已安裝＋新版本號」
  標記（`:297`）寫在它自己 commit 之後、要等下一個模組 commit 才落地。hook 在 STEP 5（`:569`）raise 時，**最後一次逐模組 commit
  之後**做的事一起回滾：
  - 最後一個被升級模組的版本標記（`latest_version` 停在舊版，`check_schema_sync`／qd.py 會判它落後）；
  - STEP 3.5 各模組的 end-migration（`:523`）；
  - STEP 3.6 `registry.finalize_constraints()`（`:532`，升級時延後套用的資料庫約束）；
  - STEP 4 整輪的 `ir.model.data._process_end(processed_modules)`（`:545`）：**這一輪所有被升級的模組**從資料檔拿掉的
    紀錄（規則、ACL、選單、視圖……）的清理。
  其他模組的版本標記已經 commit 成新版，之後只 `-u` 最後那個模組不會替它們重跑 `_process_end`——處理完帳號後，
  **把這一輪 `-u` 的模組全部再 `-u` 一次**。

## 3. 上 S3 之前各站要查（換版 precheck 也會擋）

S3 在 18 個模型（估驗、請款、計量驗收、非契約工項、契約變更、預定進度、進度報告、即時損益、損益支出、工項版本、
工項分析）加了**全域公司規則**：紀錄所屬工程的公司要在使用者目前選取的公司裡。工程公司空白不放行。
讀取、刪除、建立由規則擋；寫入另由寫後檢查擋（改掛到別家公司的工程／父單、把有工程的估驗／變更單改成工程空白都會被拒，
`construction_supervision_base/models/company_rule_write_guard.py`）。

```sql
-- (1) 必須是 0：工程公司空白的工程，底下的估驗等會對所有非 sudo 的人消失（沒有錯誤訊息，列表就是空的）
SELECT count(*) FROM project_project WHERE company_id IS NULL;

-- (2) 前台成員：參與的工程，其公司不在帳號允許公司裡（上 S3 後讀不到該工程的估驗等；核心工程規則本來就要求同一件事）
SELECT u.login, p.code, p.company_id
FROM supervision_project_member m
JOIN res_users u ON u.id = m.user_id
JOIN project_project p ON p.id = m.project_id
WHERE u.active
  AND NOT EXISTS (SELECT 1 FROM res_company_users_rel r WHERE r.user_id = u.id AND r.cid = p.company_id);

-- (2b) 前台老闆（group_portal_subscriber）：前台列工程是 sudo、全庫都列（一庫一公司的設計），之後「以本人身分再過一次 ir.rule」，
--      上 S3 後只剩允許公司裡的工程讀得到估驗等。列出「有工程、但不在老闆允許公司裡」的公司（多公司庫 jt 會列很多，確認是不是預期）
SELECT u.login, c.id AS company_id, c.name AS company
FROM res_users u
JOIN res_groups_users_rel g ON g.uid = u.id
JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = g.gid
     AND d.module = 'construction_supervision_base' AND d.name = 'group_portal_subscriber'
CROSS JOIN (SELECT DISTINCT company_id FROM project_project WHERE active) pc
JOIN res_company c ON c.id = pc.company_id
WHERE u.active AND u.share
  AND NOT EXISTS (SELECT 1 FROM res_company_users_rel r WHERE r.user_id = u.id AND r.cid = pc.company_id)
ORDER BY 1, 2;

-- (3) 工程後台使用者／代操作員：有工程的公司裡，哪些不在他的允許公司（上 S3 後他看不到那些公司的估驗等——確認是不是預期）
SELECT u.login, c.id AS company_id, c.name AS company
FROM res_users u
JOIN res_groups_users_rel g ON g.uid = u.id
JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = g.gid
     AND d.module = 'construction_supervision_base' AND d.name = 'group_supervisor_admin'
CROSS JOIN (SELECT DISTINCT company_id FROM project_project WHERE active) pc
JOIN res_company c ON c.id = pc.company_id
WHERE u.active AND NOT u.share AND u.id <> 1
  AND NOT EXISTS (SELECT 1 FROM res_company_users_rel r WHERE r.user_id = u.id AND r.cid = pc.company_id)
ORDER BY 1, 2;

-- (4) 參考：工程公司以外的工項公司空白（核心工項規則放行公司空白；S3 只對工項版本與工項分析以工程公司為準）
SELECT count(*) FILTER (WHERE t.active) AS active_blank, count(*) AS all_blank
FROM project_task t WHERE t.company_id IS NULL AND t.project_id IS NOT NULL;
```

(1) 不是 0 就不准上，先替那些工程補公司。(2)(2b)(3) 有列出來的，先確認是不是預期（多公司庫 jt 最要緊）。

## 3b. 上 S4 之前各站要查（S4，2026-11-12）

S4 在照片、施工日誌（＋明細、材料、特定項目、天氣、人機料與明細）、檢試驗（項目、統計、記錄、預警、頻率條件）、一般式缺失、
自主檢查（一般式／預約式＋項目、量測）、預約式缺失、通報單（＋工項、停工）、送審、工程文件、資料夾、工程成員、工項（project.task）
共 29 個模型加了同樣的全域公司規則：**紀錄所屬工程的公司**要在使用者目前選取的公司裡（子表沿父單；不看紀錄自己的 company_id）。
工程空白放行的只有：檢試驗項目／頻率條件、資料夾、工程文件（三者的工程欄位目前必填，實際上不會空）與工項的私人任務。
寫入面同 S3（寫後檢查、related 的工程欄位不能直接寫）；1b 的「單據」跟著變大：照片、日誌、工項等都算。
例外（2026-11-13 放寬）：開案時系統自己產生的不算單據——**空的資料夾**（開案自動建整套標準資料夾；裡面有任何一個檔才算）
與**工程成員名單**（前台開案會把建立者加成成員）。所以剛開、還沒有任何資料的工程，有工程寫權的人仍可改公司；
一有照片、日誌、估驗、工項、檔案等任何一筆，就只有系統管理者／代操作員能改。
「任何一筆」不限於有公司規則的那些模型：公文、行事曆、會議記錄、驗收、契約材料、水位等，只要直接掛在工程底下都算
（程式從所有模型裡掃指向工程的欄位，不另寫清單，新模組自動算進去）。

上線前先跑 §3 的 (1)(2)(2b)(3)，再跑 **`runbook/s4_precheck.sql`**（本模組目錄裡，全部唯讀）：

```bash
psql -d <DB> -At -F ' | ' -f construction_company_dashboard/runbook/s4_precheck.sql
```

檔內分五段（每段以 `-- [段名]`／`-- [/段名]` 包起來）：
- **(S4-1)** 每個 S4 規則模型一列（SQL 檢視「檢試驗統計」除外）：所屬工程空白、或工程公司空白的筆數——**必須全部是 0**
  （規則 fail-closed，上 S4 後非 sudo 的人全部看不到）。路徑與規則相同（子表沿規則用的欄位）；工程空白放行的
  檢試驗項目／頻率條件／資料夾／工程文件與工項，只數「有工程、但工程公司空白」。這一段由測試
  `test_s4_precheck_sql_covers_every_rule_model` 在測試庫實跑、鎖住「列＝規則模型的資料表」，新增或拿掉規則模型時沒跟著改會紅。
- **(S4-1b)** 規則用的 stored related project_id 與父單不一致的筆數——**也必須是 0**。
- **(S4-2)** 最近 180 天自己建立的照片／日誌／缺失／自主檢查／通報單／送審，工程公司不在本人允許公司裡的帳號（0 列＝沒有）。
- **(S4-3)** 工項被指派人的允許公司不含工程公司的帳號（0 列＝沒有）。
- **(S4-4)** 參考：上 S4 前一般內部帳號就讀得到的資料夾、工程成員、公司空白工項，各工程公司的筆數。

(S4-1)(S4-1b) 不是 0 就不准上（先補工程或公司；related 失真的先把 project_id 補成父單的值——`-u` 不會重算既有的 stored related）。(S4-2)(S4-3) 有列出來的先確認（多公司庫 jt 最要緊：任泰的人建在別家公司工程的資料，上線後他自己也看不到）。
dev 11-13 實跑 `s4_precheck.sql`：(S4-1)(S4-1b) 全 0、(S4-2)(S4-3) 0 列。

## 3c. 上 S5 之前各站要查（S5，2026-11-18）

S5 把 S4 排到下一輪的模型補上同樣的全域公司規則，共 20 個模型：自主檢查樣板（＋時機、段落、項目、量測）、缺失編號前綴設定、
文件樣板、會議記錄、週施工排程（＋明細）、初驗／正驗／驗收缺失／結案（＋明細、結案文件）、機具設備（＋維護請求）、
計畫書送審管制。原則照舊：**紀錄所屬工程的公司**要在使用者目前選取的公司裡，子表沿父單，不看紀錄自己的 company_id
（機具的 company_id 是獨立欄位、預設帶建立者當時選的公司，可能和工程對不上）。

沒有工程的紀錄，這一輪有三種處理（使用者 2026-11-18 核准的計畫；文件樣板那一條是實作時照模型自己的定義收緊，已回報）：

| 資料 | 沒有工程時 | 為什麼 |
|---|---|---|
| 自主檢查樣板（＋子表） | 所有公司都看得到 | 全域樣板庫，本來就是共用的 |
| 文件樣板 | **系統預設**所有公司都看得到；**公司層級**（不是預設）只有樣板自己的公司看得到 | 照模型的「適用範圍」三種：系統／公司／專案 |
| 會議記錄 | 只有記錄自己的公司看得到 | 沒選工程＝公司內部的會議 |

文件樣板、會議記錄在「沒有工程、自己的公司也空白」時，非 sudo 的人全部看不到（規則 fail-closed）——下面的檢查要是 0 筆。

這一批要 `-u` 的模組（9 個）：construction_supervision_base、construction_quality、construction_template、
construction_meeting_record、construction_daily_log、construction_acceptance、construction_equipment、construction_review、
construction_company_dashboard。**寫後檢查表在 construction_supervision_base、規則在各模型所屬模組**——只升其中幾個會變成
「有規則但沒有寫入面檢查」或反過來，要一起上。沒裝 construction_meeting_record／construction_acceptance 的站，
那兩個模組的規則本來就不存在，不用處理。

上線前先跑 §3 的 (1)(2)(2b)(3)，再跑 **`runbook/s5_precheck.sql`**（本模組目錄裡，全部唯讀）：

```bash
psql -d <DB> -At -F ' | ' -f construction_company_dashboard/runbook/s5_precheck.sql
```

檔內分四段（每段以 `-- [段名]`／`-- [/段名]` 包起來）：
- **(S5-1)** 每個 S5 規則模型一列：上線後非 sudo 的人全部看不到的筆數——**必須全部是 0**。由測試
  `test_s5_precheck_sql_covers_every_rule_model` 在測試庫實跑、鎖住「列＝規則模型的資料表」。
- **(S5-1b)** 規則用的 stored related project_id（週施工排程、機具維護請求）與來源不一致的筆數——**也必須是 0**。
- **(S5-2)** 上線後可見範圍會變小、要先確認是不是預期的：(a) 公司層級的文件樣板各公司幾份、(b) 沒選工程的會議記錄各公司幾筆、
  (c) 自主檢查用到別家公司工程專屬樣板的筆數、(d) 專案層級文件樣板的公司與工程公司不一致的筆數。
  一庫一公司的站 (a)(b) 應該只有一家公司，(c)(d) 應該 0 列；多公司共用的庫（jt）要逐列看。
- **(S5-3)** 參考：上 S5 前別家公司的後台帳號就讀得到的資料，各工程公司的筆數。

(S5-1)(S5-1b) 不是 0 就不准上。dev 2026-11-18 實跑：(S5-1)(S5-1b) 全 0；(S5-2) 只有 (b) 一筆（公司 1 的測試會議）。

## 3d. 公司員工（2026-12-09 分級重整）

使用者定案的分級：**管理員**（千溢工程師，只有它能改程式）／**代操作員**（千溢替客戶操作的人）／**公司員工**（這個站自家公司的人，
監造或營造都算，含老闆、主管、文書）／**現場人員**／**閱覽者**。

- 公司員工＝群組 `construction_supervision_base.group_company_staff`（隱含「工程後台使用者」＋和代操作員同一組的
  「專案使用者」「建品項」）：後台業務資料全部能改，手機有管理權（審核、結案、建工程…）。**不是受限帳號**，不會出現在第 1 節的清單。
  和代操作員的差別只剩：改「已經有單據的工程」的所屬公司（仍限管理員與代操作員）、登入後的首頁預設。
- 缺失單：公司員工兩種（監造／營造）都建得出來，後台從哪個選單進去就建哪一種——「設為公司員工」會把兩個組織旗標都清掉
  （2026-12-10 使用者定）。手機單筆新增沒有選種類的地方，建出來是監造缺失單。
- 指派：使用者表單 → 動作 →「設為公司員工（後台全部能改＋手機能審核）」，限工程管理者。來源可以是前台帳號、後台角色帳號、
  營造廠主管、借代操作員設定的客戶帳號、既有的後台使用者；帶系統設定的帳號與控台讀取帳號會被拒絕。
  **借代操作員設定的營造廠帳號**（主要公司掛在監造公司）要先把「範圍公司」填成自家營造廠再執行。
- 自家公司是營造廠時：範圍公司＝主要公司＝那家營造廠；允許公司＝站上所有公司扣掉本庫主公司，之後新增公司自動補上；
  後台沒選過公司時預設全開。自家公司是監造公司時：主要公司、允許公司不動。
- **換版不會自動轉任何帳號**。拿掉這個群組，帳號回到原本的判定（公司是營造廠＝營造方＝後台唯讀），不會變成不受限。
- 降版到沒有這個群組的版本：這些帳號同樣回到原本的判定（公司是營造廠的變回唯讀），是往「看得少」的方向，不必先處置。
- 別家公司的人（例：監造站上的營造廠老闆、主管）不是公司員工，仍用上面幾節的受限帳號。
- 換版當下的行為變化：所有不受限、帶工程後台使用者的內部帳號，手機上多出審核類的按鈕（原本只有老闆、主管、代操作員、系統管理者）。

## 4. 已知限制

- **兩步驟驗證目前不強制**：使用者 11-11 暫定（`res_users_guard.DASH_REQUIRE_TOTP = False`）；改回 True 即恢復。
- **受限內部帳號的 XML-RPC／JSON-RPC 外部 API 只收 API key**（S2 fix3，使用者 11-11）：營造廠主管、後台角色帳號、控台讀取走
  XML-RPC（`/xmlrpc/2`）、JSON-RPC（`/jsonrpc`）用密碼一律被拒（`res_users_guard._rpc_api_keys_only`，與核心對「開了 TOTP 的帳號」
  同一個機制）；瀏覽器、手機登入照常只要密碼，不要求開兩步驟驗證。要讓這些帳號跑程式（例：控台拉資料）就替它在偏好設定建一把
  API key（dev 的 `console_reader` 本來就是用 API key）。上站前若有人用這類帳號＋密碼跑腳本，換版後會登入失敗——先查、改用 API key。
  **這不是「密碼不能跑程式」**（S2 第三輪審查 red-team F1）：`/web/session/authenticate`、`/web/login` 是互動式登入，
  程式可以用密碼模仿網頁登入取得 session，再打 `/web/dataset/call_kw`，做到網頁上這個帳號能做的一切。
  在不開兩步驟驗證的前提下這是本質限制（互動式登入本來就只要密碼）；完整防護只有恢復兩步驟驗證
  （`DASH_REQUIRE_TOTP`，使用者 11-11 決定先不強制，見上一條）。
- **意見回饋的讀取權（ACL）是升級本模組時建的**（`res_users_guard._dash_sync_feedback_acl`，`data/feedback_acl.xml`）：
  本模組不依賴 construction_helpdesk，所以**之後才裝 construction_helpdesk 的庫，要再 `-u construction_company_dashboard` 一次**，
  監造方角色帳號才讀得到自己的客服單（沒做：入口看得到、建單後列表是空的）。
- 意見回饋是角色帳號「後台唯讀」原則下的寫入例外（使用者 11-11）：前台建單、在自己的單上留言、驗證（問題已解決／仍有問題），
  三個都只限本人的單；ORM／RPC 直接寫照舊全拒（`construction_helpdesk/models/service_ticket.py` `_role_feedback_allowed`）。
- **A 的規則所在模組降版會把洞放回來**：18 條規則分在 construction_payment、construction_contract_change、construction_progress、
  construction_general、construction_supervision_base 的 `security/company_rules.xml`（noupdate＝0）。任一個降版到 S3 之前的版本，
  `-u` 會把它那幾條規則刪掉，公司隔離的洞回來、沒有任何 log（red-team F2）。qd.py 目前不擋這種降版（待使用者決定）；
  控台「下載」、NAS 手動換包不經 qd.py。
- 切換器只選一家公司是**介面慣例，不是安全邊界**：不帶 `allowed_company_ids` 的路徑（RPC、報表下載、排程以該使用者身分跑）
  看的是帳號全部允許公司。要硬隔離，就不要讓一個帳號同屬兩家公司（red-team F8）。
- S3 只做**公司隔離**，不做工程隱私：同公司的人讀得到「只限追蹤者」工程底下的估驗（現況就如此）。
- 工程空白的估驗、變更單（與其明細）只有**建立者**看得到。建立者是 OdooBot 或已封存的人時，只有 sudo／SQL 處理得到
  （dev 的 contract.change.order id=27 就是工程空白的草稿）。有工程的估驗、變更單不能再改成工程空白，變更明細也不能改掛到
  沒有工程的變更單（S3 fix1，非 sudo 一律 UserError；建立者自己也一樣）。
- 工項版本掛在「沒有工程的工項」（私人任務）時規則放行所有人（定案表 #17）；把工項版本改掛到這種工項不會被寫後檢查擋。
- 跟著工程走的 related 欄位（變更單、變更明細、預定進度（明細）、進度報告、即時損益、損益支出的 `company_id`，
  非契約工項明細的 `project_id`）非 sudo 不能直接寫，同屬兩家公司的帳號也一樣（S3 fix2，UserError）；要換請改工程或父單。
- 受限帳號清單是 fail-closed：受限群組 xmlid 不完整時函式直接 UserError（見第 1 節），不會回一份漏人的清單。
- **S4 的規則也在模型所屬模組**（construction_photo、construction_daily_log、construction_equipment、construction_test、
  construction_quality、construction_notification_slip、construction_review，以及 construction_general、construction_supervision_base
  的 `security/company_rules.xml`）：同上一條，任一個降版到 S4 之前的版本，那幾條規則會被刪掉、沒有 log。
- S4 的規則不看紀錄自己的 `company_id`（日誌、工程文件的 company_id 與工程公司不一致的很多），所以那些 related／獨立的
  `company_id` 不在寫後檢查表上、非 sudo 仍寫得了——不影響隔離（規則只看工程），但值可能和工程對不上。
  related 的 `project_id`（日誌、日誌材料／特定項目、人機料明細、預約式缺失／自主檢查、通報單工項）在表上，非 sudo 不能直接寫。
  天氣例外走父單（它的 ORM 建立是壞的，現有資料寫法是 SQL、related 的 project_id 會是空的）。
- 工項（project.task）在寫後檢查表上：非 sudo 改工項的工程之後，要對改完的工項有寫權（例：把工項移到自己沒有寫權的
  「只限追蹤者」專案會被拒；核心原本放行、移過去之後本人就改不了）。工項清空工程（變成私人任務）：被指派的人清得掉，沒被指派的人會被拒（私人任務的核心規則只給被指派的人）。
- **S5 的規則也在模型所屬模組**（construction_quality、construction_template、construction_meeting_record、
  construction_daily_log、construction_acceptance、construction_equipment、construction_review 的 `security/company_rules.xml`）：
  同 S3／S4，任一個降版到 S5 之前的版本，那幾條規則會被刪掉、沒有 log。
- S5「工程空白」的反方向不擋：有寫權的人把全域樣板綁到自己的工程、或把系統預設的文件樣板改成專案層級，別家公司從此看不到它
  （他本來就能直接刪掉那份樣板，屬於既有的寫入權問題，不是公司隔離的洞）。把**別家公司**的系統預設取消預設會被寫後檢查擋。
- **系統預設的文件樣板是所有公司共用的**：任何公司有樣板寫權的人，把自己公司的樣板設成系統預設、順序排在前面，
  別家公司匯出時若沒有自己的專案／公司樣板，就會拿到它（`document.template.get_template_for_report` 第 3 步不分公司、
  照順序取第一份；S5 之前就是這樣，S5 審查 F2 重現過）。只有多家公司共用一個庫才碰得到；一庫一公司的站沒有這個問題。
- 文件樣板的適用公司只能是寫入者目前可以使用的公司（S5 審查 F2，`construction_template` 的 `_check_company_allowed`）：
  勾了系統預設也一樣，不能把樣板掛到別家公司名下、佔走那家公司同類型的系統預設。sudo（模組資料、系統內部流程）不受限。
  複製樣板時，沒有工程的副本歸複製的人目前的公司（S5 審查 F1；原本沿用原樣板的公司，複製別家公司的系統預設會被規則拒絕）。
- 驗收模組原有的「多公司規則」（群組＝Internal User、公司空白放行）照舊留著，和 S5 的全域規則取交集；
  監造方前台老闆的幾條「公司範圍」前台規則實際條件是 1=1，在多公司庫上靠 S5 的全域規則收窄。
- 1b（有單據的工程只有系統管理者／代操作員能改公司）的「單據」S4 起含照片、日誌、工項等；開案時系統自己產生的不算
  （空的資料夾、工程成員名單，2026-11-13 放寬，見 §3b）——資料夾裡有任何一個檔就算。
- **後台角色帳號的下載與匯出（A2，2026-11-27，使用者明說開）**：六個下載入口（批次下載三個選單同一支精靈、竣工打包、
  文件批次下載、照片批次下載）與施工日誌、通報單、自主檢查（兩式）、檢試驗表單上的匯出按鈕。放行分三處，要一起看：
  - `rule_scope.ROLE_DOWNLOAD_TRANSIENT`：六個精靈／預覽頁，**範圍合格的角色帳號**可以建立與修改（只限自己建的；刪除不放）。
    營造廠主管、控台讀取、前台營造帳號照舊拒；其他精靈（含上傳檔案、批次上傳照片、從價格庫匯入工項、開參觀帳號）一律照舊拒。
    **不可以把有 related 或以 sudo 計算的欄位的精靈加進來**（填範圍外的 id 就讀得到別家的資料；測試會掃欄位）。
  - `method_gate.ROLE_DOWNLOAD_METHODS`：精靈上的按鈕、檔案總覽勾選後的下載、五個匯出方法。
  - 匯出方法內的守衛 `document.template.export.mixin._restricted_export_guard`：唯讀帳號只能匯出讀得到的單據、
    樣板類型只准表單上那幾顆按鈕。
  下載內容都是以本人身分取件，不會超出本人讀得到的範圍。以 sudo 讀的只有三樣：樣板（版面；營造廠主管、控台讀取帳號讀不到
  `document.template`，角色帳號 A3 起也只讀得到一部分——這個 sudo 不可以拿掉）、照片的附件內容與大小（照片本身先以本人權限取得；勾選清單先過 `_filtered_access`）、
  日誌清單彙總的提交人姓名（表單上本來就看得到）。
  沒開的：照片與檔案的單筆下載按鈕、驗收紀錄匯出、工程表單的專案樣板匯出、契約附表——這些照舊被方法閘門擋。
- **後台角色帳號的設定類清單（A3，2026-11-27，全部唯讀）**：人員機具設定、檢試驗項目設定、公式範本庫、編號前綴、
  自主檢查類型與項目樣板庫、文件分類、照片分類與標籤、價格庫三張、已開的參觀帳號、樣板設定六張（選單 19 個）。
  誰看得到什麼（`rule_scope.py`；逐筆的期望值在 `tests/test_role_accounts.py` 的 `_a3_fixtures`）：
  - 價格庫（選裝）：**只給老闆、只看自己公司的**；主管選單看得到、清單是空的。
  - 已開的參觀帳號（選裝）：**只給監造方**、照工程範圍；營造方選單看得到、清單是空的
    （一庫一客戶的站，營造方老闆也看不到——這是預設決定，要開要改 `ROLE_SUPERVISION_ONLY_PROJECT_LEVEL`）。
  - 文件樣板：系統預設的＋範圍內工程的專屬樣板；老闆另看自己公司的公司層級樣板，主管不給。
    核心原有的「只看目前公司」規則照舊取且：目前公司是監造公司的營造方帳號看不到自己營造廠的公司層級樣板。
  - 公式範本：全域可用的＋自己公司的；編號前綴、檢試驗公式變數照工程範圍。
  「系統設定」頂層、「檢試驗管理 > 設定」、照片分類的選單原本限工程後台使用者群組，`security/role_menu_groups.xml`
  把角色群組加上去（只加不拿掉）。**之後在這兩個上層底下新增選單時**：角色帳號看不看得到仍由
  `ir_ui_menu.ROLE_MENU_XMLIDS` 決定，沒列進去就看不到；會寫入的入口（開參觀帳號、從價格庫匯入工項）不可以列進去
  （`tests/test_role_settings.py` 會紅）。
  沒開的按鈕：樣板表單的「複製」「在編輯器開啟」「下載預設樣板」、檢試驗項目的「套用公式範本」。
