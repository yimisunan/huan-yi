# -*- coding: utf-8 -*-
"""
存档开局随机盲盒（P2 自包含存档版 · 12 幕池）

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
# 12 幕序幕剧本池（沈知韫3 + 苏婉青3 + 徐念薇3 + 多人同场修罗场3，全覆盖五大登记地点）
# 每条自洽：weekday / time / presence / present_actors / sub_location / privacy 全线对齐法典
# =============================================================================
SCENARIOS = [
    # --- A. 沈知韫主场（3 幕）---
    {
        "id": "zhiyun_boardroom_summon",
        "title": "周二午后 · 顶层送件 · 母亲",
        "heroine": "沈知韫",
        "summary": "你替家里送一份遗落签字件上顶层，撞见她刚驳回养子激进提案，她连头都没多抬便客套让你放下就走。",
        "sub_location": "顶层董事长办公室",
        "privacy": "locked_private",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("公司", "工作日午后在总部主持董事会"),
            "徐念薇": ("大学", "工作日在美院读研"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("公司", "午后替主宅顺路送遗落签字件上顶层"),
        },
        "l1_body": (
            "周二下午三点十分，集团总部顶层刚散了董事会，走廊还残留着高管离场后的沉寂。你拎着陈姨托送的遗落签字袋敲门推开厚重实木门，冷调幽兰与纸墨气味迎面压来。"
            "红木长桌正中压着一份被朱笔直接否决的激进并购提案，封面签着徐承邺的名字；沈知韫连门边脚步声都没多在意，仍低头在工作手机上语音叮嘱风控总监盯紧华南线。"
            "她穿着白修身七分袖深V衬衫与黑色高腰开叉包臀短裙，饱满胸线把前襟两粒纽扣撑出微紧弧度，雪白颈线与锁骨在落地窗逆光下冷艳得逼人；"
            "桌案下方，她裹着超薄黑丝的修长双腿交叠着，红底尖头高跟鞋松挂在白腻足背边轻点地毯，整个人透着不容置喙的执棋人威仪。"
            "十二年来她把公开场合的体面、重任与注意力全给了外姓养子，把你客气地安置在公司核心之外；此刻你拎着文件袋像个不相干的跑腿学生立在门边，心底掠过一阵习以为常的冷寂——真想看看这层挑不出半点错处的玻璃墙，被亲生儿子撕开时是什么模样。"
        ),
    },
    {
        "id": "zhiyun_rain_aftermath",
        "title": "周五雨夜 · 主宅归宅 · 母亲",
        "heroine": "沈知韫",
        "summary": "暴雨夜她应酬老股东归来独坐二楼冰敷脚踝，撞见你下楼后迅速拢衣恢复端庄，客套催你回房别熬夜。",
        "sub_location": "主宅二楼小客厅",
        "privacy": "semi_open",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "晚间在卧室休息"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周五夜里十点四十，急雨把二楼落地窗敲得一片水雾迷离，你下楼倒水经过半敞的小客厅，一阵混着极淡酒意与冷调幽兰的气息顺着门缝漫了出来。"
            "刚应付完老股东饭局回宅的沈知韫已经换上淡紫细肩带缎面居家上衣与绣花薄纱开衫，暖黄落地灯下，薄纱顺着圆润肩头滑落半寸，露出冷白锁骨与微泛红晕的耳后肌肤；"
            "她微蜷着长腿靠在矮榻边，手里捏着包了冰块的湿方巾轻压左脚脚踝内侧——那里被穿了一晚的细跟鞋带磨出一道浅红印子，白皙细腻的足背与微红脚趾在暖灯里晃得人眼热。"
            "可察觉你停在门廊边的一瞬，她手腕微动便把薄纱开衫拢严，茶几上亮起的手机屏幕还闪着徐承邺助理发来的长语音；她礼貌抬眼扫过你，像对待一个恰好路过的借住晚辈，挑不出半分失礼，却硬生生隔出一道冰冷的玻璃墙。"
        ),
    },
    {
        "id": "zhiyun_morning_zipper",
        "title": "周六清晨 · 套房门廊 · 母亲",
        "heroine": "沈知韫",
        "summary": "周六早间她换好职业套裙准备赴早餐会，后背拉链卡住，像支使半大孩子般随口叫门外的你搭把手。",
        "sub_location": "主宅二楼更衣套房",
        "privacy": "thin_wall",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在隔壁房休息"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周六早上八点半，晨光斜切过二楼更衣套房的落地穿衣镜，隔壁走廊静得连微小的脚步声都能传透。"
            "你拿早报路过半掩的门缝，刚好看见沈知韫背对着门口立在镜前——白修身七分袖深V衬衫、黑色高腰开叉包臀短裙与超薄黑丝已穿戴齐整，紧贴出熟女丰腴紧致的腰臀与修长腿线；"
            "唯有后背那截隐形拉链卡在肩胛骨下沿，露出一小片白得晃眼的背脊肌肤与乌发盘起后散落碎发的冷白后颈。"
            "她昨晚落枕似地微蹙着眉反手够了两下没拉动，抬眸在镜面里撞上你的视线，连半点避嫌的停顿都没有，只随口支使般冲你扬了扬下巴，目光随即又落回梳妆台亮着行程提醒的手机屏。"
            "她理所当然地把后背交给二十岁的亲生儿子，不是因为亲昵，而是十二年来从未真正把你当成一个需要正视的成年男人；一墙之隔便是隔壁房门，镜中她冷白的后颈却近得让人指尖发紧。"
        ),
    },
    # --- B. 苏婉青主场（3 幕）---
    {
        "id": "wanqing_pantry_caught",
        "title": "周二午后 · 主宅茶水间 · 嫂子",
        "heroine": "苏婉青",
        "summary": "周二请安窗她借口切雪梨溜进偏厅，正背人压声回消息，被推门倒水的你撞了个正着。",
        "sub_location": "主宅一楼茶水偏厅",
        "privacy": "thin_wall",
        "present_actors": ["苏婉青"],
        "presence": {
            "沈知韫": ("徐家主宅", "下班回宅在二楼书房"),
            "徐念薇": ("大学", "工作日在美院读研"),
            "苏婉青": ("徐家主宅", "周二请安窗"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周二下午四点四十，沈知韫刚回二楼书房歇着，你端着空杯推开一楼茶水偏厅的磨砂玻璃门，暖甜淡香混着刚切开的雪梨清气立刻扑进鼻息。"
            "站在大理石流理台前的苏婉青听见动静肩头猛地一紧，原本贴在唇边压低声音回复消息的手机险些脱手，被她飞快反扣进托盘餐巾底下——你眼角仍掠过屏幕暗灭前跳出的几行急促催问。"
            "这一记慌乱转身让她外搭的白镂空开衫顺着圆润肩头滑开半寸，里头浅黄细肩带蕾丝抽褶短裙被极其饱满的 36D 胸线撑得紧绷起伏，雪白锁骨与耳根瞬间晕开一层藏不住的薄红；"
            "可不过两秒，她已稳住呼吸端起果盘朝你弯起挑不出毛病的周到笑意，礼貌客套底下全是飞速权衡的警惕。"
            "刚才她反扣手机时，左手无名指那枚冰凉钻戒在流理台顶灯下闪过一道刺眼白光——徐承邺占了你十二年的长子位置，连这栋宅子里温软周到的女眷，面对你也只隔着客气礼数与他暗中传话。"
        ),
    },
    {
        "id": "wanqing_receipt_gambit",
        "title": "周四深夜 · 公寓送件 · 嫂子",
        "heroine": "苏婉青",
        "summary": "她刚挂完丈夫冷淡的来电，整理礼盒时滑出一张异常回执，正慌忙去收却被上门交物业单的你撞见边角。",
        "sub_location": "公寓落地窗茶座",
        "privacy": "semi_open",
        "present_actors": ["苏婉青"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("市中心顶层公寓", "晚间代送物业文件到访"),
        },
        "l1_body": (
            "周四夜里九点半，你按门铃进顶层公寓交一份主宅代收的物业授权书，客厅落地窗外霓虹流淌，室内只亮着一盏暖橘边灯，刚沐浴完的暖甜沐浴露香气漫在微凉空气里。"
            "苏婉青刚把手机面朝下搁回茶几——前一秒免提里徐承邺匆匆撂下的冷淡尾音还没散尽。她只穿一袭浅黄碎花吊带睡裙，外头匆忙披了件薄针织披肩，细腻肩带在雪白肩头勒出柔嫩浅痕；"
            "弯腰替你倒茶的空档，茶几礼盒夹层里滑出一张外地会所与商旅签单的边角，她俯身去遮掩时，36D 饱满弧度把轻薄碎花领口撑出一道晃眼的雪白深沟，纤白手指却迅速将那张纸折回手包边沿，抬头又挂上礼貌客套的浅笑。"
            "她压住纸角的那只左手无名指仍套着徐承邺的婚戒，在这间冷清空荡的顶层公寓里，她宁可强撑大嫂的体面客套，也本能防着你这个平日里不声不响的小叔子。"
        ),
    },
    {
        "id": "wanqing_blackout_ladder",
        "title": "周六午后 · 停电偶遇 · 嫂子",
        "heroine": "苏婉青",
        "summary": "楼层检修临时停电半小时，闷热午后她踩折凳够顶柜应急灯时脚下一滑，正好撞见送汤盅进门的你。",
        "sub_location": "公寓步入式储物廊",
        "privacy": "locked_private",
        "present_actors": ["苏婉青"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("市中心顶层公寓", "应托送充电宝与汤盅到访"),
        },
        "l1_body": (
            "周六下午两点半，公寓楼层线路临时检修停了半小时电，空调停转后室内闷热静谧，你拎着主宅陈姨捎来的汤盅与备用充电宝推开虚掩的玄关门，刚走到储物廊口便听见一声压不住的惊呼。"
            "苏婉青正踩在折凳上踮脚够顶柜里的应急灯，米白蝴蝶结凉拖猛地一滑，折凳腿跟着歪了半寸！她急忙双手死死扶住木柜边沿稳住身形，浅黄碎花吊带睡裙因大幅抬臂紧绷上移，露出一双匀称雪白的小腿与微颤腿弯；"
            "右侧细肩带顺势滑到圆润臂弯，薄汗浸出微光的锁骨下，极其丰盈沉甸的 36D 胸乳正隔着轻薄睡裙贴在柜沿剧烈起伏。她回头撞上你的视线，瞬间窘迫泛红，第一反应是急忙把目光挪开、攥紧柜沿强撑礼数。"
            "她抓紧木沿的指间仍亮着那枚婚戒，闷热停电的私密储物廊里只有你与大嫂两人，平日里客套周到的体面外壳在失衡瞬间裂开了一道措手不及的缝隙。"
        ),
    },
    # --- C. 徐念薇主场（3 幕）---
    {
        "id": "nianwei_academy_corridor",
        "title": "周三午后 · 美院后廊 · 姐姐",
        "heroine": "徐念薇",
        "summary": "课后路过美院后廊，你撞见她冷脸撕掉徐氏商业冠名牌，她只淡淡扫过你，依旧保持着干净疏离的距离。",
        "sub_location": "美院展厅筹备后廊",
        "privacy": "thin_wall",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("公司", "工作日上班中"),
            "徐念薇": ("大学", "工作日在美院筹备秋季联展"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("大学", "同校课后路过美院展厅"),
        },
        "l1_body": (
            "周三下午三点二十，艺术学院联展布展间隙，展厅主区人声嘈杂，你课后拐进通往储画间的安静后廊，松节油与清爽皂香混着穿堂风迎面掠过。"
            "徐念薇独自站在高窗投下的冷白光影里，一身浅蓝高领复古长裙衬出纤瘦腰线与修长天鹅颈，白蕾丝尖头高跟鞋轻踩水磨石地面，蝴蝶结高扎半马尾下散落两缕黑发贴在冷白后颈；"
            "她那双白皙纤柔的玉手正慢条斯理将一张写着“徐氏集团特别鸣谢”的商业冠名卡对折撕成两半，细瘦腕骨在动作间透出清冷锋芒。"
            "听见你的脚步声，她只偏过瓜子脸淡淡扫了你一眼，神色干净而冷淡，既不把你当徐家派来的说客，也没有半点姐弟寒暄的热络——同住一栋宅子十二年，彼此客套得几乎像陌生校友。"
        ),
    },
    {
        "id": "nianwei_rain_studio",
        "title": "周四雨夜 · 画室旧画 · 姐姐",
        "heroine": "徐念薇",
        "summary": "暴雨拍开老旧画室木窗，险些浇湿墙角蒙布旧画，她抢救画框时冷白指节划出血珠被送伞的你撞见。",
        "sub_location": "校外私人画室",
        "privacy": "locked_private",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室作画"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("工作室", "雨夜顺路来送伞"),
        },
        "l1_body": (
            "周四晚八点半，暴雨把老街巷口砸成一片白茫茫水幕，你收起滴水的黑伞推开校外画室木门，浓冽的松节油味夹着灌进屋的湿冷雨风扑面而来。"
            "靠巷一侧的旧木窗被狂风拍开半扇，斜雨打湿了画架边缘，连墙角那幅一向罩得严严实实的大号亚麻布画框也被风掀开了半角——暖黄射灯斜扫过去，画布暗色底纹里隐约露出一抹令人心头一震的熟悉侧影轮廓。"
            "穿浅蓝方领抽绳泡泡袖长裙、系着群青颜料围裙的徐念薇正俯身抢压画布，领口溅上几点水痕贴在冷白锁骨上，纤细雪白的右手指节不慎被老木框毛刺划出一星鲜红血珠；"
            "听见门响，她猛地反手将亚麻布按死，清冷黑眸瞬间绷紧，连半句寒暄都没有，只隔着雨气客气而疏离地盯着不请自来的你。"
        ),
    },
    {
        "id": "nianwei_midnight_clue",
        "title": "周六深夜 · 暗廊便签 · 姐姐",
        "heroine": "徐念薇",
        "summary": "近零点的主宅暗廊里，她把白天客厅沙发缝里捡到的可疑便签随手搁到窗台边，冷淡提醒你省得惹麻烦。",
        "sub_location": "主宅二楼露台暗廊",
        "privacy": "thin_wall",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周六夜里十一点四十，主宅早已熄了主灯，只余二楼转角一盏暖白壁灯投出细长光带。你端着水杯走过露台暗廊，微凉夜风裹着清冽皂香拂过脸颊。"
            "徐念薇穿着浅蓝方领抽绳居家裙抱膝坐在宽窗台暗影里，裙摆滑落露出交叠的冷白修长小腿，蝴蝶结半马尾松了些许，几缕黑发贴着雪白后颈与锁骨垂下。"
            "她细瘦冷白的指节间正夹着一张对折起毛边的米色便签纸——上头隐约抄着几个时间节点，边角还沾着一丝极淡的暖甜香水味。"
            "见你停步，她没起身，只淡淡瞥你一眼，像甩开一件不相干的琐物般把便签轻轻搁到窗台外沿——不亲近、不试探，只是懒得沾手家里这些暗流。"
        ),
    },
    # --- D. 多人同场 / 高能修罗场（3 幕）---
    {
        "id": "zhiyun_sunday_noon",
        "title": "周日午间 · 贺礼家宴 · 全员",
        "heroine": "多人同场",
        "summary": "周日家宴桌上摆着养子从外地寄回的贺礼，母亲与大嫂聊着他的战绩，只在话尾顺口客气问你学校顺不顺心。",
        "sub_location": "主宅餐厅",
        "privacy": "open_public",
        "present_actors": ["沈知韫", "徐念薇", "苏婉青"],
        "opening_outfits": {
            "沈知韫": {"outfit": "淡紫缎面居家服与露趾拖鞋", "nature": "home"},
        },
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("徐家主宅", "周日家庭午餐窗"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周日正午十二点的餐厅热雾氤氲，长桌最显眼的一角摆着一只镀金礼盒——那是徐承邺刚在深圳签下新项目后，托苏婉青带回主宅的贺礼。"
            "三缕截然不同的美人香息在席间交织：主位上穿淡紫缎面居家服的沈知韫神色从容，桌布下懒懒褪开半只露趾拖鞋，白皙细腻的足背与纤细脚踝悬在阴影里轻晃，正与苏婉青一问一答说着承邺南边的日程；"
            "身侧浅黄蕾丝短裙的苏婉青俯身替婆婆添汤，36D 饱满胸线在微紧领口下起伏，笑得温婉周到；对面的徐念薇冷白纤手握着银匙慢条斯理撇去浮油，腕骨清瘦精致，连眼皮都懒得抬。"
            "十二年来餐桌的中心话题永远属于外姓养子与集团动静，你安静坐在下首像个透明背景，直到话音落定，沈知韫才礼貌地偏过目光，顺口像问候远房晚辈般朝你开口。"
        ),
    },
    {
        "id": "duo_shen_su_tea",
        "title": "周五傍晚 · 婆媳茶局 · 母与嫂",
        "heroine": "多人同场",
        "summary": "周五请安茶席上，母亲一句漫不经心的敲打让嫂子手心微颤，浑然没把端果盘落座的你当作局内人。",
        "sub_location": "主宅一楼茶室",
        "privacy": "open_public",
        "present_actors": ["沈知韫", "苏婉青"],
        "opening_outfits": {
            "沈知韫": {"outfit": "淡紫细肩带缎面居家服、薄纱开衫与露趾拖鞋", "nature": "home"},
        },
        "presence": {
            "沈知韫": ("徐家主宅", "下班回宅常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室"),
            "苏婉青": ("徐家主宅", "周五请安窗"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周五傍晚五点，主宅一楼茶室飘着幽兰冷香与新焙乌龙茶气。下班换回淡紫细肩带缎面居家服的沈知韫倚在紫檀主椅上，薄纱开衫轻搭肩头，桌下露趾拖鞋半挂脚尖，语气平缓地随口提了一句外头新项目的资金风声。"
            "坐在下首奉茶的苏婉青穿着浅黄细肩带蕾丝短裙配白镂空开衫，雪白锁骨与耳根霎时泛起一层局促薄红，提壶斟茶的柔滑指尖微微一抖，几滴热茶险些溅出杯沿，胸前饱满的 36D 曲线随之起伏；"
            "你端着果盘进门时，沈知韫只淡然抬手示意你放下东西别打扰她们说话，浑然没把你当成听得懂桌面上机锋的人；反倒是惊慌失措的苏婉青慌忙偏头看了你一眼，无名指上的婚戒在茶雾里微微发颤。"
        ),
    },
    {
        "id": "duo_xu_su_corridor",
        "title": "周日午后 · 散场暗角 · 姐与嫂",
        "heroine": "多人同场",
        "summary": "午宴刚散，嫂子躲在二楼回廊急着回消息，一转身撞上冷眼抱臂的二姐与刚步上楼梯的你。",
        "sub_location": "主宅二楼长廊转角",
        "privacy": "thin_wall",
        "present_actors": ["徐念薇", "苏婉青"],
        "opening_outfits": {
            "徐念薇": {"outfit": "浅蓝方领抽绳居家裙", "nature": "home"},
        },
        "presence": {
            "沈知韫": ("徐家主宅", "在书房接越洋电话"),
            "徐念薇": ("徐家主宅", "周末在家"),
            "苏婉青": ("徐家主宅", "周日家庭午餐窗"),
            "徐志北": ("徐家主宅", "常住"),
        },
        "l1_body": (
            "周日下午两点一刻，家宴刚散，沈知韫进书房接越洋电话去了。你从楼梯转角步上二楼，恰好撞进一场空气骤冷的三方照面。"
            "窄长回廊的窗影里，浅黄蕾丝短裙外搭白镂空开衫的苏婉青正背对着廊口压低声音发完一条语音，刚收起手机一转身，便迎面撞上抱臂倚在画框旁的徐念薇——"
            "穿浅蓝方领抽绳居家裙的二姐冷白腕骨交叠在身前，修长手指轻叩臂弯，那双清冷黑眸连多余的遮掩都懒得给，只淡淡扫过苏婉青慌忙攥紧手机的指尖，又顺势平静地掠过刚走上来的你。"
            "苏婉青雪白锁骨与 36D 胸口瞬间涨起一片窘迫潮红，强撑着大嫂的体面礼数立在半步之外；一个懒得多管、一个急于遮掩，谁也没指望你这个平日里安静透明的弟弟会插手。"
        ),
    },
]


# Explicit game-time anchors for all 12 scenarios; no wall-clock date is used.
OPENING_TIMES = {
    'zhiyun_boardroom_summon': ('周二', '15:10'),
    'zhiyun_rain_aftermath': ('周五', '22:40'),
    'zhiyun_morning_zipper': ('周六', '08:30'),
    'wanqing_pantry_caught': ('周二', '16:40'),
    'wanqing_receipt_gambit': ('周四', '21:30'),
    'wanqing_blackout_ladder': ('周六', '14:30'),
    'nianwei_academy_corridor': ('周三', '15:20'),
    'nianwei_rain_studio': ('周四', '20:30'),
    'nianwei_midnight_clue': ('周六', '23:40'),
    'zhiyun_sunday_noon': ('周日', '12:00'),
    'duo_shen_su_tea': ('周五', '17:00'),
    'duo_xu_su_corridor': ('周日', '14:15'),
}

# Zero-filter inner thought beat [T:女主] inserted between action and dialogue (Insight-gated on Day 1)
OPENING_THOUGHTS = {
    'zhiyun_boardroom_summon': (
        '沈知韫',
        '承邺这份华南方案还是太急，得让法务先压一周……怎么是志北亲自送文件上来，陈姨办事真是越来越没分寸，让他早点回学校念书就好，公司的事别沾边。',
    ),
    'zhiyun_rain_aftermath': (
        '沈知韫',
        '老周那帮人今晚又在酒桌上试探华南线的底牌，承邺助理刚发来的语音还没听完……志北怎么这么晚还在二楼晃，平时在宅里不声不响的，催他早点回房休息便是。',
    ),
    'zhiyun_morning_zipper': (
        '沈知韫',
        '九点的早餐会可别迟了，一会儿路上还得回两封风控邮件……拉链卡着真耽误工夫，刚好志北路过，叫他顺手提一下省得再喊陈姨上楼。',
    ),
    'wanqing_pantry_caught': (
        '苏婉青',
        '糟了，他什么时候站在门外的，刚才给承邺发的那条语音他听见了多少……平日里这个小叔子闷声不响的，千万别把我的动静传到婆婆耳朵里，先客气打发过去再说。',
    ),
    'wanqing_receipt_gambit': (
        '苏婉青',
        '承邺连四十秒电话都不耐烦听完，快递盒里掉出来这张单子偏偏在志北进门时滑了出去……幸好我收得快，他平时不管外头的事，应该没看清上头写的什么。',
    ),
    'wanqing_blackout_ladder': (
        '苏婉青',
        '完了完了，凳子一歪肩带全滑下来了，屋里又闷又热偏偏撞上小叔子进门……赶紧稳住站下来整理好衣领，千万别闹出失礼的笑话。',
    ),
    'nianwei_academy_corridor': (
        '徐念薇',
        '集团公关部真是阴魂不散，连美院联展都要塞冠名牌……他怎么课后绕到这边来了，多半只是顺路，懒得费口舌解释。',
    ),
    'nianwei_rain_studio': (
        '徐念薇',
        '风把蒙布掀开那么多，他推门进来到底看清墙角那幅旧画没有……指节被木刺划得生疼，还是早点把窗户关上让他走吧，画室不适合家里人久留。',
    ),
    'nianwei_midnight_clue': (
        '徐念薇',
        '大嫂在客厅留下的便签我懒得沾手，扔在客厅怕被佣人扫了说不清……刚好志北路过，搁在窗台边提一句算仁至义尽，省得惹一身腥。',
    ),
    'zhiyun_sunday_noon': (
        '沈知韫',
        '承邺在深圳签下这个盘子倒是雷厉风行，就是性子太浮……婉青在一旁战战兢兢的，念薇又不爱说话，倒是差点忘了志北也坐在桌边，顺口问句学业吧。',
    ),
    'duo_shen_su_tea': (
        '苏婉青',
        '婆婆刚才那句进账节奏分明是冲着我敲打呢，手心全是冷汗……志北刚好端果盘进来，可婆婆连话头都没分给他，我还是赶紧稳住茶壶别露怯。',
    ),
    'duo_xu_su_corridor': (
        '徐念薇',
        '午宴刚散就躲在二楼暗角急着通风报信，大嫂这手脚也未免太急了些……志北正好上来撞见，不过这栋宅子里的事，各管各的才最省心。',
    ),
}

OPENING_PROMPTS = {
    'zhiyun_boardroom_summon': '红木桌隔开两种截然不同的世界，母亲忙着处理养子的并购案，只礼貌让你放下袋子离开。你要乖顺退出，还是借这扇关上的门打破她十二年的客套疏离？',
    'zhiyun_rain_aftermath': '雨声盖过二楼静谧，母亲迅速拢严薄纱，礼貌催你回房、目光却又落回手机里的公事语音。你要像往常一样默默退开，还是停在原地逼她第一次正视你？',
    'zhiyun_morning_zipper': '穿衣镜映出母亲毫无避嫌意识的雪白后背，她甚至没把你当成需要设防的成年男人。你要规矩拉好拉链，还是借这寸步之遥打破她理所当然的冷漠习惯？',
    'wanqing_pantry_caught': '楼上书房近在咫尺，大嫂慌忙遮掩后又换上客套周到的微笑。你要礼貌接过话头，还是顺势试探她藏在托盘餐巾下的秘密？',
    'wanqing_receipt_gambit': '丈夫的冷淡尾音尚在空气里未散，大嫂飞快按住滑出的单据，强撑客套礼数想把你打发走。你要装作没看见，还是顺势追问那张露角的回执？',
    'wanqing_blackout_ladder': '闷热停电的暗廊里，大嫂扶着柜沿摇摇欲坠、肩带滑落却仍强撑礼数。你要守礼扶稳折凳，还是趁这难得的失衡打破平日里的客套距离？',
    'nianwei_academy_corridor': '安静后廊里，二姐撕碎徐氏冠名牌后只淡淡瞥你一眼，依旧隔着干净冰冷的距离。你要识趣离开，还是迎上去戳破这层客套的陌生感？',
    'nianwei_rain_studio': '暴雨封住画室木门，二姐背手藏起渗血的冷白指节，冷淡催你早些回去。你要顺她意思关窗退让，还是停在原处不按她的客套剧本离场？',
    'nianwei_midnight_clue': '近零点的暗廊风凉人静，二姐把捡到的便签随手搁在窗台边便准备抽身。你要拿了纸条各自回房，还是开口叫住这位向来冷眼旁观的二姐？',
    'zhiyun_sunday_noon': '满桌都在谈论养子在外的风头，母亲只在话尾顺口客套问起你的学业。你要继续做那个懂事透明的小儿子，还是当场抛出一句意想不到的回应？',
    'duo_shen_su_tea': '茶席上母亲浑然没把你当局内人，只示意你放下果盘；一旁大嫂却在敲打下指尖发颤、险些洒茶。你要听话退开，还是顺手接过场面打破这层无视？',
    'duo_xu_su_corridor': '窄廊僵持、楼下书房近在咫尺，大嫂窘迫遮掩、二姐冷眼抽身。你要像透明人一样侧身让路，还是顺势开口把局势握进自己手里？',
}

OPENING_LINES = {
    'zhiyun_boardroom_summon': (
        '沈知韫',
        '她只抬眼礼貌扫过你手里的签字袋，顺手把桌上那份并购提案合拢压在红签夹下，桌下裹着超薄黑丝的脚尖在红底细跟里稳稳停住，目光已准备切回电脑屏。',
        '[calm, restrained] 怎么让你跑一趟，把袋子放外头秘书台或者搁桌角就行。[语速舒缓而客套] 下午没课也别在公司久待，待会儿还有风控会；卡里生活费不够直接跟陈姨说，公司的事不用你操心。',
    ),
    'zhiyun_rain_aftermath': (
        '沈知韫',
        '她听见脚步声立刻把滑落肩头的薄纱开衫拢严，手中冰方巾顺势搁回瓷盘，茶几上亮屏的手机正跳出工作语音提醒，她隔着暖黄灯影朝你客气而平淡地抬了抬眼。',
        '[tired sigh, restrained] 这么晚了怎么还没睡？外头雨大，走廊风凉，倒完水就早点回房吧。[语调礼貌却疏离] 明早有课别熬夜，客厅这儿我自己收拾就行，不用站门口守着。',
    ),
    'zhiyun_morning_zipper': (
        '沈知韫',
        '她在穿衣镜里淡然瞥你一眼，单手松松拨开贴在冷白后颈上的几缕乌发，目光已转向梳妆台上亮着日程提醒的手机屏，仿佛身后站着的仍是当年那个半大孩子。',
        '[matter-of-fact, calm] 刚好路过？把门虚掩上，念薇还在隔壁睡呢。[语调平淡如交代琐事] 昨晚落了枕够不着后背拉链，过来顺手帮妈提一下，九点前我得赶去早餐会。',
    ),
    'wanqing_pantry_caught': (
        '苏婉青',
        '她飞快理平肩头滑落的白镂空开衫，遮住托盘餐巾下那截露角的手机，端起刚切好的冰梨碟朝你弯起桃花眼露出挑不出毛病的周到微笑，胸前绷紧的抽褶却随急促呼吸微微起伏。',
        '[flustered, polite] 呀……志北，你怎么走路这么轻，倒吓我一跳。[soft, restrained] 妈刚回楼上书房歇着，我顺手切了点雪梨准备送上去，茶水间人挤，你倒完水先回屋歇着吧。',
    ),
    'wanqing_receipt_gambit': (
        '苏婉青',
        '她指尖极快地将那张露角的回执折回手包边沿，顺手替你把物业授权书收好，披肩滑落半寸露出细腻锁骨，面上却迅速挂起客套得体的大嫂浅笑。',
        '[polite, slight tension] 辛苦你大老远跑这一趟送物业单，承邺在深圳忙项目，家里这些琐事总得麻烦主宅转一手。[soft, restrained] 茶有点烫，你喝一口暖暖身子就早些回去吧，晚了路上不好走。',
    ),
    'wanqing_blackout_ladder': (
        '苏婉青',
        '她双手死死抓着顶柜木沿不敢乱动，脚尖在微微摇晃的折凳上绷得雪白发紧，滑落臂弯的细肩带没法伸手去拉，回头撞见你时桃花眼里满是窘迫与强撑礼数的局促。',
        '[gasp, flustered] 呀！凳子晃了——志北，麻烦你快帮嫂子在底下把凳腿抵一下！[breathless, embarrassed] 突然停电屋里太闷，我本来想自己够应急灯的，别、别抬头看，先帮我扶稳……',
    ),
    'nianwei_academy_corridor': (
        '徐念薇',
        '她将撕成两半的商业冠名卡随手折进掌心，转过身安静瞥了你一眼，纤细冷白的手指轻轻理了理复古长裙袖口，神色干净而疏离，没有半点多余寒暄。',
        '[quiet, clear] 课后路过？[cool, slight pause] 展厅前头吵，我只是出来透口气。如果妈问起联展赞助的事，不用替我传话，徐家的名头我不打算借。',
    ),
    'nianwei_rain_studio': (
        '徐念薇',
        '她一手按住被狂风掀角的旧亚麻画布，另一只渗出血珠的冷白纤手迅速背到围裙后藏起来，浓睫黑眸扫过你滴水的雨伞，神色紧绷而礼貌地保持着距离。',
        '[startled, tight] 先把门掩上，雨斜进画架里了。[quiet, distant] 墙角那张不过是废稿……伞放门边铁桶就行，画室里味重又冷，雨小一点你就早点回主宅吧。',
    ),
    'nianwei_midnight_clue': (
        '徐念薇',
        '她把那张对折便签轻轻搁在窗台外沿，拢了拢浅蓝居家裙的裙摆，冷白修长的手指搭回膝头，抬眸望过来时黑眸清冽平静，丝毫没有深谈的意思。',
        '[quiet, clear] 白天在客厅沙发缝里捡到的，沾着大嫂常用的香水味。[cool, slight pause] 我懒得管宅子里这些弯弯绕，顺路搁这儿提一句，你要不要转给妈随你便，我回房了。',
    ),
    'zhiyun_sunday_noon': (
        '沈知韫',
        '她端庄地扫过餐桌一角那只镀金礼盒，刚和苏婉青交代完两句承邺深圳项目的近况，落座后才似忽然想起般，朝下首安静坐着的你礼貌抬了抬眼。',
        '[calm, polite] 承邺在外头拼得紧，这次拿下的盘子倒还算稳妥，婉青回头记得替我带句话让他注意作息。[语调平和却客套] 对了志北，这周在学校还顺心吗？缺什么直接跟陈姨报一声就行。',
    ),
    'duo_shen_su_tea': (
        '沈知韫',
        '沈知韫轻吹茶沫温凉地扫过苏婉青微颤的指尖，顺手对你摆了摆手示意放下果盘，浑然没打算让小儿子听见大房的公事机锋；苏婉青则死死攥着茶壶柄，脸色发白地偷瞥了你一眼。',
        '[calm, restrained] 婉青手稳些，不过随口问问承邺在南边的进账节奏，慌什么。[语调平淡地转向你] 志北，果盘放边几就行，茶室里聊几句家务事，你先回楼上看书吧。',
    ),
    'duo_xu_su_corridor': (
        '徐念薇',
        '徐念薇抱臂倚在画框旁静静抬眼，苏婉青则慌忙把亮屏手机藏进开衫袖口，雪白胸口急促起伏，强撑礼数站在原地；两人都没指望平日里沉默透明的你会开口。',
        '[quiet, clear] 午宴刚散，走廊窄，我就不站在这儿碍大嫂发消息了。[cool, slight pause] 志北，楼下书房门没关严，我先回画室收拾东西，你们随意。',
    ),
}

# 全部 12 幕 Option B 严格遵守日常态 lore.命名锁（礼仪/照料/递物/协作接触，零越界擦边）；
# Option C 校准为「被忽视十二年后的骤然破壁试探」而非开局即霸总强推
OPENING_CHOICES = {
    'zhiyun_boardroom_summon': (
        '把签字袋轻轻放上红木桌角却没立刻转身，顺口问一句大哥那份方案是不是又卡在风控上了',
        '依言把签字袋妥帖放在桌角归齐，顺手把她手边冷掉的茶杯换上一杯温热红茶再准备退开',
        '没有顺从退回门外，而是绕过桌角停在她椅侧半步处，目光定在逆光下那截雪白锁骨上，轻声问妈这十二年是不是永远只会打发我回去念书',
    ),
    'zhiyun_rain_aftermath': (
        '没有顺口回房，反倒在门廊边停住脚步，淡淡问一句这么晚了大哥助理还在发语音，是外头项目出了什么事吗',
        '把手里倒好的温水稳稳搁到她右手边茶几上，顺手从抽屉取出干净干毛巾与创可贴留在矮凳边沿',
        '没按她客套的嘱咐转身回房，而是走进暖黄灯影蹲在矮榻前半步外，抬头静静锁住她骤然收紧的丹凤眼，低声说妈每次都只让我回房，今天连看一眼都不行吗',
    ),
    'zhiyun_morning_zipper': (
        '倚在门框边不急着上前，顺口淡淡问一句早餐会是不是又要替大哥那边铺路',
        '规矩走上前两指捏住拉链头替她稳稳拉到顶，再从衣架取下外搭西装递到她手边',
        '反手将套房门轻轻虚掩隔绝走廊，站到穿衣镜后极近处替她提拉链时，指背若有似无擦过她微凉后颈的碎发，在镜中直直迎上她微滞的视线',
    ),
    'wanqing_pantry_caught': (
        '目光在托盘餐巾下露出一角的手机边沿停顿两秒，随口问大嫂是不是大哥又催得紧、连回宅喝茶都不消停',
        '自然接过她险些端歪的雪梨果盘稳稳摆上台面，顺手递过一张干餐巾纸让她擦净指尖梨汁',
        '没有顺她客套话退回客厅，反而顺手带上半扇磨砂玻璃门，停在流理台半步外盯着她无名指上的婚戒低声问，嫂子平时这么周到，怎么一见我就急着赶人',
    ),
    'wanqing_receipt_gambit': (
        '目光平静掠过她手包边沿那截纸角，顺口淡淡问一句大哥是不是又把外地的琐事全丢给了公寓这边',
        '礼貌接过热花茶道谢，顺手把沙发扶手上的薄毯理好递到她手边让她挡挡夜里冷气',
        '没有接她客套送客的话头，反而放下茶杯在她身侧半步处落座，盯着那枚冰凉婚戒轻声问，嫂子连我递张单子都要藏着掖着，大哥平时就是这么让你守空房的吗',
    ),
    'wanqing_blackout_ladder': (
        '先站定出声稳住她别慌，顺口问物业说停电多久、大哥那边有没有派助理照应',
        '大步上前双脚抵紧折凳腿帮她扶稳，等她安全踩回地面后再伸手替她把顶柜里的应急灯取下来',
        '大步上前抵住折凳腿的同时伸手稳稳托住她发颤的腰侧将人扶下地面，在闷热暗影里没有立刻松手，垂眸迎上她骤然泛红慌乱的桃花眼',
    ),
    'nianwei_academy_corridor': (
        '停在廊口淡淡扫过她手里撕碎的冠名牌，平静说自己同样讨厌徐家那套表面文章，没打算替谁传话',
        '递过随手买的两瓶冰苏打水，把她手边散落的碎纸片顺手收进廊角垃圾桶，表态不打扰她布展',
        '没有顺着她的冷淡转身走开，而是往前迈近半步停在展板阴影边缘，盯着她微冷的瓜子脸低声问，同住十二年，二姐平时连正眼看我一眼都嫌费神吗',
    ),
    'nianwei_rain_studio': (
        '目光掠过墙角被她死死压住的亚麻布边角，装作随口问那幅旧画是不是很怕淋湿、怎么这么紧张',
        '立刻搁下雨伞大步上前把拍开的旧木窗关紧扣上插销，再取出随身纸巾与创可贴放到调色桌边',
        '先顺手扣上被风吹开的旧木窗，转回身却没有按她催促离开，而是停在画架前半步处盯着她背在身后的手，低声说手都划出血了还急着赶我走',
    ),
    'nianwei_midnight_clue': (
        '拿起窗台边那张便签扫过字迹，淡淡问二姐既然向来不管家里的事，怎么偏偏顺手留给了我',
        '把便签折好妥善收进衣袋，顺手取过廊椅上搭着的薄披毯递给她，提醒夜深风凉早点回房休息',
        '在她准备抽身回房的瞬间伸手轻按住窗台木沿截住半步距离，低声盯着她清冷的黑眸问，二姐把纸条随手一丢就想走，是真觉得我什么都看不懂吗',
    ),
    'zhiyun_sunday_noon': (
        '放下筷子淡淡接过母亲的客套话头，不冷不热回一句学校无聊得很，反问大哥深圳那盘子是不是真那么稳',
        '礼貌答了声还好，顺手拎起热茶壶依次替母亲、二姐和嫂子续满热茶，温和缓和餐桌气氛',
        '迎着母亲客套的目光微微一笑，桌下不动声色挪近半寸，用鞋尖极轻地碰过阴影里那只半悬的露趾拖鞋边沿，静看她端庄神色裂出一瞬惊悸',
    ),
    'duo_shen_su_tea': (
        '把果盘放上边几后没立刻上楼，平静插话问一句南边资金真那么紧吗、把嫂子吓成这样',
        '先稳稳接过苏婉青微晃的茶壶替母亲与嫂子各自续满热茶，温和打圆场说先喝口茶别烫着手',
        '没有听话退回楼上，反而直接在苏婉青身侧空位落座，指背借接茶壶的空档极轻擦过她发凉微颤的手背安抚，抬眼迎上母亲骤然沉下来的审视目光',
    ),
    'duo_xu_su_corridor': (
        '停在廊中淡淡扫过两人神色，顺着二姐的话头半开玩笑问大嫂是不是在跟大哥汇报午宴菜单',
        '温和打圆场说是自己托大嫂顺道带口信，顺手递过刚从楼下捎上来的温水杯先把僵持气氛岔开',
        '没有像透明人般侧身让路，而是稳稳停在两人中间半步挡住二姐冷淡的视线，低声替僵在原地的嫂子解围，同时抬眸直视二姐的清冷黑眸',
    ),
}

# 差异化首环委托：按 12 幕主题自然分配 积分 / 商业嗅觉 / 对应女主好感（均严格高于初始面板值）
OPENING_TASKS = {
    'zhiyun_boardroom_summon': {
        'title': '顶层交锋',
        'target': '系统宿主',
        'attr': '商业嗅觉',
        'value': 6,
        'tier': 'small',
        'item_desc': '黑曜石袖扣对盒',
    },
    'zhiyun_rain_aftermath': {
        'title': '雨夜微澜',
        'target': '沈知韫',
        'attr': '好感',
        'value': 58,
        'tier': 'small',
        'item_desc': '苏绣真丝手帕',
    },
    'zhiyun_morning_zipper': {
        'title': '晨光衣镜',
        'target': '系统宿主',
        'attr': '积分',
        'value': 6,
        'tier': 'small',
        'item_desc': '珍珠母贝领夹',
    },
    'wanqing_pantry_caught': {
        'title': '偏厅暗影',
        'target': '苏婉青',
        'attr': '好感',
        'value': 43,
        'tier': 'small',
        'item_desc': '青瓷冰裂纹小果叉',
    },
    'wanqing_receipt_gambit': {
        'title': '空房投石',
        'target': '系统宿主',
        'attr': '商业嗅觉',
        'value': 5,
        'tier': 'small',
        'item_desc': '手工冷制桂花皂',
    },
    'wanqing_blackout_ladder': {
        'title': '闷热微光',
        'target': '苏婉青',
        'attr': '好感',
        'value': 42,
        'tier': 'small',
        'item_desc': '便携复古小夜灯',
    },
    'nianwei_academy_corridor': {
        'title': '后廊交锋',
        'target': '徐念薇',
        'attr': '好感',
        'value': 33,
        'tier': 'small',
        'item_desc': '手工装帧冷压水彩本',
    },
    'nianwei_rain_studio': {
        'title': '蒙布一角',
        'target': '徐念薇',
        'attr': '好感',
        'value': 34,
        'tier': 'small',
        'item_desc': '黄铜调色画刀套组',
    },
    'nianwei_midnight_clue': {
        'title': '暗廊手牌',
        'target': '系统宿主',
        'attr': '积分',
        'value': 5,
        'tier': 'small',
        'item_desc': '银质细笔夹',
    },
    'zhiyun_sunday_noon': {
        'title': '同席暗流',
        'target': '系统宿主',
        'attr': '积分',
        'value': 6,
        'tier': 'small',
        'item_desc': '银杏叶金属餐巾扣',
    },
    'duo_shen_su_tea': {
        'title': '茶席暗涌',
        'target': '苏婉青',
        'attr': '好感',
        'value': 43,
        'tier': 'small',
        'item_desc': '釉白瓷小茶匙',
    },
    'duo_xu_su_corridor': {
        'title': '回廊照面',
        'target': '徐念薇',
        'attr': '好感',
        'value': 33,
        'tier': 'small',
        'item_desc': '亚麻画稿收纳袋',
    },
}


def _validate_scenario(sc: dict) -> None:
    p = sc["presence"]
    for name in ("沈知韫", "徐念薇", "苏婉青", "徐志北"):
        if name not in p:
            raise ValueError(f"剧本 {sc['id']} 缺少 presence: {name}")
    loc, reason = p["苏婉青"]
    if re.search(r"主宅|别墅|徐家", loc) and not re.search(
        r"请安|午餐|周日|周五|周二|看望|家宴|叫来|指令", reason
    ):
        raise ValueError(f"剧本 {sc['id']} 苏婉青在主宅但事由不像看望窗: {reason}")
    player_loc = p["徐志北"][0]
    present = list(sc.get("present_actors") or [])
    for actor in present:
        if actor not in p or p[actor][0] != player_loc:
            raise ValueError(f"剧本 {sc['id']} present_actors({actor}) 与主角地点({player_loc})不符")
    opening_outfits = sc.get("opening_outfits")
    if opening_outfits is not None:
        if not isinstance(opening_outfits, dict):
            raise ValueError(f"剧本 {sc['id']} opening_outfits 须为字典")
        for h_name, spec in opening_outfits.items():
            if h_name not in ("沈知韫", "徐念薇", "苏婉青") or h_name not in present or not isinstance(spec, dict):
                raise ValueError(f"剧本 {sc['id']} opening_outfits 对象无效: {h_name}")
            o_text = str(spec.get("outfit") or "").strip()
            o_nature = str(spec.get("nature") or "").strip()
            if not 0 < len(o_text) <= 64 or o_nature not in ("home", "outer"):
                raise ValueError(f"剧本 {sc['id']} opening_outfits 配置无效: {h_name}")


def list_scenarios() -> list[dict]:
    """Return frontend/CLI-friendly metadata cards for all 12 opening scenarios."""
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
    thought_pair = OPENING_THOUGHTS.get(chosen['id'])
    starter_task = copy.deepcopy(OPENING_TASKS[chosen['id']])
    messages = [
        {'kind': 'narration', 'speaker': '', 'text': chosen['l1_body']},
        {'kind': 'action', 'speaker': speaker, 'text': action},
    ]
    if thought_pair:
        thought_speaker, thought_text = thought_pair
        messages.append({'kind': 'thought', 'speaker': thought_speaker, 'text': thought_text})
    messages.append({'kind': 'dialogue', 'speaker': speaker, 'text': line})
    chosen.update(
        clock={'day': 1, 'time': clock},
        weekday=weekday,
        starter_task=starter_task,
        messages=messages,
        decision={
            'prompt': OPENING_PROMPTS.get(chosen['id'], '此刻，你准备怎么回应？'),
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
    opening_outfits = chosen.get('opening_outfits') or {}
    if isinstance(opening_outfits, dict) and opening_outfits:
        now_min = save_store._clock_abs_minutes(chosen['clock'])
        attire_map = intl.setdefault('attire', save_store.default_intimate()['attire'])
        present_set = set(chosen.get('present_actors') or ())
        for h_name, spec in opening_outfits.items():
            if h_name not in save_store.HEROINES or h_name not in present_set or h_name not in presence or not isinstance(spec, dict):
                raise rr.RoundError('序幕穿搭对象无效')
            o_text = str(spec.get('outfit') or '').strip()
            o_loc = str((presence.get(h_name) or {}).get('location') or '').strip()
            o_nature = str(spec.get('nature') or '').strip()
            if now_min is None or not 0 < len(o_text) <= 64 or not 0 < len(o_loc) <= 24:
                raise rr.RoundError('序幕穿搭、时钟或地点无效')
            if o_nature not in ('home', 'outer'):
                raise rr.RoundError('序幕穿搭类型无效')
            att_slot = attire_map.setdefault(h_name, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            att_slot.update(
                outfit=o_text,
                outfit_ctx={
                    'text': o_text,
                    'nature': o_nature,
                    'day': now_min // 1440 + 1,
                    'min': now_min,
                    'loc': o_loc,
                },
            )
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
    files[save_store.PHONE_STORE_PATH] = rr._json(save_store.default_phone_store())
    revision = rr._revision(files)
    receipt = {'request_id': ident, 'revision': revision, 'round': 1, 'state_version': 1, 'status': 'committed', 'replayed': False}
    files[rr.META] = rr._json({'version': 1, 'sequence': 1, 'receipts': {ident: {'payload_hash': rr._digest(rr._json(chosen)), 'receipt': receipt}}})
    store._commit_files(files)
    epoch_path = store._path('.round-runtime/save-epoch.json')
    if not epoch_path.is_file():
        rr._atomic(epoch_path, rr._json({'version': 1, 'epoch': uuid.uuid4().hex, 'request_id': ident}))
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
            if cleaner.server_running(port=port):
                print('❌ 本地服务正在运行，请先停止服务或在网页端「档案室」中操作。')
                return 1
            if (BASE_DIR / cleaner.TX).exists():
                raise RuntimeError('检测到未完成的新档清理事务（.round-runtime/reset-journal.json），请先运行 `python3 存档清理器.py --recover`')
            if reroll:
                files = store._files()
                data = json.loads(files.get('data.json') or b'{}')
                actions = int((data.get('interaction') or {}).get('actions') or 0)
                if actions > 0:
                    raise rr.ConflictError(f'当前存档已有 {actions} 次正式行动，禁止直接重摇；请使用 存档清理器.py 重开')
                cleaner._reset_files(BASE_DIR, keep_backup=False, request_id=request_id, scenario_id=scenario_id, reroll_only=True)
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
    parser = argparse.ArgumentParser(description='深渊天平 · 12幕序幕盲盒/自选初始化工具（P2 自包含存档版）')
    parser.add_argument('--list', action='store_true', help='列出全部 12 个开局场景卡片')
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
    print(' 初始锚点开局工具（P2 自包含存档 · 12 幕池）')
    print('=======================================')
    return randomize_start(seed=args.seed, scenario_id=args.scenario, reroll=args.reroll, port=args.port)


if __name__ == "__main__":
    sys.exit(main())
