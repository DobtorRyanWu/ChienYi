# 工程監造系統 - Portal 入口

> Construction Supervision System - Portal Extension

## 模組資訊

| 項目 | 內容 |
|------|------|
| **技術名稱** | `construction_portal` |
| **版本** | 18.0.1.0.0 |
| **分類** | Construction/Portal |
| **授權** | LGPL-3 |
| **依賴** | `portal`, `construction_supervision_base`, `construction_quality`, `construction_photo` |

## 功能說明

此模組提供 Portal 用戶（承包廠商聯絡人）的前台操作功能，讓承包廠商可以透過網頁介面參與工程管理。

### 主要功能

1. **工程案件瀏覽**
   - 查看關聯的工程案件列表
   - 工程案件詳情與統計資訊
   - 自動篩選承包廠商關聯的工程

2. **自主檢查管理**
   - 新增自主檢查表
   - 查看歷史檢查記錄
   - 選擇檢查類型自動帶入項目

3. **缺失改善提交**
   - 查看待處理缺失清單
   - 填寫改善說明
   - 追蹤改善進度

4. **照片上傳**
   - 上傳工程照片
   - 照片分類與說明
   - 照片瀏覽與下載

## 操作說明

### 1. 設定承包廠商 Portal 用戶

1. 進入「聯絡人」應用程式
2. 找到承包廠商的聯絡人
3. 點擊「動作」→「授予 Portal 存取權」
4. 確認該聯絡人的公司已設定為承包廠商

### 2. 關聯工程案件

1. 進入工程案件
2. 在「承包廠商」欄位加入廠商公司
3. Portal 用戶即可看到該工程

### 3. Portal 用戶操作

Portal 用戶登入後，在「我的帳號」頁面可以：

#### 查看工程案件
- 路徑：`/my/construction`
- 顯示所有關聯的工程案件
- 點擊查看詳情

#### 新增自主檢查
- 路徑：`/my/construction/{id}/inspection/new`
- 選擇檢查類型
- 填寫檢查日期與地點
- 提交後自動通知監造人員

#### 提交缺失改善
- 路徑：`/my/construction/defect/{id}`
- 查看缺失詳情與照片
- 填寫改善說明
- 提交後自動發送通知

#### 上傳照片
- 路徑：`/my/construction/{id}/photo/upload`
- 選擇照片檔案
- 填寫拍攝日期與說明
- 支援 JPG、PNG、GIF 格式

## Portal 路由

| 路徑 | 說明 |
|------|------|
| `/my/construction` | 工程案件列表 |
| `/my/construction/{id}` | 工程案件詳情 |
| `/my/construction/{id}/inspections` | 自主檢查列表 |
| `/my/construction/{id}/inspection/new` | 新增自主檢查 |
| `/my/construction/inspection/{id}` | 自主檢查詳情 |
| `/my/construction/{id}/defects` | 缺失列表 |
| `/my/construction/defect/{id}` | 缺失詳情/改善 |
| `/my/construction/{id}/photos` | 照片列表 |
| `/my/construction/{id}/photo/upload` | 上傳照片 |
| `/my/construction/photo/{id}` | 照片詳情 |

## 技術說明

### 模型擴展

| 模型 | 擴展內容 |
|------|----------|
| `supervision.project` | 繼承 `portal.mixin`，新增 Portal 統計欄位 |
| `general.self.inspection` | 繼承 `portal.mixin`，新增 Portal 建立者欄位 |
| `supervision.photo` | 繼承 `portal.mixin`，新增 Portal 上傳者欄位 |

### 新增欄位

**supervision.project**
- `inspection_count` - 自主檢查數（計算欄位）
- `defect_count` - 缺失數（計算欄位）
- `open_defect_count` - 待處理缺失數（計算欄位）
- `photo_count` - 照片數（計算欄位）

**general.self.inspection**
- `portal_creator_id` - Portal 填表人
- `is_portal_created` - 是否 Portal 建立

