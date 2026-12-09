/** @odoo-module **/

import { BOARD_DAY } from "../board_switch/board_switch";
import { WeekBoardController } from "../week_board/week_board_controller";

// 例：2026/12/02（週三）；星期幾的字跟著使用者的語言
const DAY_LABEL_FORMAT = "yyyy/MM/dd（ccc）";

/**
 * 天看板＝週看板只看一天：欄只有「等待排程」和那一天，上方換成選日期。
 * 那一天的會議與工時負荷沿用週看板讀的那一份（同一週），所以欄頭照樣列當天的會議。
 */
export class DayBoardController extends WeekBoardController {
    static template = "qy_todo.DayBoardView";

    /** @override */
    get qyBoard() {
        return BOARD_DAY;
    }

    get dayLabel() {
        return this.env.searchModel.day.toFormat(DAY_LABEL_FORMAT);
    }

    get isToday() {
        return this.env.searchModel.isToday;
    }

    shiftDay(delta) {
        this.env.searchModel.shiftDay(delta);
    }

    goToToday() {
        this.env.searchModel.goToToday();
    }
}
