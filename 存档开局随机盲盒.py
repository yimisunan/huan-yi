# -*- coding: utf-8 -*-
"""
存档开局随机盲盒（P2 自包含存档版 · 10 幕池）

职责：
  - 为空白新档随机抽取或按指定 ID 写入一条合规「序幕锚点」，经 save_store 与 RoundStore 原子落盘
    存档/save_state.json、存档/memory_store.json、存档/近期演播.json 与单向渲染视图及 data.json
  - 按房间级 present_actors 精确隔离 known_by，杜绝同栋楼门外目击泄密
  - 绝不覆盖已有进度档（如需重开，请运行 存档清理器.py 或在网页端「档案室」操作）

使用：在项目根目录运行
  python3 存档开局随机盲盒.py --list
  python3 存档开局随机盲盒.py --scenario nianwei_rain_studio
  python3 存档开局随机盲盒.py --reroll
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sys
import uuid

try:
    BASE_DIR = Path(__file__).resolve().parent
except NameError:
    BASE_DIR = Path(os.getcwd()).resolve()

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# =============================================================================
# 10 幕序幕剧本池（8 幕精修去套词 + 2 幕校外画室/顶层办公室主场）
# 每条自洽：weekday / time / presence / present_actors / sub_location / privacy 全线对齐法典
# =============================================================================
SCENARIOS = [
    {
        "id": "zhiyun_friday_study",
        "title": "周五深夜 · 主宅书房 · 母亲",
        "heroine": "沈知韫",
        "summary": "十一点的书房冷气偏低，桌案堆着深圳对账红签简报，她在暖灯下卸了鞋松着脚踝。",
        "sub_location": "主宅二楼书房",
        "privacy": "semi_open",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "晚间在家休息"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周五夜里十一点，你端着温水推开二楼书房门，凉丝丝的空调风混着一缕极勾人的冷调幽兰香立刻扑进鼻息。"
            "暖黄台灯斜打在红签简报上，沈知韫身上那件淡紫细肩带缎面居家上衣被成熟丰腴的胸线撑出紧致柔滑的弧度，薄纱开衫随着翻页滑下半寸，露出一截细腻雪白的肩头与锁骨；"
            "你的视线顺着宽大实木桌下扫过去，正好撞见她卸了半只露趾拖鞋的纤细脚踝与白皙足背在灯影里轻轻晃动，米白交叉带斜垂在圆润脚趾边将落未落。你握着温热杯壁停在门边，目光一时竟有些挪不开。"
        ),
    },
    {
        "id": "nianwei_saturday_studio",
        "title": "周六凌晨 · 主宅北窗 · 姐姐",
        "heroine": "徐念薇",
        "summary": "凌晨一点的二楼北窗下，她在冷白落地灯前整理未收妥的速写本与炭灰画稿。",
        "sub_location": "主宅二楼北窗门廊",
        "privacy": "thin_wall",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周六凌晨一点，你轻手轻脚走过二楼北窗门廊，窗缝漏进的夜风裹着松节油和清冽皂香拂过脸颊。"
            "冷白落地灯罩在高脚凳旁，徐念薇穿着浅蓝方领抽绳居家裙，蝴蝶结高扎半马尾长发散下几缕碎发贴在冷白修长的后颈与锁骨边，领口随着她低头翻画稿微微垂开，衬得纤细腰身和交叠在凳沿下的冷白修长小腿格外惹眼；"
            "她那双白皙纤柔的玉手正压着速写本边角，细瘦腕骨在灯光下透出温润光泽。你停在门廊边，被平日里总是清冷难近的姐姐这副夜半慵懒模样勾得心头微微一动。"
        ),
    },
    {
        "id": "wanqing_apartment_night",
        "title": "周中夜 · 顶层公寓 · 嫂子",
        "heroine": "苏婉青",
        "summary": "周三夜九点的顶层公寓安静空旷，刚沐浴完的她独守沙发，茶几温水渐凉。",
        "sub_location": "公寓客厅沙发",
        "privacy": "semi_open",
        "present_actors": ["苏婉青"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("市中心顶层公寓", "到访"),
        },
        "l1_body": (
            "玄关门在你身后轻轻合上，周三夜里九点的顶层公寓安静得只剩空调低鸣，刚沐浴过的暖甜沐浴露香气夹着温润水汽迎面漫过来。"
            "苏婉青独自蜷在米白沙发外侧，浅黄碎花吊带睡裙的细肩带在她雪白圆润的肩头勒出柔嫩弧度，胸前蕾丝抽褶被极其饱满的 36D 曲线撑得紧绷，微微一俯身，领口便松开一道令人眼热的雪白深沟，柔软裙摆下露出一双白皙匀称的小腿；"
            "茶几上温水渐凉，杂志边压着一张折好的手写采买便签。你站在半步外，迎面撞上这幅毫无防备的居家艳色，呼吸不自觉沉了几分。"
        ),
    },
    {
        "id": "wanqing_friday_visit",
        "title": "周五傍晚 · 主宅请安 · 嫂子",
        "heroine": "苏婉青",
        "summary": "周五请安窗傍晚五点，她拎着点心礼袋立在主宅玄关，开衫微松、面带几分拘谨。",
        "sub_location": "主宅玄关侧厅",
        "privacy": "thin_wall",
        "present_actors": ["苏婉青"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室"),
            "苏婉青": ("徐家主宅", "周五请安窗"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周五傍晚五点，你刚从楼梯转角步下，院门外晚风顺着玄关卷进一缕暖甜淡香水气味，正好和站在侧厅边几前的苏婉青打了个照面。"
            "她刚把沉甸甸的点心礼袋搁上台面，一身浅黄细肩带蕾丝抽褶短裙外搭宽松白镂空开衫，弯腰落袋的刹那，开衫领口顺着肩线滑开半寸，蕾丝抽褶下 36D 的丰盈起伏与被裙腰勒出的纤细软腰、圆润臀线勾勒得淋漓尽致，雪白锁骨先泛起一层惹人怜爱的薄红；"
            "你脚步下意识放慢，居高临下的视距把她这一瞬的温软与局促全收进眼底。"
        ),
    },
    {
        "id": "zhiyun_sunday_noon",
        "title": "周日午间 · 主宅餐厅 · 家庭",
        "heroine": "全员家宴",
        "summary": "周日家庭午餐窗三美同席，茶雾交织三缕不同香气，闲谈之下各自藏着心事。",
        "sub_location": "主宅餐厅",
        "privacy": "open_public",
        "present_actors": ["沈知韫", "徐念薇", "苏婉青"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("徐家主宅", "周日家庭午餐窗"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周日午间的餐厅里热茶氤氲，你刚走近长桌，三缕截然不同的美人香气便在空气里交织开来——沈知韫的冷调幽兰、徐念薇指间的清冽皂香，还有苏婉青落座时拂过的柔暖甜香。"
            "桌布边沿下，穿淡紫缎面居家服的沈知韫脚尖轻搭露趾拖鞋，白皙细腻的足背与纤细脚踝若隐若现；一旁的徐念薇纤柔冷白的手指扣着骨瓷杯耳，腕骨清瘦精致；"
            "依惯例回来赴午宴的苏婉青正俯身搁下伴手礼，浅黄短裙领口被 36D 的饱满弧度撑得微紧。你指腹碰上温热茶杯，目光在三位各具风情的美人身上缓缓掠过，心底莫名生出几分隐秘的燥热。"
        ),
    },
    {
        "id": "zhiyun_rain_balcony",
        "title": "周四雨后 · 主宅阳台 · 母亲",
        "heroine": "沈知韫",
        "summary": "周四下午四点半，她刚下班回宅换好居家服，独自站在雨后湿凉的二楼阳台握着手机。",
        "sub_location": "主宅二楼阳台",
        "privacy": "semi_open",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("大学", "工作日在大学"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周四下午四点半，急雨刚歇，你推开二楼阳台的半扇玻璃门，湿凉水汽夹着一缕幽兰冷香立刻漫到身前。"
            "刚从公司下班回宅、换上淡紫细肩带缎面居家服的沈知韫正背对着你立在栏杆边，高挽的盘发下露出一截雪白细腻的后颈与耳后肌肤，湿风把轻薄缎料紧贴在她丰腴曼妙的腰臀曲线上，勾出让人移不开眼的成熟轮廓；"
            "她露趾拖鞋里白皙纤细的脚踝微露，脚趾因地砖微凉轻轻蜷起，指间仍握着亮屏的手机。你脚步放轻，看着平日高高在上的代掌女董事长难得卸下防备的背影，胸口微微发紧。"
        ),
    },
    {
        "id": "nianwei_sunday_evening_studio",
        "title": "周日傍晚 · 主宅露台侧厅 · 姐姐",
        "heroine": "徐念薇",
        "summary": "周日傍晚六点暮光渐沉，她在侧厅赶收冷调水彩习作，腕骨边蹭着一星蓝灰颜料。",
        "sub_location": "主宅露台侧厅",
        "privacy": "semi_open",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周日傍晚六点，暮色慢慢沉进露台侧厅，你靠在半掩的木门边，微风卷着水彩和淡淡松节油的清苦气味迎面拂来。"
            "徐念薇肩头松松搭着米色薄毯，浅蓝方领长裙勾出冷白细腻的锁骨与纤细腰线，那双白皙修长的玉手正慢条斯理拿棉布拭净画笔，一抹淡蓝颜料蹭在细瘦腕骨边，衬得雪白肌肤透出几分清艳撩人的反差；"
            "长桌上摊着未干的冷调习作，她微蹙眉尖的侧脸在暮光里精致得像一幅油画。你听着画笔轻碰瓷筒的细响，视线不自觉黏在她灵活翻动的手指与修长颈线上。"
        ),
    },
    {
        "id": "wanqing_apartment_morning",
        "title": "工作日上午 · 顶层公寓 · 嫂子",
        "heroine": "苏婉青",
        "summary": "周二上午九点，咖啡香漫过公寓岛台，只穿碎花吊带睡裙的她刚按暗屏幕上的来讯。",
        "sub_location": "公寓开放式岛台",
        "privacy": "semi_open",
        "present_actors": ["苏婉青"],
        "presence": {
            "沈知韫": ("公司", "工作日上班中"),
            "徐念薇": ("大学", "工作日在大学"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("市中心顶层公寓", "到访"),
        },
        "l1_body": (
            "周二上午九点，晨光斜斜铺满顶层公寓的大理石岛台，现磨咖啡的焦香混着刚洗完澡的暖甜体香一起钻进你的鼻腔。"
            "苏婉青只穿一袭浅黄碎花吊带睡裙、脚踩米白蝴蝶结凉拖，微微倾身倒咖啡时，纤细肩带顺着圆润雪白的肩头滑下半寸，极其丰盈饱满的 36D 胸线在晨光里把胸前蕾丝抽褶撑得呼之欲出，晃出一道勾人心魄的雪白深沟；"
            "台面上的手机屏幕恰好暗了下去。你单手撑在微凉台沿，隔着一步距离把眼前这副居家诱人春光看得分明，心头那股按捺不住的躁意顿时涌了上来。"
        ),
    },
    {
        "id": "nianwei_rain_studio",
        "title": "周四雨夜 · 校外画室 · 姐姐",
        "heroine": "徐念薇",
        "summary": "周四晚八点半暴雨敲窗，校外画室只亮一盏暖黄射灯，角落藏着蒙布的旧画框。",
        "sub_location": "校外私人画室",
        "privacy": "semi_open",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室作画"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("工作室", "雨夜来送伞看望"),
        },
        "l1_body": (
            "周四晚八点半，暴雨把老街巷口浇成一片白雾，你收起滴水的雨伞推开校外画室木门，浓冽的松节油混着雨夜湿气扑面而来。"
            "屋里只亮着一盏暖黄射灯罩在画架上，徐念薇穿着浅蓝方领抽绳泡泡袖长裙、腰间系着沾了群青颜料的棉麻围裙，腰带将她的纤细软腰与修长臀腿线条束得极好看，蝴蝶结高扎半马尾长发散落两缕湿发贴在冷白后颈上，一双白皙柔美的玉手正微拧着颜料管，指节纤细干净；"
            "墙角斜立着一幅蒙了旧亚麻布的大号画框。你倚在门边抖落伞上的雨水，孤男寡女的雨夜画室里，空气安静得仿佛能听见彼此的心跳。"
        ),
    },
    {
        "id": "zhiyun_late_office",
        "title": "周三晚间 · 顶层办公室 · 母亲",
        "heroine": "沈知韫",
        "summary": "周三晚七点半总部整层清场，玻璃幕墙映着夜色，她卸下细跟鞋独自复核并购风控件。",
        "sub_location": "顶层董事长办公室",
        "privacy": "locked_private",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("公司", "周三晚间加班复核并购案"),
            "徐念薇": ("工作室", "工作日傍晚在画室"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("公司", "晚间送夜宵探班"),
        },
        "l1_body": (
            "周三晚七点半，集团总部顶层早已清场，走廊灯暗了一半，只有董事长办公室的落地玻璃幕墙映着满城流光。"
            "你提着温热的保温汤盅推门进去，反手带上厚重实木门的轻响在安静空间里格外清晰。办公桌后，沈知韫仍穿着白修身七分袖深V衬衫与黑色高腰开叉包臀短裙，衬衫前襟被成熟丰盈的饱满曲线绷出诱人弧度，雪白颈线与深V领口微敞处透着一缕冷调幽兰香；"
            "宽大桌案下方，她那双被超薄黑丝紧紧包裹的修长美腿正微微交叠，纤细脚踝刚从黑漆皮红底尖头高跟鞋里褪出半截，柔白足背在暖黄灯光下轻轻舒展。掌权者平日的冷艳威严与此刻深夜独处的慵懒风情撞在一起，瞬间勾得你目光发直。"
        ),
    },
]


# Explicit game-time anchors for all 10 scenarios; no wall-clock date is used.
OPENING_TIMES = {
    'zhiyun_friday_study': ('周五', '23:00'),
    'nianwei_saturday_studio': ('周六', '01:00'),
    'wanqing_apartment_night': ('周三', '21:00'),
    'wanqing_friday_visit': ('周五', '17:00'),
    'zhiyun_sunday_noon': ('周日', '12:00'),
    'zhiyun_rain_balcony': ('周四', '16:30'),
    'nianwei_sunday_evening_studio': ('周日', '18:00'),
    'wanqing_apartment_morning': ('周二', '09:00'),
    'nianwei_rain_studio': ('周四', '20:30'),
    'zhiyun_late_office': ('周三', '19:30'),
}

OPENING_LINES = {
    'zhiyun_friday_study': (
        '沈知韫',
        '她合上红签简报，摘下无框眼镜轻按眉心，桌下半挂在脚尖的露趾拖鞋滑落在地毯边，雪白细腻的足背与纤细脚踝全露在暖灯下，朝你懒懒抬起眼。',
        '[tired sigh, coolly restrained] 都十一点了怎么还不睡，专门跑书房送水来了？外头冷气偏低，顺手把门带上，过来陪妈坐会儿。',
    ),
    'nianwei_saturday_studio': (
        '徐念薇',
        '她停下翻检速写本的手，纤白手指合拢封面压住边角，顺手把脚边画稿袋往椅下收了半寸，抬眸扫了你一眼，清冷眉眼间带着几分被打扰的警觉。',
        '[cool, slightly guarded] 凌晨一点还不睡，跑北窗这边晃悠什么？走路看着点别踩到地上的画稿，有事就直说吧。',
    ),
    'wanqing_apartment_night': (
        '苏婉青',
        '她微微俯身把茶几上那杯温水往你手边推近一寸，浅黄吊带领口随动作松出一道诱人阴影，指尖撤回时顺手把桌边那张采买便签收进杂志夹层，耳根泛起一抹浅粉。',
        '[warm, slightly flustered] 这么晚了你还专程跑一趟，快先坐下歇歇吧。<soft>承邺这周在外头忙资本收购连电话都顾不上打，公寓静得怪冷清的，要不嫂子去给你换杯热茶？</soft>',
    ),
    'wanqing_friday_visit': (
        '苏婉青',
        '听见你的脚步声她连忙回过身，抬手理了理滑落的白镂空开衫肩线，领口下被 36D 撑开的蕾丝抽褶随呼吸微微起伏，笑得温柔客气却藏不住眼底几分局促。',
        '[bright polite smile, lightly surprised] 志北，你今天也在家呀？我按规矩过来看看妈，顺路带了城西那家她最爱吃的点心，刚到玄关呢。',
    ),
    'zhiyun_sunday_noon': (
        '沈知韫',
        '她端庄地扫过一圈餐桌，目光在苏婉青手边的伴手礼和徐念薇握杯的手指间轻轻一掠，自己拉开主位座椅落座，脚下露趾拖鞋轻蹭过地毯边沿，朝你扬了扬下巴。',
        '[composed, coolly poised] 难得周末人都齐了，别光站着，都先入座吧。厨房炖汤还有几分钟起锅，志北，过来坐妈手边。',
    ),
    'zhiyun_rain_balcony': (
        '沈知韫',
        '听见身后的脚步声，她没有立刻回头，只微微侧身让开玻璃门内侧避风的位置，晚风把薄纱衣摆紧贴在曼妙腰臀线上，回眸看你时眼尾带着一丝倦后的柔和。',
        '[cool, lightly teasing] 这阵急雨刚停，风里全都是湿凉水汽，怎么这个点突然摸到二楼阳台来找我了？',
    ),
    'nianwei_sunday_evening_studio': (
        '徐念薇',
        '她把最后两支画笔插进瓷筒，拿棉布擦掉冷白腕骨旁一星蓝灰颜料，拢紧肩头薄毯，隔着长桌朝门边的你淡淡望过来。',
        '[dry, crisp, unbothered] 门本来就没锁，想进来就直接进来，靠在门框上偷看什么呢？晚饭前我还得把这几张习作收完，顺手帮我递一下桌角那包纸巾行吗？',
    ),
    'wanqing_apartment_morning': (
        '苏婉青',
        '她按停低鸣的咖啡机，微微俯身把滚烫的骨瓷杯挪到你面前的岛台边，碎花睡裙胸前丰盈雪白的饱满弧度近在咫尺，余光不经意扫过台面上刚暗下的手机屏幕。',
        '[warm, lightly playful] 早餐再烤两分钟就好了，你难得大清早过来一趟，先喝杯现磨黑咖啡提提神，还是让嫂子给你兑点热牛奶？',
    ),
    'nianwei_rain_studio': (
        '徐念薇',
        '她拧紧颜料盖搁进木盘，偏头看了一眼你手里还在滴水的雨伞，转身不着痕迹地把墙角那幅蒙布滑开一角的大画框重新扯平压实。',
        '[surprised, coolly guarded] 外头下这么大暴雨，你怎么淋着雨跑画室来了？<soft>伞先插门后那只铁桶里吧，别把水甩到刚调好的颜料上。</soft>',
    ),
    'zhiyun_late_office': (
        '沈知韫',
        '她合上并购风控红签夹，把桌上凉透的咖啡往旁边一推，桌下裹着超薄黑丝的精致脚尖顺势轻轻勾回红底尖头高跟鞋，抬眼望向你时，掌权者的冷锐里松开几分极克制的倦意。',
        '[cool disbelief, slight unwind] 整层楼七点不到就清场了，怎么还大老远跑公司来送夜宵？<soft>把汤盅放茶几上，别站门口吹风了，过来坐下歇口气。</soft>',
    ),
}

# 全部 10 幕 Option B 严格遵守日常态 lore.命名锁（礼仪/照料/递物/协作接触，零越界擦边）；Option C 承载高张力与成人试探
OPENING_CHOICES = {
    'zhiyun_friday_study': (
        '顺口问起桌上那份压了红签的并购简报，试探公司与大哥在外资本围剿的近况',
        '把温水放到她右手边，顺手帮她把披在椅背上的薄针织披肩搭稳肩头并递过热毛巾',
        '反手带上书房门锁隔绝门外，蹲身替她拾起滑落的拖鞋时指腹故意缓停在她微凉足背上',
    ),
    'nianwei_saturday_studio': (
        '靠在门框边，问起她刚才匆忙合上的速写本与近来画稿的近况',
        '抽两张干纸巾递到她手里，顺手帮她把脚边散落的画稿袋提稳放回桌角',
        '拉开高脚凳紧挨她坐下，直接扣住她偏凉纤细的手腕擦净指节炭灰，迫使她抬头对视',
    ),
    'wanqing_apartment_night': (
        '接过水杯落座，随口聊起大哥在外扩张的近况与她这几天独自在公寓的日常',
        '接过温水时礼貌道谢，顺手把沙发边折好的羊绒披肩递给她挡一挡空调冷风',
        '借着接杯坐到她身侧极近处，指尖擦过她温热锁骨帮她拢吊带，低声笑问她独守空房是不是寂寞',
    ),
    'wanqing_friday_visit': (
        '迎上前寒暄两句，随口聊起她带来的老字号点心与家里近来的日常',
        '上前替她接过沉甸甸的点心礼袋提进客厅，顺手递过一张纸巾让她擦擦微汗指尖',
        '趁侧厅无人压低嗓音留住她，贴近她泛红耳畔低语今天裙子太勾眼，顺势揽住她纤细手腕试探',
    ),
    'zhiyun_sunday_noon': (
        '顺势在母亲身旁落座，聊起大哥近来在外的资本风声，暗中观察三人的细微神色',
        '接过茶壶依次替母亲、姐姐和嫂子斟好热茶，顺手替母亲把餐巾铺整到桌沿',
        '落座在母亲与嫂子之间，先笑赞母亲气色温润，桌下却借挪椅微蹭过她丝滑脚踝边沿试探反应',
    ),
    'zhiyun_rain_balcony': (
        '走到她身侧半步处，轻声问她今天在公司是不是又遇到棘手的账目或并购分歧',
        '从室内取来一条干毛巾与薄披肩递过去，顺手帮她把阳台玻璃门掩小挡住穿堂湿风',
        '反手扣紧身后的玻璃门隔开走廊，贴近她白皙后颈嗅着幽兰冷香，低声问她为什么总在人前硬撑',
    ),
    'nianwei_sunday_evening_studio': (
        '停在长桌对面扫过摊开的冷调习作，问她周末宁可在主宅赶稿也不去画室的缘由',
        '抽出几张干纸巾递给她，顺手帮她扶稳桌上险些滑落的调色瓷碟与画笔筒',
        '反手掩上侧厅门走到她椅后俯身看画，呼吸拂过她散落碎发的后颈，直接握住她沾着颜料的冷白手腕',
    ),
    'wanqing_apartment_morning': (
        '靠在岛台边要了杯黑咖啡，随口聊起大哥在外头忙完手头盘子还要多久才回',
        '绕到岛台侧边接过滚烫的骨瓷杯，顺手帮她端起一旁的吐司碟与牛奶壶摆上餐垫',
        '贴到岛台内侧挡住她收手机的退路，垂眼扫过晨光下起伏的胸线，指尖轻勾她滑落的吊带笑问独居日常',
    ),
    'nianwei_rain_studio': (
        '把雨伞立在门边，目光转向墙角那幅蒙着旧亚麻布的大画框，问她近来画稿进展',
        '递过随手带的热姜茶纸杯与干毛巾，帮她把窗边被雨气打湿的素描纸挪到干燥木桌上',
        '顺手拨上画室木门的暗闩隔绝外面雨声，贴近画架握住她微凉修长的手腕低声试探她为何躲在画室淋雨赶稿',
    ),
    'zhiyun_late_office': (
        '拉开办公桌对面的椅子坐下，把夜宵推过去，借机探问桌上那份并购风控红签的症结',
        '打开保温汤盅替她盛出一碗热汤递到手边，顺手把凉透的咖啡端开腾出桌面',
        '反手按下办公室电动百叶与门锁开关，绕到宽大办公桌后方低身贴近她耳侧，夸她深夜穿黑丝加班太惹眼',
    ),
}

# 差异化首环委托：按 10 幕主题自然分配 积分 / 商业嗅觉 / 对应女主好感（均严格高于初始面板值）
OPENING_TASKS = {
    'zhiyun_friday_study': {
        'title': '深夜灯下',
        'target': '系统宿主',
        'attr': '商业嗅觉',
        'value': 4,
        'tier': 'small',
        'item_desc': '素银云纹书签',
    },
    'nianwei_saturday_studio': {
        'title': '北窗微光',
        'target': '徐念薇',
        'attr': '好感',
        'value': 33,
        'tier': 'small',
        'item_desc': '便携炭笔素描本',
    },
    'wanqing_apartment_night': {
        'title': '夜色初叙',
        'target': '苏婉青',
        'attr': '好感',
        'value': 43,
        'tier': 'small',
        'item_desc': '手作安神香囊',
    },
    'wanqing_friday_visit': {
        'title': '主宅请安',
        'target': '苏婉青',
        'attr': '好感',
        'value': 42,
        'tier': 'small',
        'item_desc': '釉白瓷小茶匙',
    },
    'zhiyun_sunday_noon': {
        'title': '同席家宴',
        'target': '系统宿主',
        'attr': '积分',
        'value': 6,
        'tier': 'small',
        'item_desc': '银杏叶金属餐巾扣',
    },
    'zhiyun_rain_balcony': {
        'title': '雨歇微凉',
        'target': '沈知韫',
        'attr': '好感',
        'value': 85,
        'tier': 'small',
        'item_desc': '细棉格子手帕',
    },
    'nianwei_sunday_evening_studio': {
        'title': '暮色收笔',
        'target': '徐念薇',
        'attr': '好感',
        'value': 32,
        'tier': 'small',
        'item_desc': '亚麻画稿收纳袋',
    },
    'wanqing_apartment_morning': {
        'title': '晨间破冰',
        'target': '系统宿主',
        'attr': '积分',
        'value': 5,
        'tier': 'small',
        'item_desc': '手冲咖啡滤纸礼盒',
    },
    'nianwei_rain_studio': {
        'title': '雨夜画室',
        'target': '徐念薇',
        'attr': '好感',
        'value': 33,
        'tier': 'small',
        'item_desc': '黄铜调色画刀套组',
    },
    'zhiyun_late_office': {
        'title': '顶层夜灯',
        'target': '系统宿主',
        'attr': '商业嗅觉',
        'value': 6,
        'tier': 'small',
        'item_desc': '磨砂金属名片夹',
    },
}


def _validate_scenario(sc: dict) -> None:
    p = sc["presence"]
    for name in ("沈知韫", "徐念薇", "苏婉青", "徐志北"):
        if name not in p:
            raise ValueError(f"剧本 {sc['id']} 缺少 presence: {name}")
    loc, reason = p["苏婉青"]
    if re.search(r"主宅|别墅|徐家", loc) and not re.search(
        r"请安|午餐|周日|周五|看望|家宴|叫来|指令", reason
    ):
        raise ValueError(f"剧本 {sc['id']} 苏婉青在主宅但事由不像看望窗: {reason}")
    player_loc = p["徐志北"][0]
    for actor in sc.get("present_actors") or []:
        if actor not in p or p[actor][0] != player_loc:
            raise ValueError(f"剧本 {sc['id']} present_actors({actor}) 与主角地点({player_loc})不符")


def list_scenarios() -> list[dict]:
    """Return frontend/CLI-friendly metadata cards for all 10 opening scenarios."""
    cards = []
    for sc in SCENARIOS:
        _validate_scenario(sc)
        weekday, clock_time = OPENING_TIMES[sc['id']]
        cards.append({
            'id': sc['id'],
            'title': sc['title'],
            'heroine': sc.get('heroine', ''),
            'location': sc['presence']['徐志北'][0],
            'sub_location': sc.get('sub_location', ''),
            'weekday': weekday,
            'time': clock_time,
            'summary': sc.get('summary', ''),
            'privacy': sc.get('privacy', 'open_public'),
            'present_actors': list(sc.get('present_actors') or []),
        })
    return cards


def choose_opening(request_id, scenario_id=None):
    """Return a deterministic projection of the scenario pool, without writing files."""
    if not isinstance(request_id, str) or not request_id:
        raise ValueError('序幕须有稳定新档编号')
    pool = list(SCENARIOS)
    for scenario in pool:
        _validate_scenario(scenario)
    if scenario_id is not None and scenario_id != 'random':
        chosen = next((s for s in pool if s['id'] == scenario_id), None)
        if chosen is None:
            raise ValueError('序幕场景未登记：' + str(scenario_id))
    else:
        chosen = random.Random(int(hashlib.sha256(request_id.encode()).hexdigest(), 16)).choice(pool)
    chosen = copy.deepcopy(chosen)
    weekday, clock = OPENING_TIMES[chosen['id']]
    speaker, action, line = OPENING_LINES[chosen['id']]
    starter_task = copy.deepcopy(OPENING_TASKS[chosen['id']])
    chosen.update(
        clock={'day': 1, 'time': clock},
        weekday=weekday,
        starter_task=starter_task,
        messages=[
            {'kind': 'narration', 'speaker': '', 'text': chosen['l1_body']},
            {'kind': 'action', 'speaker': speaker, 'text': action},
            {'kind': 'dialogue', 'speaker': speaker, 'text': line},
        ],
        decision={
            'prompt': '此刻，你准备怎么回应？',
            'options': [{'id': k, 'text': text} for k, text in zip(('A', 'B', 'C'), OPENING_CHOICES[chosen['id']])],
        },
    )
    return chosen


def initialize_prologue(root, request_id, scenario_id=None):
    """Caller holds the shared RoundStore lock, inside a new-game reset transaction."""
    import interaction_runtime as ir
    import round_runtime as rr
    import save_store
    import story_progression as sp

    root = Path(root).resolve()
    store = rr.RoundStore(root)
    files = store._files()
    data = json.loads(files['data.json'] or b'{}')
    saved = data.get('prologue', {})
    if saved.get('request_id') == request_id:
        return {'scenario_id': saved['scenario_id'], 'replayed': True}
    if data.get('storyNodes') or data.get('interaction', {}).get('count') or store._ledger()['receipts']:
        raise rr.ConflictError('已有剧情，序幕不能覆盖；请经新档确认入口初始化')
    chosen = choose_opening(request_id, scenario_id)
    policy = ir.policy(root)
    if any(place not in policy['locations'] for place, reason in chosen['presence'].values()):
        raise rr.RoundError('序幕中的地点未登记')
    engine = rr._engine(root, root)
    st, layers, _ = save_store.load_bundle(root, files)
    st = save_store.normalize_state(st)
    if (
        layers.get('episodes')
        or layers.get('anchors')
        or layers.get('chronicle')
        or (layers.get('pending_buffer') or {}).get('facts')
        or any((layers.get('layers') or {}).get(k) for k in ('L1', 'L2', 'L3', 'L4'))
    ):
        raise rr.ConflictError('已有记忆，不能另抽序幕覆盖')
    st['presence'] = {
        name: {'location': loc, 'reason': reason}
        for name, (loc, reason) in chosen['presence'].items()
    }
    st['director']['scene_location'] = st['presence']['徐志北']['location']
    st['director']['last_time_slot'] = sp._clock_time_slot(chosen['clock'])
    st['director'].setdefault('heroine_cd', 0)
    # 房间级在场人与隐私隔离：避免同栋楼门外未入室角色混入 known_by
    present_actors = list(chosen.get('present_actors') or [])
    intl = st.setdefault('intimate', save_store.default_intimate())
    intl['privacy'] = chosen.get('privacy', 'open_public')
    intl['sub_location'] = chosen.get('sub_location', '')
    intl['present_actors'] = list(present_actors)
    intl['scene_active'] = False
    intl['session_beats'] = 0
    intl['noise_risk'] = 0

    presence = copy.deepcopy(st['presence'])
    building_cast = [
        name for name in ('沈知韫', '苏婉青', '徐念薇')
        if presence.get(name, {}).get('location') == presence['徐志北']['location']
    ]
    room_cast = [a for a in present_actors if a in building_cast] or building_cast
    listeners = ['徐志北', *room_cast]

    l1_clean = re.sub(r'^【\d+】\s*', '', chosen['l1_body'].strip())
    l1_clean = re.sub(r'\s{2,}', ' ', re.sub(r'\s*\n\s*', '', l1_clean)).strip()
    layers = save_store.default_memory_store(
        l1_clean,
        prologue_active=True,
        known_by=listeners,
        location=presence['徐志北']['location'],
        sub_location=chosen.get('sub_location', ''),
        day=int((chosen.get('clock') or {}).get('day') or 1),
        time_str=str((chosen.get('clock') or {}).get('time') or '12:00'),
    )
    starter = chosen.get('starter_task')
    if starter:
        preview_mem = save_store.render_memory_txt(st, layers)
        ok, err = engine._validate_task(starter, preview_mem)
        if not ok:
            raise rr.RoundError('开局首环委托校验失败: ' + str(err))
        st['tasks'] = {
            'current': {
                'id': 'TASK-001',
                'title': str(starter['title']).strip(),
                'target': str(starter['target']).strip(),
                'attr': str(starter['attr']).strip(),
                'value': int(starter['value']),
                'tier': str(starter['tier']).strip(),
                'item_desc': str(starter['item_desc']).strip(),
                'status': '进行中',
                'issue_round': 1,
                'complete_round': None,
            },
            'history': [],
            'pending_items': [],
        }
    ident = 'prologue-' + hashlib.sha256(request_id.encode()).hexdigest()[:32]
    runtime = {
        'version': 1, 'clock': chosen['clock'], 'memory_round': 1,
        'last_closed': 0, 'phase': 'ready', 'item_recovered': 0, 'action_index': 0, 'closed_by': '',
    }
    prologue_meta = {
        'request_id': request_id,
        'scenario_id': chosen['id'],
        'weekday': chosen['weekday'],
        'title': chosen['title'],
        'heroine': chosen.get('heroine', ''),
        'sub_location': chosen.get('sub_location', ''),
        'privacy': chosen.get('privacy', 'open_public'),
    }
    st['runtime'].update({
        'clock': copy.deepcopy(chosen['clock']),
        'weekday': chosen['weekday'],
        'prologue': copy.deepcopy(prologue_meta),
        'memory_round': 1,
        'last_closed': 0,
        'phase': 'ready',
        'item_recovered': 0,
        'action_index': 0,
        'closed_by': '',
        'last_sequence': 1,
        'last_segment_id': ident,
    })
    data.update(
        round=1,
        sceneTitle=presence['徐志北']['location'],
        presence=presence,
        request_id=ident,
        state_version=1,
        options_text='',
        story_runtime=runtime,
        prologue=prologue_meta,
        interaction={'count': 1, 'actions': 0, 'last_sequence': 1, 'segment_id': ident},
        storyNodes=[
            {'type': 'dialogue' if m['kind'] == 'dialogue' else 'narration', 'text': m['text'],
             **({'speaker': m['speaker']} if m['kind'] == 'dialogue' else {})}
            for m in chosen['messages']
        ],
    )
    rendered_files = save_store.render_bundle_bytes(st, layers, data_dict=data)
    for rel, raw_b in rendered_files.items():
        files[rel] = raw_b
    temporary = dict(files)
    temporary['data.json'] = rr._json(data)
    world = ir.view(store, temporary)
    row = {
        'version': 2, 'id': ident, 'sequence': 1, 'count': 1, 'input': '', 'input_kind': 'system',
        'selection': {'segment_id': '', 'option_id': 'BEGIN'}, 'messages': chosen['messages'],
        'decision': chosen['decision'], 'operation': None, 'handoff': '',
        'known_by': listeners, 'input_known_by': ['徐志北'], 'messages_known_by': listeners,
        'location': world['location'], 'after_location': world['location'], 'created_at': 0,
        'cost': {'status': 'active', 'kind': 'prologue', 'total': 0},
        'audit': {'origin': 'registered_prologue', 'scenario_id': chosen['id']},
        'before_world': world,
    }
    pb_obj = {'version': 1, 'segment_id': ident, 'revealed': 0, 'completed': False}
    files['data.json'] = rr._json(data)
    files[ir.ARCHIVE + '/000000000001.json'] = rr._json(row)
    files[ir.PLAYBACK] = rr._json(pb_obj)
    files[rr.RECENT_PLAYBACK] = rr._json(save_store.append_recent_segment(save_store.default_recent(), row, playback_state=pb_obj))
    revision = rr._revision(files)
    receipt = {'request_id': ident, 'revision': revision, 'round': 1, 'state_version': 1, 'status': 'committed', 'replayed': False}
    files[rr.META] = rr._json({'version': 1, 'sequence': 1, 'receipts': {ident: {'payload_hash': rr._digest(rr._json(chosen)), 'receipt': receipt}}})
    store._commit_files(files)
    return {'scenario_id': chosen['id'], 'replayed': False}


def randomize_start(seed: int | None = None, *, scenario_id: str | None = None, reroll: bool = False, port: int | None = None) -> int:
    """Initialize an empty save (or reroll a 0-action prologue) safely; never overwrite an active playthrough."""
    import importlib.util
    import round_runtime as rr

    spec = importlib.util.spec_from_file_location('_cleaner_helper', BASE_DIR / '存档清理器.py')
    cleaner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cleaner)
    if cleaner.server_running(port=port):
        print('❌ 本地服务正在运行，请先停止服务或在网页端「档案室」中操作。')
        return 1

    request_id = 'manual-opening-' + (str(seed) if seed is not None else uuid.uuid4().hex)
    store = rr.RoundStore(BASE_DIR)
    try:
        with store._locked():
            if reroll:
                files = store._files()
                data = json.loads(files.get('data.json') or b'{}')
                actions = int((data.get('interaction') or {}).get('actions') or 0)
                if actions > 0:
                    raise rr.ConflictError(f'当前存档已有 {actions} 次正式行动，禁止直接重摇；请使用 存档清理器.py 重开')
                cleaner._reset_files(BASE_DIR, keep_backup=False, request_id=request_id, scenario_id=scenario_id)
                new_data = json.loads(store._files().get('data.json') or b'{}')
                sid = (new_data.get('prologue') or {}).get('scenario_id')
                print('✅ 已免费重摇序幕：', sid)
                return 0
            result = initialize_prologue(store.root, request_id, scenario_id=scenario_id)
        print('✅ 序幕已准备：', result['scenario_id'])
        print('打开首页点按开始演播，读完后选择；已有档不会被覆盖。')
        return 0
    except (rr.ConflictError, ValueError, RuntimeError) as exc:
        print('提示：', str(exc))
        print('如需重新开局，请运行 `python3 存档清理器.py` 或在网页端打开「档案室」。')
        return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='深渊天平 · 10幕序幕盲盒/自选初始化工具（P2 自包含存档版）')
    parser.add_argument('--list', action='store_true', help='列出全部 10 个开局场景卡片')
    parser.add_argument('--scenario', default=None, help='指定开局场景 ID（不传或 random 为盲盒随机）')
    parser.add_argument('--seed', type=int, default=None, help='指定确定性随机种子')
    parser.add_argument('--reroll', action='store_true', help='仅在当前尚未产生正式行动（actions==0）时免费重摇/切换序幕')
    parser.add_argument('--port', type=int, default=None, help='本地服务检测端口（默认 STORY_PORT 或 5000）')
    args = parser.parse_args(argv)
    if args.list:
        cards = list_scenarios()
        print(f'【深渊天平 · 序幕剧本池（共 {len(cards)} 幕）】')
        for idx, c in enumerate(cards, 1):
            print(f"  {idx:02d}. {c['id']:30s} | {c['title']} ({c['location']} · {c['weekday']} {c['time']})")
            print(f"      {c['summary']}")
        return 0
    print('=======================================')
    print(' 初始锚点开局工具（P2 自包含存档 · 10 幕池）')
    print('=======================================')
    return randomize_start(seed=args.seed, scenario_id=args.scenario, reroll=args.reroll, port=args.port)


if __name__ == "__main__":
    sys.exit(main())