**supervision.photo**
- `portal_uploader_id` - Portal 上傳者
- `is_portal_uploaded` - 是否 Portal 上傳

### 存取規則

Portal 用戶的存取權限：

- **讀取**：可查看其公司為承包廠商的工程案件及相關資料
- **寫入**：透過專用方法（`create_from_portal`、`portal_submit_improvement`）進行操作
- **建立/刪除**：不允許直接建立或刪除記錄

### 皮膚（主選單「外觀」，2.50.0）

- 頁面只有一份。每個帳號選的那一款記在 `construction.portal.skin`，伺服器寫成 `<html data-skin="代號">`；沒選過就沒有這個屬性＝原版。
- 樣式都在 `static/src/css/skins/`，每一條都要從 `html[data-skin` 開始（測試會查）：
  `skin_picker.css` 選單與小預覽圖、`skin_icons.css` 線條圖示、`skin_base.css` 各款共用、其餘一款一支（鈦銀藍和卡片藍同一支）。
- **改前台模板時**：顏色用 `--wb-` 變數，不要寫死；放在主色、藍、紅、綠底上的字用 `--wb-on-brand`；當圖示用的表情符號加 `data-ic="代號"`。
  新元件要在原版以外的五款、亮色與深色都看一次。
- **夾在句子裡的表情符號**（例：`📍 地點`）不能直接包 `<span data-ic>`，原版會多一層 span、後面的字位移不到一像素。寫法固定：
  父元素加 `data-ic-lead="代號|符號"`，裡面寫 `<span t-if="cy_skin" data-ic="代號" data-ic-w="1">符號</span><t t-else="">符號</t>`。
  `cy_skin` 是前台樣板變數（`models/ir_qweb.py`，用到才查）；當場切換皮膚時由 `portal_v10.js` 的 `leadIcons` 包上或拆掉。測試會查這個寫法。
- 原版專用的修正一律寫成 `html:not([data-skin]) …`（例：頂列的深淺色鈕、「本週進度」窄螢幕），皮膚那邊不受影響。
- **提示條（「已儲存」「儲存失敗」「匯入結果」）**直接放在內容區最外層、用行內樣式寫淡色底時，固定寫成
  `background: rgba(var(--wb-…-rgb), 透明度)`（冒號後一個空格）：玻璃款的底是天空、比白卡片暗，靠這個字串找到它、
  替它墊一層半透明白（`skin_glass.css`），不然紅字綠字的對比不到 4.5。測試會查這個寫法。
- **皮膚只套在逐頁驗過的網址**（`models/portal_skin.py` 的 `skin_applies_to`、`_page_in_scope`）：
  - 套：`/construction` 底下全部（別的模組掛在這底下的手機頁也算），加上 `/my/account`、`/my/security`，
    以及手機帳號的 `/my`、`/my/home`（工程列表）。
  - 不套、維持原版：別的前台網頁（專案模組的 `/my/tasks`、文件模組的 `/my/documents`、登入頁、`/construction` 以外的錯誤頁）、
    參觀帳號的專用頁（`/construction/visit…`，沒有主選單、換不回來）、開場動畫預覽（`/construction/splash-preview`）、
    其他內部帳號的 `/my`（Odoo 原生的卡片牆）。
  - 要多套一頁：加進清單，並把那一頁五款的亮色、深色都看過。
