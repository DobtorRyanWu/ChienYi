/** @odoo-module **/

import { AttendeeCalendarModel } from "@calendar/views/attendee_calendar/attendee_calendar_model";
import { browser } from "@web/core/browser/browser";
import { deserializeDate, deserializeDateTime, serializeDate, serializeDateTime } from "@web/core/l10n/dates";
import { RPCError } from "@web/core/network/rpc";
import { user } from "@web/core/user";
import { patch } from "@web/core/utils/patch";
import { CalendarModel } from "@web/views/calendar/calendar_model";
import { calendarSourcesFor, isSourceRecord, sourceRecordKey } from "./calendar_sources";
import { hasTodoLayer } from "./layer_registry";

/**
 * 「我的待辦」圖層的資料：在日曆自己的紀錄之外，把「自己的待辦」也畫出來。
 *
 * 掛在所有日曆共用的 CalendarModel 上，但只有登記過的模型（layer_registry.js）才會去取待辦；
 * 1.5.0 以前只掛在原生日曆（AttendeeCalendarModel），別張日曆（例如工程行事曆）就沒有。
 *
 * 待辦不是那張日曆的紀錄，所以不走日曆自己的讀取流程：日曆的紀錄照舊載入完之後，
 * 另外向伺服器要這段日期的待辦，組成跟日曆事件同樣形狀的物件放進 data.records。
 * 鍵用 "qytodo_<活動 id>"，不會跟紀錄的數字 id 相撞。
 * 做法比照核心的 hr_homeworking_calendar（它在原生日曆加「工作地點」）。
 */

// 待辦在 data.records 裡的鍵的字首
const TODO_KEY_PREFIX = "qytodo_";
// 瀏覽器記住「要不要顯示待辦」的鍵；沒設過就是顯示
const SHOW_TODOS_STORAGE_KEY = "qy_todo.calendar_show_todos";
const STORED_SHOW = "1";
const STORED_HIDE = "0";
// 年檢視一格一天、只標有沒有事，不畫待辦
const SCALES_WITH_TODOS = ["day", "week", "month"];
// 待辦以「天」為單位，沒有時數；核心用 duration 判斷要不要畫成單行
const TODO_DURATION_HOURS = 24;
// 有填時間的待辦：排在截止日那一天的那個時段，佔這麼長（只是畫出來的高度，待辦本身沒有結束時間）
const TIMED_TODO_MINUTES = 30;
const MINUTES_PER_HOUR = 60;
const TIME_SEPARATOR = ":";
// 待辦沒有「與會者回覆狀態」，給一個不是任何會議狀態的值
const TODO_ATTENDEE_STATUS = "qy_todo";
// 待辦的狀態值（mail.activity.state）：過了截止日
const STATE_OVERDUE = "overdue";
const EMPTY_PANEL = { overdue: [], overdueCount: 0, period: [] };
// 伺服器說「這個帳號不能叫這支方法」時的例外名稱
const ACCESS_ERROR_NAME = "odoo.exceptions.AccessError";
// 行事曆互通（calendar_sources.js）：瀏覽器記住「要不要顯示某個來源」的鍵的字首，後面接來源的模型名；沒設過就是顯示
const SHOW_SOURCE_STORAGE_PREFIX = "qy_todo.calendar_show_source.";
// 來源的標題一律用紀錄的顯示名稱
const SOURCE_TITLE_FIELD = "display_name";
// 來源的紀錄沒有「與會者回覆狀態」，給一個不是任何會議狀態的值（理由同 TODO_ATTENDEE_STATUS）
const SOURCE_ATTENDEE_STATUS = "qy_source";
// 整天的事件，核心用 duration 判斷要不要畫成單行；給一天的時數
const ALL_DAY_DURATION_HOURS = 24;
// 這一次載入「已經有外層會負責加待辦」的記號，暫時放在這次載入的 data 上（見 todoLayerModelPatch）
const LOADING_MARK = "qyTodoLayerLoading";

export function isTodoRecord(record) {
    return Boolean(record && record.qyTodo);
}

/**
 * 清單的筆數（逾期＋畫面這段期間）；清單標題與手機細列上的數字都用這個，才不會兩邊不一樣。
 * 逾期用總數：清單只列最近幾筆（伺服器的 OVERDUE_PANEL_LIMIT），其餘收在「還有 N 筆更早的逾期」
 */
