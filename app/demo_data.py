"""演示用口令表载荷。

RISK_PAYLOAD         —— 初始生效的 1 号表：SC1 存在合法露景排法，SC2 已被窗口锁死为暗场。
SAFE_PAYLOAD         —— 收紧 SC1 四个窗口后的修订：所有合法排法均暗场。
INFEASIBLE_PAYLOAD   —— 自相矛盾的修订（最早秒 > 最晚秒），应被退回、不替换原表。
SHARED_LIGHT_PAYLOAD —— 5 次换景共用同一条熄灯 LO 与亮灯 ON：
                        SC1/SC2 开工过早可行（共用一次 LO 推算取见证），
                        SC4 收工过晚可行（共用一次 ON 推算取见证），
                        SC5 两分支都可行（按口径取开工过早反例），SC3 全暗。
"""

from __future__ import annotations

RISK_PAYLOAD: dict = {
    "title": "木偶戏《夜林奇遇》口令表 · 1号（演示：换景一存在露景排法）",
    "cues": [
        {"code": "OPEN",  "name": "幕启",        "earliest": 0,   "latest": 10},
        {"code": "PUPPET", "name": "木偶登场",   "earliest": 20,  "latest": 40},
        {"code": "S1",    "name": "换景一·开工",  "earliest": 60,  "latest": 90},
        {"code": "LO1",   "name": "换景一·熄灯",  "earliest": 80,  "latest": 100},
        {"code": "LF1",   "name": "换景一·收工",  "earliest": 100, "latest": 130},
        {"code": "ON1",   "name": "换景一·亮灯",  "earliest": 120, "latest": 140},
        {"code": "S2",    "name": "换景二·开工",  "earliest": 196, "latest": 205},
        {"code": "LO2",   "name": "换景二·熄灯",  "earliest": 180, "latest": 195},
        {"code": "LF2",   "name": "换景二·收工",  "earliest": 215, "latest": 220},
        {"code": "ON2",   "name": "换景二·亮灯",  "earliest": 221, "latest": 235},
        {"code": "EXIT",  "name": "散场",         "earliest": 300, "latest": 320},
    ],
    "constraints": [
        {"before": "PUPPET", "after": "S1", "min_interval": 30},
        {"before": "LF1", "after": "S2", "min_interval": 40},
        {"before": "ON1", "after": "EXIT", "min_interval": 120},
    ],
    "scene_changes": [
        {
            "code": "SC1",
            "name": "换景一：台口森林布景",
            "start": "S1", "finish": "LF1",
            "lights_out": "LO1", "lights_on": "ON1",
        },
        {
            "code": "SC2",
            "name": "换景二：木偶台",
            "start": "S2", "finish": "LF2",
            "lights_out": "LO2", "lights_on": "ON2",
        },
    ],
}

SAFE_PAYLOAD: dict = {
    "title": "木偶戏《夜林奇遇》口令表 · 修订2号（收紧换景一窗口，全排法暗场）",
    "cues": [
        {"code": "OPEN",  "name": "幕启",        "earliest": 0,   "latest": 10},
        {"code": "PUPPET", "name": "木偶登场",   "earliest": 20,  "latest": 40},
        # 保证 S1 >= LO1：开工最早 80 >= 熄灯最晚 80（同秒对齐允许）
        {"code": "S1",    "name": "换景一·开工",  "earliest": 80,  "latest": 95},
        {"code": "LO1",   "name": "换景一·熄灯",  "earliest": 70,  "latest": 80},
        # 保证 LF1 <= ON1：收工最晚 115 <= 亮灯最早 115（同秒对齐允许）
        {"code": "LF1",   "name": "换景一·收工",  "earliest": 100, "latest": 115},
        {"code": "ON1",   "name": "换景一·亮灯",  "earliest": 115, "latest": 130},
        {"code": "S2",    "name": "换景二·开工",  "earliest": 196, "latest": 205},
        {"code": "LO2",   "name": "换景二·熄灯",  "earliest": 180, "latest": 195},
        {"code": "LF2",   "name": "换景二·收工",  "earliest": 215, "latest": 220},
        {"code": "ON2",   "name": "换景二·亮灯",  "earliest": 221, "latest": 235},
        {"code": "EXIT",  "name": "散场",         "earliest": 300, "latest": 320},
    ],
    "constraints": [
        {"before": "PUPPET", "after": "S1", "min_interval": 30},
        {"before": "LF1", "after": "S2", "min_interval": 40},
        {"before": "ON1", "after": "EXIT", "min_interval": 120},
    ],
    "scene_changes": [
        {
            "code": "SC1",
            "name": "换景一：台口森林布景",
            "start": "S1", "finish": "LF1",
            "lights_out": "LO1", "lights_on": "ON1",
        },
        {
            "code": "SC2",
            "name": "换景二：木偶台",
            "start": "S2", "finish": "LF2",
            "lights_out": "LO2", "lights_on": "ON2",
        },
    ],
}