- 伺服器另外在皮膚管得到、而且是 GET 來的頁寫 `<html data-skin-scope="1">`（不管選了沒；`_page_refetchable`）。
  **樣式不可以用它**（原版的頁也有）；它只給 `portal_v10.js` 的 `keepSkinInStep` 用：換了皮膚之後按「上一頁」，
  瀏覽器拿出來的是暫存的舊畫面，發現皮膚跟目前選的不一樣就自己用 GET 重新抓一次（只抓一次，不會一直重載）。
  那一頁上有還沒送出的內容（打到一半的字、改過的選項、選好的檔、上傳頁待上傳的照片，或在表單裡按過按鈕——
  有／無、缺失類型這類按鈕是寫進隱藏欄位，逐欄比不出來，另外用 `touchedForm` 記）就不重新抓（`hasUnsentInput`，2026-12-25）：
  重新抓會把它們清掉，寧可那一頁先停在切換前那一款，下一次正常載入就會跟上。
  「目前選的」記在瀏覽器的 localStorage（`cy_skin_now`），所以在別的分頁換的也認得。
  表單送出後直接畫出來的頁（POST，例：改密碼失敗）沒有這個記號：重新抓會變成別的頁、或洗掉剛填的內容。
- 換皮膚的存檔請求帶 `keepalive`：點完馬上換頁也存得到。
- **深色偏好在 `<head>` 就套上**（`views/portal_skin_templates.xml` 的 `cy_theme_early`，只放在手機前台這一帶的網址）：
  等 `portal_v10.js` 啟動才套的話，瀏覽器已經先畫出一格亮色，深色模式每次換頁都會閃一下。有皮膚的頁馬上套；
  原版只有手機外殼（`.cy-v10-app`）的頁有深色，所以外殼一出現才套。那段程式裡不可以寫小於、大於、`&`（XML 會轉掉）。
- 帳號、連線及保安、工程列表、定位這幾頁用的是 Odoo 原生的版面（沒有 `.cy-v10-app`）：皮膚只換顏色、圓角、可點範圍，
  寫在 `skin_base.css` 最後一段（`#wrapwrap:not(:has(.cy-v10-app))`）。**有皮膚時這幾頁會跟著深色偏好**
  （`portal_v10.js` 開頭那段）；原版這幾頁本來就沒有深色，維持不套。
- Odoo 自己跳出來的視窗（資訊安全控制、兩步驟驗證的精靈、錯誤訊息，class 是 `.o_dialog`）在每一款、亮色深色都維持
  核心的白底深字：裡面的內容是核心寫死的顏色，只換底色會變成深底配深字。
- **太舊的瀏覽器一律是原版**：五款皮膚的樣式用到 `:has()`（iOS 15.4、Chrome 105 以後才認得），不認得的瀏覽器只會套到一半。
  `<head>` 那段程式（`cy_theme_early`）在畫面出來之前把 `data-skin` 拿掉；`portal_v10.js` 的 `skinsSupported` 是同一個判斷，
  主選單「外觀」在這種瀏覽器上收起六張預覽、只寫一句說明。帳號裡存的那一款不動（換新一點的手機登入還是那一款）。
  皮膚樣式用了更新的寫法（比 `:has()` 還新）時：要嘛包 `@supports`、要嘛把這個判斷一起改。
- **玻璃款的天空是固定不動的一層**（`.cy-v10-app::before`），內容在它上面捲，所以每一段字都可能停在天空最深（亮色）或
  最亮（深色）的位置。字色、卡片、陰影是照那個最不利的位置配的（`skin_glass.css` 檔頭寫了當時量到的顏色）。
  整頁長圖只有第一個畫面畫得到天空，下面的字會變成對著單色底量、結果偏樂觀。動到天空、卡片、陰影或文字色時要這樣重量：
  先把內容藏起來截圖，取內容區最深／最亮的顏色；再用一條樣式把 `.cy-v10-app::before` 換成那個單色、`::after` 關掉，逐頁量字的對比。
  （2026-12-24 的工具在 `.claude/scratch/20261223-portal-skins/tools/`：`sky_worst.py`，其他檢查加 `SKY_WORST=1`。）
- **程式組出來的按鈕與欄位**（選了檢查類型、選了照片、按了筆之後才出現；`portal_v10.js` 把尺寸寫死在 `style` 裡）：
  皮膚靠 `style` 裡的那幾個字（`min-height: 40px`、`min-height: 42px`、`inline-flex`）或 class（`.measure-val`、`.measure-del`、
  `.measure-add`、`.batch-photo-remove`）對上去，把可以點的範圍撐到 44px，寫在 `skin_base.css`「操作之後才長出來的東西」那一段。
  改那段程式的寫法要一起改樣式（測試會查兩邊對不對得上）。