export function todoPanelCount(panel) {
    return panel.overdueCount + panel.period.length;
}

patch(CalendarModel.prototype, {
    /**
     * 這張日曆現在有沒有「我的待辦」圖層：模型有登記，而且這個帳號取得到待辦。
     * 樣板（開關、分隔條、清單、手機細列）都看 qyTodoPanel 是不是 null 來決定顯不顯示
     */
    get qyTodoLayer() {
        return hasTodoLayer(this.meta.resModel) && !this.qyTodoDenied;
    },

    get qyShowTodos() {
        return browser.localStorage.getItem(SHOW_TODOS_STORAGE_KEY) !== STORED_HIDE;
    },

    async qyToggleTodos() {
        browser.localStorage.setItem(SHOW_TODOS_STORAGE_KEY, this.qyShowTodos ? STORED_HIDE : STORED_SHOW);
        await this.load();
    },

    /**
     * 右側欄「我的待辦」清單的資料：逾期的（不限日期）＋畫面這段期間還沒逾期的。
     * 沒有圖層的日曆回 null
     */
    get qyTodoPanel() {
        if (!this.qyTodoLayer) {
            return null;
        }
        return this.data.qyTodoPanel || EMPTY_PANEL;
    },

    /** 手機細列上「我的待辦」旁邊的數字（樣板在 todo_mobile_bar.xml） */
    get qyTodoCount() {
        const panel = this.qyTodoPanel;
        return panel ? todoPanelCount(panel) : 0;
    },

    async qyLoadTodos(data) {
        let result;
        try {
            result = await this.orm.call("mail.activity", "qy_todo_calendar_data", [
                serializeDate(data.range.start),
                serializeDate(data.range.end),
            ]);
        } catch (error) {
            // 這個帳號不能叫這支方法（例如公司儀表板的方法閘門擋後台唯讀帳號）：它就沒有圖層。
            // 接住才不會跳錯誤視窗、整張日曆也不會跟著載入失敗；記下來，之後換月份不再重問。
            // 其他錯誤（斷線、程式錯）不吞，照常往外丟
            if (error instanceof RPCError && error.exceptionName === ACCESS_ERROR_NAME) {
                this.qyTodoDenied = true;
                return;
            }
            throw error;
        }
        const { items, overdue, overdue_count } = result;
        // 清單不受「我的待辦」開關影響（開關只管格子裡畫不畫橫條），年檢視也照樣列。
        // 一併記下現在是日／週／月／年哪一種、看的是哪一天：清單小標要寫出實際範圍（todo_panel.js）
        data.qyTodoPanel = {
            overdue,
            overdueCount: overdue_count,
            period: items.filter((item) => item.state !== STATE_OVERDUE),
            scale: this.meta.scale,
            date: this.meta.date,
            start: data.range.start,
            end: data.range.end,
        };
        if (!this.qyShowTodos || !SCALES_WITH_TODOS.includes(this.meta.scale)) {
            return;
        }
        for (const item of items) {
            const record = this.qyMakeTodoRecord(item);
            data.records[record.id] = record;
        }
    },

    /**
     * 待辦畫在日曆上的起訖。
     * 沒填時間：整天的橫條，從計畫日到截止日。
     * 有填時間（'HH:MM'）：排在截止日那一天的那個時段。時間照畫面的時區直接擺，
     * 使用者填 15:00 就畫在 15:00，不經過伺服器的時區換算
     */
    qyTodoSpan(item) {
        if (!item.time) {
            return {
                isAllDay: true,
                start: deserializeDate(item.start),
                startType: "date",
                end: deserializeDate(item.stop),
                endType: "date",
                duration: TODO_DURATION_HOURS,
                isTimeHidden: true,
            };
        }
        const [hour, minute] = item.time.split(TIME_SEPARATOR).map(Number);
        const start = deserializeDate(item.deadline).set({ hour, minute });
        return {
            isAllDay: false,
            start,
            startType: "datetime",
            end: start.plus({ minutes: TIMED_TODO_MINUTES }),
            endType: "datetime",
            duration: TIMED_TODO_MINUTES / MINUTES_PER_HOUR,
            isTimeHidden: false,
        };
    },

    /** 把伺服器回的一筆待辦，組成跟 CalendarModel.normalizeRecord 同樣形狀的物件 */
    qyMakeTodoRecord(item) {
        return {
            id: `${TODO_KEY_PREFIX}${item.id}`,
            title: item.title,
            ...this.qyTodoSpan(item),
            // 跟自己的會議同一個顏色，再用虛線框區分（樣式在 todo_overlay.scss）
            colorIndex: user.partnerId,
            isHatched: false,
            isStriked: false,
            isMonth: this.meta.scale === "month",
            isSmall: this.env.isSmall,
            // 原生日曆的樣板與樣式會讀這幾個會議才有的欄位，給不會出事的預設值。
            // attendeeStatus 不能給 "accepted"：樣板會把已接受的會議標題加粗，待辦只有「緊急」才加粗
            attendeeStatus: TODO_ATTENDEE_STATUS,
            isAlone: false,
            rawRecord: {
                id: item.id,
                user_can_edit: false, // 原生日曆用它決定能不能拖曳：待辦一律不能拖
                is_highlighted: false,
                recurrency: false,
                partner_ids: [],
            },
            qyTodo: true,
            qyActivityId: item.id,
            qyUrgency: item.urgency,
            qyState: item.state,
            qyTime: item.time || false,
        };
    },

    // ── 行事曆互通：別張行事曆的東西（來源的登記與說明在 calendar_sources.js） ──────────

    /**
     * 這張日曆現在會畫哪些來源：[{ model, label, …登記的設定, shown（開關現在是開還是關） }]。
     * 沒有待辦圖層的日曆、取不到待辦的帳號回空的；這個帳號讀不到的來源不列
     */
    get qySources() {
        if (!this.qyTodoLayer) {
            return [];
        }
        return calendarSourcesFor(this.meta.resModel)
            .filter((source) => !this.qyDeniedSources.has(source.model))
            .map((source) => ({ ...source, shown: this.qySourceShown(source.model) }));
    },

    /** 這個帳號讀不到的來源（模型名）；問過一次記下來，之後換月份不再重問 */
    get qyDeniedSources() {
        if (!this.qyDeniedSourceModels) {
            this.qyDeniedSourceModels = new Set();
        }
        return this.qyDeniedSourceModels;
    },

    qySourceShown(sourceModel) {
        return browser.localStorage.getItem(`${SHOW_SOURCE_STORAGE_PREFIX}${sourceModel}`) !== STORED_HIDE;
    },

    async qyToggleSource(sourceModel) {
        browser.localStorage.setItem(
            `${SHOW_SOURCE_STORAGE_PREFIX}${sourceModel}`,
            this.qySourceShown(sourceModel) ? STORED_HIDE : STORED_SHOW
        );
        await this.load();
    },

    /** 把開著的來源在畫面這段日期的紀錄讀進來，放進 data.records（年檢視不畫，理由同待辦） */
    async qyLoadSources(data) {
        if (!SCALES_WITH_TODOS.includes(this.meta.scale)) {
            return;
        }
        const sources = this.qySources.filter((source) => source.shown);
        const loaded = await Promise.all(sources.map((source) => this.qyReadSource(source, data.range)));
        sources.forEach((source, index) => {
            for (const raw of loaded[index]) {
                const record = this.qyMakeSourceRecord(source, raw);
                data.records[record.id] = record;
            }
        });
    },

    /**
     * 讀一個來源在這段日期的紀錄：標準的 search_read，照看的人自己的權限與紀錄規則。
     * 日期範圍的條件跟核心日曆自己讀紀錄時一樣（CalendarModel.computeRangeDomain）
     */
    async qyReadSource(source, range) {
        const domain = [
            [source.dateStart, "<=", serializeDateTime(range.end)],
            [source.dateStop, ">=", serializeDateTime(range.start)],
            ...(source.domain ? source.domain() : []),
        ];
        const fields = [SOURCE_TITLE_FIELD, source.dateStart, source.dateStop, ...(source.fields || [])];
        if (source.allDay) {
            fields.push(source.allDay);
        }
        try {
            return await this.orm.searchRead(source.model, domain, fields);
        } catch (error) {
            // 這個帳號讀不到來源的模型：這個來源就不顯示（開關也不出現）。
            // 接住才不會跳錯誤視窗、整張日曆也不會跟著載入失敗；其他錯誤（斷線、程式錯）不吞
            if (error instanceof RPCError && error.exceptionName === ACCESS_ERROR_NAME) {
                this.qyDeniedSources.add(source.model);
                return [];
            }
            throw error;
        }
    },

    /**
     * 把來源的一筆紀錄，組成跟 CalendarModel.normalizeRecord 同樣形狀的物件。
     * 起訖、整天、要不要寫時間的算法都照核心的 normalizeRecord，
     * 同一筆在自己那張行事曆和這張行事曆上才會落在同樣的格子
     */
    qyMakeSourceRecord(source, raw) {
        const isAllDay = Boolean(source.allDay && raw[source.allDay]);
        const parse = isAllDay ? deserializeDate : deserializeDateTime;
        let start = parse(raw[source.dateStart]);
        let end = parse(raw[source.dateStop]);
        if (isAllDay) {
            start = start.startOf("day");
            end = end.startOf("day");
        }
        const showTime = !isAllDay && start.day === end.day;
        return {
            id: sourceRecordKey(source.model, raw.id),
            title: raw[SOURCE_TITLE_FIELD],
            isAllDay,
            start,
            startType: "datetime",
            end,
            endType: "datetime",
            duration: isAllDay ? ALL_DAY_DURATION_HOURS : end.diff(start, "hours").hours,
            colorIndex: source.color ? source.color(raw) : false,
            isHatched: false,
            isStriked: Boolean(source.isStriked && source.isStriked(raw)),
            isTimeHidden: this.meta.isTimeHidden || !showTime,
            isMonth: this.meta.scale === "month",
            isSmall: this.env.isSmall,
            // 原生日曆的樣板與樣式會讀這幾個會議才有的欄位，給不會出事的預設值（同 qyMakeTodoRecord）
            attendeeStatus: SOURCE_ATTENDEE_STATUS,
            isAlone: false,
            rawRecord: {
                id: raw.id,
                user_can_edit: false, // 原生日曆用它決定能不能拖曳：別張行事曆的東西一律不能拖
                is_highlighted: false,
                recurrency: false,
                partner_ids: [],
            },
            qySourceModel: source.model,
            qySourceId: raw.id,
            qySourceIcon: source.icon || false,
        };
    },
});