INFEASIBLE_PAYLOAD: dict = {
    "title": "木偶戏口令表 · 无解修订（最早秒晚于最晚秒，应被退回）",
    "cues": [
        {"code": "BAD", "name": "矛盾口令", "earliest": 100, "latest": 10},
        {"code": "KEEP", "name": "正常口令", "earliest": 0, "latest": 50},
    ],
    "constraints": [],
    "scene_changes": [],
}

SHARED_LIGHT_PAYLOAD: dict = {
    "title": "木偶戏《夜林奇遇》口令表 · 共用灯令演示（5 次换景共用一条熄灯 LO 与一条亮灯 ON）",
    "cues": [
        {"code": "OPEN", "name": "幕启", "earliest": 0, "latest": 10},
        {"code": "PUPPET", "name": "木偶登场", "earliest": 20, "latest": 40},
        {"code": "S1", "name": "SC1·开工", "earliest": 55, "latest": 80},
        {"code": "F1", "name": "SC1·收工", "earliest": 85, "latest": 115},
        {"code": "S2", "name": "SC2·开工", "earliest": 88, "latest": 105},
        {"code": "F2", "name": "SC2·收工", "earliest": 120, "latest": 150},
        {"code": "S3", "name": "SC3·开工", "earliest": 110, "latest": 135},
        {"code": "F3", "name": "SC3·收工", "earliest": 150, "latest": 175},
        {"code": "S4", "name": "SC4·开工", "earliest": 160, "latest": 185},
        {"code": "F4", "name": "SC4·收工", "earliest": 195, "latest": 230},
        {"code": "S5", "name": "SC5·开工", "earliest": 40, "latest": 70},
        {"code": "F5", "name": "SC5·收工", "earliest": 210, "latest": 245},
        {"code": "LO", "name": "统一熄灯（五次换景共用）", "earliest": 80, "latest": 100},
        {"code": "ON", "name": "统一亮灯（五次换景共用）", "earliest": 190, "latest": 215},
        {"code": "EXIT", "name": "散场", "earliest": 250, "latest": 270},
    ],
    "constraints": [
        {"before": "PUPPET", "after": "S1", "min_interval": 10},
        {"before": "F1", "after": "S2", "min_interval": 0},
        {"before": "F2", "after": "S3", "min_interval": 5},
        {"before": "F3", "after": "S4", "min_interval": 5},
        {"before": "ON", "after": "EXIT", "min_interval": 20},
    ],
    "scene_changes": [
        {
            "code": "SC1",
            "name": "换景一：森林入口（与其余景共用 LO/ON）",
            "start": "S1", "finish": "F1",
            "lights_out": "LO", "lights_on": "ON",
        },
        {
            "code": "SC2",
            "name": "换景二：林间小径（与其余景共用 LO/ON）",
            "start": "S2", "finish": "F2",
            "lights_out": "LO", "lights_on": "ON",
        },
        {
            "code": "SC3",
            "name": "换景三：木偶台（窗口锁死暗场）",
            "start": "S3", "finish": "F3",
            "lights_out": "LO", "lights_on": "ON",
        },
        {
            "code": "SC4",
            "name": "换景四：山崖（收工可能晚于共用亮灯）",
            "start": "S4", "finish": "F4",
            "lights_out": "LO", "lights_on": "ON",
        },
        {
            "code": "SC5",
            "name": "换景五：终场布景（开工过早与收工过晚都可能，取开工反例）",
            "start": "S5", "finish": "F5",
            "lights_out": "LO", "lights_on": "ON",
        },
    ],
}