- **欄位的字級至少 16px**：iPhone 點進小於 16px 的欄位會把整頁放大，而且不會自己縮回來。字級寫死在標籤上的，
  `skin_base.css` 有一條統一撐到 16px；用 class 設字級的新欄位要自己確認。
- 水位頁的樣式在 `water_level_core`；皮膚在 `skin_base.css`「水位監測」那一段補可以點的範圍與欄位字級。那個模組加新按鈕時要一起看。
  狀態色（正常、三級～一級、低水位、離線）是標籤的底，上面的字皮膚統一用 `--wb-on-brand`；配起來不到 4.5 的由皮膚另外給顏色。
  「那個時段沒有讀值」的淡灰例外：維持淡灰，字改用 `--wb-t1`。那個模組加新的狀態色時，測試會把每個底色配字算一次。
- **新畫面要連「點開之後」一起看**：收合的區塊、按了才出現的表單、程式組出來的列，一打開的畫面上看不到，逐頁截圖也拍不到。
- 公告模組（`construction_release`）在**每一個前台頁**掛兩樣東西，平常資料庫裡沒有、逐頁檢查看不到，改皮膚時要真的建資料看：
  維護預告橫幅（`.cy-maint-banner`，在 `<main>` 前面、不定位）與「系統更新公告」跳窗（`#cyReleaseAnnouncement`，在 `<main>` 後面）。
  兩個都不在 `.cy-v10-app` 裡，所以 `.cy-v10-app` 開頭的規則對不到；跳窗的按鈕在 `skin_base.css` 另外寫了一段。
- 玻璃款固定的天空排在「所有內容後面」（負的 `z-index`）。`.cy-v10-app` 不可以自己另開一層（`isolation`、`z-index`、`transform`、`filter`…），
  外層 `#wrapwrap`、`main` 在這一款不可以有底色——不然天空會把維護預告橫幅整條蓋住，或被外層的底色蓋住。
- **手機橫放（畫面只有三百多 px 高）也要量**：固定在上面、下面的東西會互相疊到。2026-12-24 用 844×390 量到兩件，皮膚各補一條：
  切換工程的選單開著時頂列排到底部導覽上面（不然選單下緣被導覽蓋住）；照片地圖在畫面很矮時圓鈕改橫排、圖例鈕往左讓出圓鈕、
  圖例內容橫排（`@media (max-height: 480px)`）。原版在橫放時這兩件也有（選單被蓋 18px、圖例鈕點不到），原版不動。
  再矮到 320（iPhone SE 第一代橫放）地圖只剩 60px 高，縮放鈕和圖例內容還是會被資訊欄擋到，原版也一樣，沒有再處理。
- 收掉某一款：`models/portal_skin.py` 的 `SKINS` 拿掉那一列，選過它的人自動回到原版。

## 安全性

- 所有 Portal 操作都經過權限驗證
- 使用 `sudo()` 執行需要較高權限的操作
- 記錄 Portal 用戶的操作軌跡
- CSRF 保護已啟用

## 注意事項

1. **Portal 用戶設定**
   - 確保聯絡人已正確關聯到公司
   - 公司必須在工程案件的承包廠商欄位中

2. **工程案件狀態**
   - 草稿、已終止狀態的工程不會顯示
   - Portal 用戶只能查看進行中的工程

3. **照片上傳**
   - 建議圖片大小不超過 10MB
   - 系統自動記錄上傳來源為「其他」

## 版本歷程

### 18.0.1.0.0
- 初始版本
- 工程案件 Portal 存取
- 自主檢查填寫功能
- 缺失改善提交功能
- 照片上傳功能