/**
 * 要包在「最外層」的兩個方法。除了掛在共用的 CalendarModel，
 * 子類別自己覆寫了這兩個方法的（原生日曆的 AttendeeCalendarModel）也要再掛一次，
 * 不然子類別那一層會先跑、或把這裡蓋掉：
 *
 * - updateData：日曆自己的紀錄「都處理完」之後才加待辦（和別張行事曆的東西，見 calendar_sources.js）。原生日曆在核心載完紀錄後還會
 *   「依與會者把會議拆開」，那段會讀每一筆的與會者，待辦太早放進去會出錯。
 *   一次載入會經過好幾層補丁，只有最外層那一層負責加待辦，用這次載入的 data 上的記號認；
 *   記號放在 data 上而不是模型上：兩次載入可能同時進行，各有各的 data。
 * - updateRecord：拖曳、拉長會走到這裡。待辦與別張行事曆的東西本來就設成不能拖，這裡再擋一次，
 *   絕不拿它們的鍵去寫日曆的模型。
 *
 * 每次呼叫回一份新的物件：同一個物件不能拿去補兩個類別（super 會指錯）。
 */
function todoLayerModelPatch() {
    return {
        /** @override */
        async updateData(data) {
            const outermost = !data[LOADING_MARK];
            data[LOADING_MARK] = true;
            await super.updateData(...arguments);
            if (!outermost) {
                return;
            }
            delete data[LOADING_MARK];
            if (this.qyTodoLayer) {
                await this.qyLoadTodos(data);
                // 待辦讀完才讀來源：取不到待辦的帳號（qyTodoDenied）沒有圖層，就不去讀別張行事曆的東西
                await this.qyLoadSources(data);
            }
        },

        /** @override */
        async updateRecord(record) {
            const current = this.records[record.id];
            if (isTodoRecord(current) || isSourceRecord(current)) {
                return this.notify();
            }
            return super.updateRecord(...arguments);
        },
    };
}

/**
 * 別的模組要在自己的日曆開圖層、而那張日曆的模型類別自己覆寫了 updateData 或 updateRecord 時，
 * 對那個類別呼叫一次（沒覆寫的不用，共用的 CalendarModel 已經掛了）。
 */
export function applyTodoLayerToModel(ModelClass) {
    patch(ModelClass.prototype, todoLayerModelPatch());
}

applyTodoLayerToModel(CalendarModel);
applyTodoLayerToModel(AttendeeCalendarModel);
