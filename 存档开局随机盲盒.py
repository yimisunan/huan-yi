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
        "title": "周二午后 · 顶层传唤 · 母亲",
        "heroine": "沈知韫",
        "summary": "董事会刚散，她驳回养子激进提案后突然内线传唤你，桌面压着带经手痕迹的风控边角函。",
        "sub_location": "顶层董事长办公室",
        "privacy": "locked_private",
        "present_actors": ["沈知韫"],
        "presence": {
            "沈知韫": ("公司", "工作日午后在总部主持董事会"),
            "徐念薇": ("大学", "工作日在美院读研"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("公司", "午后被内线叫到顶层办公室"),
        },
        "l1_body": (
            "周二下午三点十分，集团总部顶层刚散了董事会，走廊还残留着高管离场后的沉寂，你推开厚重实木门，冷调幽兰与纸墨气味立刻迎面压来。"
            "红木长桌正中压着一份被朱笔直接否决的激进并购提案，最上头却单独抽出了一页你前两天顺手托渠道截下来的边角风控函。"
            "沈知韫仍穿着白修身七分袖深V衬衫与黑色高腰开叉包臀短裙，饱满胸线把前襟两粒纽扣撑出微紧弧度，雪白颈线在落地窗逆光下冷艳得逼人；"
            "桌案下方，她裹着超薄黑丝的修长双腿交叠着，红底尖头高跟鞋松挂在白腻足背边轻点地毯，半点没有疲态，倒像早已布好局等着审你的执棋人。"
            "十二年来她总把公开场合的体面与长子席位留给外姓养子，把你按在阴影里懂事；此刻她隔着宽大红木桌居高临下审视过来，你心底却只掠过一丝冰冷的念头——真想看看这张完美无瑕的母亲神像，被亲生儿子扯裂时是什么模样。"
        ),
    },
    {
        "id": "zhiyun_rain_aftermath",
        "title": "周五雨夜 · 主宅归宅 · 母亲",
        "heroine": "沈知韫",
        "summary": "暴雨夜她应酬老股东归来，卸了职场战袍靠在二楼小客厅，拿冰方巾轻压磨红的脚踝。",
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
            "周五夜里十点四十，急雨把二楼落地窗敲得一片水雾迷离，你下楼倒水经过小客厅，一阵混着极淡酒意与冷调幽兰的温润香气顺着半敞的木门漫了出来。"
            "刚应付完老股东饭局回宅的沈知韫已经换上淡紫细肩带缎面居家上衣与绣花薄纱开衫，暖黄落地灯下，薄纱顺着圆润肩头滑落半寸，露出冷白锁骨与微泛红晕的耳后肌肤；"
            "她微蜷着长腿靠在矮榻边，手里正捏着包了冰块的湿方巾轻压左脚脚踝内侧——那里被穿了一晚的细跟鞋带磨出一道浅红印子，白皙细腻的足背与微红脚趾在暖灯里晃得人眼热。"
            "平日里连一丝衣褶都不肯乱的代掌女董事长，此刻只在亲生儿子眼皮底下卸下一寸铠甲，让你脚步不自觉停在门廊边，视线死死锁住那截微红纤细的脚踝。"
        ),
    },
    {
        "id": "zhiyun_morning_zipper",
        "title": "周六清晨 · 套房门廊 · 母亲",
        "heroine": "沈知韫",
        "summary": "周六早间她换好职业套裙准备赴慈善早餐会，后背隐形拉链卡住，顺口叫过门外的你搭把手。",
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
            "她昨晚落枕似地微蹙着眉反手够了两下没拉动，抬眸在镜面里精准撞上你的视线，眉梢微挑，像支使半大孩子般自然冲你扬了扬下巴。"
            "她理所当然地把后背交给二十岁的亲生儿子，仿佛你仍是十二年前那个任她安排的小孩；一墙之隔便是隔壁房门，镜中她冷白的后颈却近得让人指尖发紧。"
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
            "可不过两秒，她已稳住呼吸端起果盘朝你弯起眼尾，娇柔表象底下全是飞速权衡的警惕。"
            "刚才她反扣手机时，左手无名指那枚冰凉钻戒在流理台顶灯下闪过一道刺眼白光——徐承邺占了你十二年的长子位置，连这栋宅子里温软周到的女眷，也戴着他的戒指替他暗中传话。"
        ),
    },
    {
        "id": "wanqing_receipt_gambit",
        "title": "周四深夜 · 公寓试棋 · 嫂子",
        "heroine": "苏婉青",
        "summary": "她刚挂完丈夫不足一分钟的冷漠来电，浴后穿着碎花睡裙，不动声色把一张异常回执推向你。",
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
            "周四夜里九点半，你按门铃进顶层公寓交一份代收的物业授权书，客厅落地窗外霓虹流淌，室内只亮着一盏暖橘边灯，刚沐浴完的暖甜沐浴露香气漫在微凉空气里。"
            "苏婉青刚把手机面朝下搁回茶几——前一秒免提里徐承邺匆匆撂下的冷淡尾音还没散尽。她没有半分哭诉委屈，反而眼尾透着看透一切的清冷，只穿一袭浅黄碎花吊带睡裙坐在米白沙发外侧，细腻肩带在雪白肩头勒出柔嫩浅痕；"
            "她微微俯身替你斟上热花茶，36D 饱满弧度把轻薄碎花领口撑出一道晃眼的雪白深沟，另一只白软小手却顺势把一张从快递礼盒夹层滑出的外地会所与项目回执，轻轻推到了你手边半寸处。"
            "她推来回执的左手无名指仍套着徐承邺的婚戒，可在这间被丈夫冷落成空巢的顶层公寓里，深夜唯一坐在她对面的却是小叔子——一股隐秘而阴暗的掠夺快感悄然浮上心头。"
        ),
    },
    {
        "id": "wanqing_blackout_ladder",
        "title": "周六午后 · 停电偶遇 · 嫂子",
        "heroine": "苏婉青",
        "summary": "楼层检修临时停电半小时，闷热午后她踩折凳够顶柜应急灯时脚下一滑，正好撞见进门的你。",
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
            "周六下午两点半，公寓楼层线路临时检修停了半小时电，空调停转后室内闷热静谧，你拎着主宅捎来的汤盅与备用充电宝推开虚掩的玄关门，刚走到储物廊口便听见一声压不住的惊呼。"
            "苏婉青正踩在折凳上踮脚够顶柜里的应急灯，米白蝴蝶结凉拖猛地一滑，折凳腿跟着歪了半寸！她急忙双手死死扶住木柜边沿稳住身形，浅黄碎花吊带睡裙因大幅抬臂紧绷上移，露出一双匀称雪白的小腿与微颤腿弯；"
            "右侧细肩带顺势滑到圆润臂弯，薄汗浸出微光的锁骨下，极其丰盈沉甸的 36D 胸乳正隔着轻薄睡裙贴在柜沿剧烈起伏。她回头撞上你的视线，脸颊连同雪白胸口瞬间红透。"
            "她慌乱抓紧柜沿的指间仍亮着那枚婚戒，闷热停电的私密储物廊里只有你与大嫂两人，她泛红求助的模样彻底撕开了主宅里那层拘谨礼数。"
        ),
    },
    # --- C. 徐念薇主场（3 幕）---
    {
        "id": "nianwei_academy_corridor",
        "title": "周三午后 · 美院后廊 · 姐姐",
        "heroine": "徐念薇",
        "summary": "她刚冷脸拒掉借徐氏冠名的展厅赞助牌，转身便一针见血戳破你方才在廊外暗中周旋的藏锋。",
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
            "周三下午三点二十，艺术学院联展布展间隙，展厅主区人声嘈杂，你拐进通往储画间的安静后廊，松节油与清爽皂香混着穿堂风迎面掠过。"
            "徐念薇独自站在高窗投下的冷白光影里，一身浅蓝高领复古长裙衬出纤瘦腰线与修长天鹅颈，白蕾丝尖头高跟鞋轻踩水磨石地面，蝴蝶结高扎半马尾下散落两缕黑发贴在冷白后颈；"
            "她那双白皙纤柔的玉手正慢条斯理将一张写着“徐氏集团特别鸣谢”的商业冠名卡对折撕成两半，细瘦腕骨在动作间透出清冷锋芒。"
            "听见你的脚步声，她没有半点意外，偏过瓜子脸，那双总像能看透人心的黑眸直直锁住了你——刚才你在展厅外三言两语把系里负责人打发走的老练模样，显然全落进了她眼里。"
            "全宅上下人人都习惯了你装出的温顺无害，唯有这位清冷孤高的二姐，总能隔着人群一眼刺穿你的伪装——那份被彻底看透的刺痛，反倒激起想拉她一同坠落的隐秘躁动。"
        ),
    },
    {
        "id": "nianwei_rain_studio",
        "title": "周四雨夜 · 画室旧画 · 姐姐",
        "heroine": "徐念薇",
        "summary": "暴雨拍开老旧画室木窗，险些浇湿墙角蒙布旧画，她抢救画框时冷白指节划出血珠被你撞见。",
        "sub_location": "校外私人画室",
        "privacy": "locked_private",
        "present_actors": ["徐念薇"],
        "presence": {
            "沈知韫": ("徐家主宅", "常住"),
            "徐念薇": ("工作室", "工作日傍晚在画室作画"),
            "苏婉青": ("市中心顶层公寓", "常住"),
            "徐志北": ("工作室", "雨夜来送伞看望"),
        },
        "l1_body": (
            "周四晚八点半，暴雨把老街巷口砸成一片白茫茫水幕，你收起滴水的黑伞推开校外画室木门，浓冽的松节油味夹着灌进屋的湿冷雨风扑面而来。"
            "靠巷一侧的旧木窗被狂风拍开半扇，斜雨打湿了画架边缘，连墙角那幅一向罩得严严实实的大号亚麻布画框也被风掀开了半角——暖黄射灯斜扫过去，画布暗色底纹里隐约露出一抹令人心头一震的熟悉侧影轮廓。"
            "穿浅蓝方领抽绳泡泡袖长裙、系着群青颜料围裙的徐念薇正俯身抢压画布，领口溅上几点水痕贴在冷白锁骨上，纤细雪白的右手指节不慎被老木框毛刺划出一星鲜红血珠；"
            "听见门响，她猛地反手将亚麻布按死，耳尖颈侧迅速绷出一抹戒备的红。"
            "冷白玉肌溅着雨珠、指节渗出血色，平日里最滴水不漏的高岭之花此刻竟为了遮掩一幅旧画露出罕见的慌乱，让你目光不由自主钉死在她微微发红的耳尖上。"
        ),
    },
    {
        "id": "nianwei_midnight_clue",
        "title": "周六深夜 · 暗廊抛雷 · 姐姐",
        "heroine": "徐念薇",
        "summary": "近零点的主宅暗廊里，她抱膝坐在窗台边，随手把白天客厅沙发缝里捡到的可疑便签弹给你。",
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
            "她细瘦冷白的指节间正夹着一张对折起毛边的米色便签纸——上头隐约抄着几个集团项目简称与时间节点，边角还沾着一丝极淡的暖甜香水味。"
            "见你停步，她没起身，只抬眸淡淡瞥了你一眼，屈指把那张便签轻轻弹落到你面前的窗台木沿上。"
            "深夜暗廊里一墙之隔便是主宅卧房，她明知那张便签牵扯着大嫂与徐承邺的暗线，却不交给母亲、偏偏抛给你——像一场只属于你们姐弟两人的隐秘试探。"
        ),
    },
    # --- D. 多人同场 / 高能修罗场（3 幕）---
    {
        "id": "zhiyun_sunday_noon",
        "title": "周日午间 · 贺礼家宴 · 全员",
        "heroine": "多人同场",
        "summary": "周日家宴桌上摆着养子从外地寄回的挑衅贺礼，三美同席各怀心思，母亲笑着把话头抛给了你。",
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
            "周日正午十二点的餐厅热雾氤氲，长桌一角却突兀摆着一只镀金礼盒——那是徐承邺刚在深圳拿下新盘子后，托苏婉青带回主宅的所谓贺礼。"
            "三缕截然不同的美人香息在席间交织：主位上穿淡紫缎面居家服的沈知韫连盒带都没碰，丹凤眼微弯带着从容威仪，桌布下却已懒懒褪开半只露趾拖鞋，白皙细腻的足背与纤细脚踝悬在阴影里轻晃；"
            "身侧浅黄蕾丝短裙的苏婉青俯身替婆婆添汤，36D 饱满胸线在微紧领口下起伏，笑得温婉周到，眼尾却藏着一丝拿不准婆婆深浅的忐忑；"
            "对面的徐念薇冷白纤手握着银匙慢条斯理撇去浮油，腕骨清瘦精致，黑眸冷淡地将满桌暗流尽收眼底。沈知韫唇角微扬，忽然把目光落回刚走近餐桌的你身上。"
            "十二年来外姓养子送来的挑衅总摆在主桌最显眼的位置，母亲从容掌控全局、大嫂戴着婚戒小心周旋、二姐冷眼旁观——而这一桌各怀鬼胎的体面，正等着你亲手落子。"
        ),
    },
    {
        "id": "duo_shen_su_tea",
        "title": "周五傍晚 · 婆媳茶局 · 母与嫂",
        "heroine": "多人同场",
        "summary": "周五请安茶席上，母亲漫不经心一句敲打让嫂子手心微颤，矮几下她的膝盖不经意碰上了你。",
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
            "周五傍晚五点，主宅一楼茶室飘着幽兰冷香与新焙乌龙茶气。下班换回淡紫细肩带缎面居家服的沈知韫倚在紫檀主椅上，薄纱开衫轻搭肩头，桌下露趾拖鞋半挂脚尖，语气平缓地随口提了一句外头新并购项目的现金流风声。"
            "坐在下首奉茶的苏婉青穿着浅黄细肩带蕾丝短裙配白镂空开衫，雪白锁骨与耳根霎时泛起一层局促薄红，提壶斟茶的柔滑指尖微微一抖，几滴热茶险些溅出杯沿，胸前饱满的 36D 曲线随之起伏；"
            "你恰好端着点心碟落座在她身侧，矮茶几阴影下，她隔着轻薄裙摆微凉发紧的膝盖竟不自觉轻轻碰了碰你的裤腿，水润桃花眼飞快朝你递来一记求救似的微光。"
            "她无名指上的婚戒在茶雾里微微发颤，一边是端坐主位掌控一切的生母，一边是矮几阴影下悄悄贴近你裤腿求助的大嫂，荒谬而滚烫的禁忌感瞬间弥漫整间茶室。"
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
            "穿浅蓝方领抽绳居家裙的二姐冷白腕骨交叠在身前，修长手指轻叩臂弯，那双清冷黑眸连多余的遮掩都懒得给，只淡淡扫过苏婉青慌忙攥紧手机的指尖，又顺势抬眼望向刚走上来的你。"
            "苏婉青雪白锁骨与 36D 胸口瞬间涨起一片窘迫潮红，进退两难地立在半步之外，三个人把这条静悄悄的走廊堵得水泄不通。"
            "苏婉青攥紧手机的指节上婚戒刺眼，徐念薇清冷的视线正落在你身上——两个身份截然不同的女人同时卡在窄廊里，把破局与拿捏的主动权全推到了你脚边。"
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
        '华东那条暗口子我早埋了反担保锁着，他竟抢在秘书处前头把风声截下来递到桌角……十二年狠心把亲生儿子推远护在暗处，如今他长成这副沉得住气的模样，我竟既欣慰，又隐隐发怵。',
    ),
    'zhiyun_rain_aftermath': (
        '沈知韫',
        '老周那帮老狐狸今晚又拿明年二十一岁终审阴阳怪气……脚踝磨得生疼，本想独自喘口气，偏偏撞见他下楼。十二年亏欠他太多，看他站门边默不作声的眼神，明明该催他早点回房，心口却先软了半截。',
    ),
    'zhiyun_morning_zipper': (
        '沈知韫',
        '不过叫亲生儿子帮着拉一下后背拉链，有什么好别扭的……可镜子里他迈步过来那股沉静压迫感是怎么回事，视线全落在我后颈和背脊上；隔壁念薇还在房里，我怎么反倒先屏住了呼吸。',
    ),
    'wanqing_pantry_caught': (
        '苏婉青',
        '糟了，他什么时候站在门外的，刚才给承邺发的那条语音他听见了多少……人人都说这个小叔子温顺好糊弄，可他盯着我无名指婚戒那一眼安静得发冷，我连端果盘的指尖都在发紧。',
    ),
    'wanqing_receipt_gambit': (
        '苏婉青',
        '徐承邺连四十秒电话都不耐烦听完，满脑子只把我当留在主宅的传话筒……这张从礼盒夹层掉出来的单子留着也是烫手，递给志北明知不合叔嫂规矩，可这间空屋子里，好像只有他会认真听我说话。',
    ),
    'wanqing_blackout_ladder': (
        '苏婉青',
        '完了完了，凳子一歪肩带全滑下来了，屋里又闷又热身上全黏着汗，他是承邺的亲弟弟，这会儿肯定把裙摆和胸口全看进去了……可腿软得厉害，不靠他扶一把真要摔下去，心跳乱得快压不住了。',
    ),
    'nianwei_academy_corridor': (
        '徐念薇',
        '在主宅楼下连话都懒得争，跑到美院外头倒不声不响替我挡下麻烦……他藏了这么多年锋芒，偏偏没打算在我面前遮干净；明明是姐弟，被他这么静静看着，耳根怎么反倒发烫了。',
    ),
    'nianwei_rain_studio': (
        '徐念薇',
        '糟了，风掀开那么多，他推门那一眼到底看清画里的人没有……指节被木刺划得生疼，本该冷着脸赶人走的，可看他淋着雨专门送伞过来，拒人的话卡在喉咙里，半个字都硬不起来。',
    ),
    'nianwei_midnight_clue': (
        '徐念薇',
        '大嫂在客厅留的尾巴连我这个局外人都看穿了，妈心里肯定更有数。可不知为什么，我偏想把这张烫手牌直接扔到志北手边——在这个各怀鬼胎的家里，好像只有他没那么虚伪。',
    ),
    'zhiyun_sunday_noon': (
        '沈知韫',
        '承邺这盒礼分明是借婉青的手给我下战书，婉青心里打鼓、念薇在一旁看戏，唯有志北站那儿不动声色……正好把话头扔给儿子，看看被我藏了十二年的亲生子，当着全家面怎么稳住局面。',
    ),
    'duo_shen_su_tea': (
        '苏婉青',
        '婆婆刚才那句过桥款分明是冲着我敲打呢，手心全是冷汗……桌底下膝盖不小心碰到了志北的腿，明明当着婆婆的面不该这样失礼，可我脑子里竟只剩下一个念头——只要他肯帮嫂子圆过去，叫我做什么都认了。',
    ),
    'duo_xu_su_corridor': (
        '徐念薇',
        '午宴刚散就躲在二楼暗角急着通风报信，大嫂这手脚也未免太急了些……刚好志北也上来了，三个撞在这条走廊里，她连耳根都慌红了；我倒想看看，志北会替这位大嫂遮掩，还是顺手把局搅浑。',
    ),
}

OPENING_PROMPTS = {
    'zhiyun_boardroom_summon': '顶层厚木门内外隔绝，母亲既欣慰又审视的目光落在你身上。你是继续顺着话头藏锋，还是借这扇关上的门撕开她十二年的体面距离？',
    'zhiyun_rain_aftermath': '雨声盖过二楼静谧，母亲难得卸下职场铠甲露出一寸脆弱。你要恪守母子分寸，还是趁她防线最松的夜色欺近一步？',
    'zhiyun_morning_zipper': '穿衣镜映出母亲毫无防备的雪白后背，一墙之隔便是二姐房门。你要规矩替她拉好拉链，还是借这寸步之遥留下只有母子知晓的越界印记？',
    'wanqing_pantry_caught': '楼上书房近在咫尺，大嫂慌乱掩饰下的心虚与温软尽收眼底。你要点到为止，还是顺势把养兄留在主宅的耳目攥进自己掌心？',
    'wanqing_receipt_gambit': '丈夫的冷淡尾音尚在空气里未散，戴着婚戒的大嫂已把一张烫手回执推到你手边。你要只谈公事，还是借这深夜孤室试探她失守的底线？',
    'wanqing_blackout_ladder': '闷热停电的暗廊里，大嫂扶着柜沿摇摇欲坠、肩带滑落。你要守礼帮她稳住折凳，还是趁这难得的私密失衡把养兄的妻子直接揽进怀里？',
    'nianwei_academy_corridor': '安静后廊里，全宅最清醒的二姐一语点破了你的伪装，却也悄悄松了一寸口风。你要坦然接话，还是逼近半步打破她那份高高在上的疏离？',
    'nianwei_rain_studio': '暴雨封住画室木门，二姐背手藏起渗血的冷白指节，身后是险些曝光的蒙布旧画。你要顺她意思关窗退让，还是直接扣住她藏在身后的手腕？',
    'nianwei_midnight_clue': '近零点的暗廊风凉人静，二姐把牵扯大嫂的把柄独独抛到了你手边。你要就事论事，还是借这深宵独处试探她清冷面具下的真实温度？',
    'zhiyun_sunday_noon': '三美同席、暗流汹涌，母亲笑着把养子的挑衅贺礼抛给了你，桌布下的阴影却隐秘莫测。你要明面破局，还是在满桌眼皮底下暗渡陈仓？',
    'duo_shen_su_tea': '桌上是母亲温凉审视的茶局敲打，桌下是大嫂发凉微颤的膝盖求援。你要帮母亲施压，还是在母亲眼皮底下暗暗护住大嫂？',
    'duo_xu_su_corridor': '窄廊僵持、楼下书房近在咫尺，大嫂慌乱无措、二姐清冷旁观。你要点破局面、温和圆场，还是当着二姐的面直接把主动权揽进自己手里？',
}

OPENING_LINES = {
    'zhiyun_boardroom_summon': (
        '沈知韫',
        '她拔下万宝龙钢笔盖轻轻磕了磕那页风控边角函，桌下裹着超薄黑丝的脚尖在红底细跟里慢悠悠轻点了一下，抬眸看你时丹凤眼清冷带笑。',
        '[calm, gentle wry chuckle] 刚在会上驳了你大哥的案子，你倒比秘书处还先一步把外头风声截了下来。[语速微缓，带着熟龄从容] 别站门口拘着了，志北，顺手把门带上——十二年没带在身边，跟妈说说，你这手暗棋都是跟谁学的？',
    ),
    'zhiyun_rain_aftermath': (
        '沈知韫',
        '她听见脚步声略微一顿，不动声色把滑落肩头的薄纱开衫往回拢了半寸，手中冰方巾却仍贴在微红的雪白脚踝上，隔着暖黄灯影朝你懒懒抬眼。',
        '[tired sigh, restrained] 外头下这么大雨，十一点不到怎么跑二楼客厅晃悠来了？[轻笑一声，嗓音放软] <soft>老周那帮人今晚在酒桌上又拿你明年满二十一岁的事绕弯子……行了，别杵门边吹风，把那杯温水递给妈。</soft>',
    ),
    'zhiyun_morning_zipper': (
        '沈知韫',
        '她在穿衣镜里看了你一眼，单手松松拨开贴在冷白后颈上的几缕乌发，微偏过肩头，包臀黑裙后背那截卡住的隐形拉链和一小片雪白背脊就这么敞在你眼皮底下。',
        '[matter-of-fact, slight wry chuckle] 站门口发什么呆，念薇还在隔壁睡呢，把门虚掩上进来。[语调平淡，尾音略松] 昨晚看文件落了枕，后背拉链卡了一寸够不着，过来帮妈提一下。',
    ),
    'wanqing_pantry_caught': (
        '苏婉青',
        '她飞快理平肩头滑落的白镂空开衫，遮住托盘餐巾下那截露角的手机，端起刚切好的冰梨碟朝你迎近半步，胸前绷紧的抽褶随呼吸微微起伏，桃花眼弯起来，笑里还留着一点试探。',
        '[flustered, soft] 呀……志北，你怎么走路一点声儿都没有，吓嫂子一跳。[warm, playful] 妈刚回楼上书房歇着，我顺手切了点雪梨正要端上去呢，你……刚才在门外站了多久呀？',
    ),
    'wanqing_receipt_gambit': (
        '苏婉青',
        '她放下茶壶，细软指尖隔着茶几把那张折过一角的异常回执又往你面前推近半寸，随即偏头轻叹，碎花吊带领口下雪白锁骨透着浴后水润光泽。',
        '[small laugh, tired, soft] 承邺在深圳忙疯了，刚才电话连一分钟都顾不上多说，只记得嘱咐我明天回主宅陪妈。[warm, lowered voice] <soft>对了志北，礼盒夹层里掉出这么张他助理落下的单子，嫂子看不懂外头这些门道，你帮嫂子掌掌眼？</soft>',
    ),
    'wanqing_blackout_ladder': (
        '苏婉青',
        '她双手死死抓着顶柜木沿不敢乱动，脚尖在微微摇晃的折凳上绷得雪白发紧，滑落臂弯的细肩带没法伸手去拉，回头看你时桃花眼里满是窘迫水光。',
        '[gasp, flustered, soft] 呀！凳子晃了——志北你、你别光站着盯着看呀，快帮嫂子把底下扶稳！[breathless, embarrassed] 停电屋里闷死了，我本来想自己把应急灯拿下来，谁知道你这么快就上来了……',
    ),
    'nianwei_academy_corridor': (
        '徐念薇',
        '她将撕成两半的商业冠名卡随手折进掌心，转过身安静打量着你，纤细冷白的手指轻轻理了理复古长裙袖口，黑眸清冽，耳尖却在近距对视里极浅地透出一丝温度。',
        '[quiet, clear] 刚才在展厅外三言两语把系主任手里那份赞助名单压下去，转身又跑来后廊装路过？[cool, slight pause] 志北，在家里装了那么多年乖顺，在我面前倒不必演了——我不需要徐家的暗箱照应，不过……这次算我承你一个人情。',
    ),
    'nianwei_rain_studio': (
        '徐念薇',
        '她一手按住被狂风掀角的旧亚麻画布，另一只渗出血珠的冷白纤手迅速背到围裙后藏起来，浓睫黑眸扫过你湿透的衣袖与滴水的雨伞，紧绷的眉峰微不可察地松了一寸。',
        '[startled, tight] 先把门掩上，雨斜进画架里了。[quiet, slightly softer] 墙角那张不过是旧稿……外面下这么大，你专程跑一趟送伞，衣袖都湿透了。伞放门边铁桶就行，别站风口吹着。',
    ),
    'nianwei_midnight_clue': (
        '徐念薇',
        '她垂眼看着停在你手边木沿上的那张对折便签，拢了拢浅蓝居家裙的裙摆，冷白修长的手指轻轻搭在膝头，抬眸望过来时黑眸清冽平静。',
        '[quiet, clear] 大嫂昨天走得太急，把抄着项目节点的便签掉在客厅沙发缝里了。[cool, slight pause] 家里人人都当你是两耳不闻窗外事的小少爷，志北，这纸条我懒得沾手——你是打算交给妈，还是自己留着当牌打？',
    ),
    'zhiyun_sunday_noon': (
        '沈知韫',
        '她端庄地扫过餐桌一角那只镀金礼盒，目光在神色微紧的苏婉青与慢悠悠搅汤的徐念薇脸上轻轻掠过，自己拉开主位座椅落座，朝你微扬下巴。',
        '[amused, calm] 承邺在深圳签了个小盘子，倒是难得记挂着托婉青捎礼回来。[语速放慢，尾音似笑非笑] 志北，别光站着，过来坐妈手边——你哥这回动静摆得不小，你说这盒礼，咱们家是收好，还是原样退回去好？',
    ),
    'duo_shen_su_tea': (
        '沈知韫',
        '沈知韫轻吹茶沫温凉地望向苏婉青微颤的指尖，随即偏眸看向刚落座的你；矮茶几阴影下，苏婉青发紧的膝盖却悄悄往你裤腿边又靠了半寸，眼尾泛红朝你递来无声求助。',
        '[calm, slight wry smile] 婉青别慌，茶快漫出来了，先搁壶歇歇手。[语速微缓，嗓音温凉] 志北来得正好，妈刚随口问起承邺在南边那笔过桥款，瞧把你大嫂紧张的——你消息灵通，坐下来替嫂子宽宽心。',
    ),
    'duo_xu_su_corridor': (
        '徐念薇',
        '徐念薇抱臂倚在画框旁静静抬眼，苏婉青则慌忙把亮屏手机藏进开衫袖口，雪白胸口剧烈起伏，进退维谷地站在你与二姐之间。',
        '[quiet, clear] 午宴才散，大嫂站在风口急着回消息，连手都在抖。[cool, slight pause] 志北来得正好，走廊窄，我就不打扰你们叔嫂叙话了——只是楼下书房门没关严，说话留神些。',
    ),
}

# 全部 12 幕 Option B 严格遵守日常态 lore.命名锁（礼仪/照料/递物/协作接触，零越界擦边）；Option C 承载高张力与成人试探
OPENING_CHOICES = {
    'zhiyun_boardroom_summon': (
        '顺着她的话头装作凑巧听见风声，反问董事会里是不是有人正借大哥的案子暗中试探',
        '把桌上凉透的浓缩咖啡端去茶水台换一杯温热红茶递到手边，顺手把散开的夹页归齐',
        '反手锁上厚重办公门绕到宽大红木桌后侧，俯身撑住扶手贴近她泛冷幽兰香的颈侧，笑问妈冷落了十二年，如今才想起来审自己的亲生儿子吗',
    ),
    'zhiyun_rain_aftermath': (
        '在矮榻对面落座，顺口问起老股东今晚在酒桌上拿明年终审放了什么风声，母子暗中对表',
        '把温水端到她右手边，顺手从茶几抽屉取来干净干毛巾与创可贴搁在矮凳边沿',
        '单膝蹲到矮榻前的地毯上，直接接过她手里滴水的冰方巾，掌心托住她偏凉微红的脚踝轻轻敷上印子，抬头锁住她骤紧的视线',
    ),
    'zhiyun_morning_zipper': (
        '先倚在门框边笑着打趣妈周末还排慈善局，顺势打听今天会面名单里有没有大哥那边的人',
        '规矩走上前两指捏住拉链头替她稳稳拉到顶，再从衣架取下外搭西装递到她手边',
        '虚掩房门挡住隔壁走廊，站到穿衣镜后极近处提拉链时，指腹故意贴着她温热背脊与后颈碎发极慢地滑过',
    ),
    'wanqing_pantry_caught': (
        '目光故意在托盘巾下露出一角的手机边沿停顿两秒，笑问大哥近来是不是催得紧、连回宅喝茶都要随时联络',
        '自然接过她险些端歪的雪梨果盘稳稳摆上台面，顺手递过一张干餐巾纸让她擦净指尖梨汁',
        '顺手把茶水间玻璃门往回带上半扇隔开外厅视线，贴近流理台挡住她去收手机的手，指尖擦过她戴着婚戒的手背低笑，问嫂子打算怎么封小叔子的口',
    ),
    'wanqing_receipt_gambit': (
        '拿起那张回执细看落款与日期，不动声色反问她递这张纸给自己，是想帮大哥遮瑕还是另有打算',
        '接过她递来的热花茶礼貌道谢，顺手把沙发扶手上的针织披肩递过去让她挡一挡冷气',
        '把回执压回茶几坐到她身侧极近处，嗅着颈侧浴后甜香低笑贴近，问她整日独守空房替人跑腿心里究竟图什么',
    ),
    'wanqing_blackout_ladder': (
        '先站定笑着安抚她别慌，顺口问物业说要停电多久、大哥有没有派助理过来照应',
        '大步上前双脚抵紧折凳腿帮她扶稳，等她安全踩回地面后再伸手替她把顶柜里的应急灯取下来',
        '直接跨步站到折凳前张臂扣住她微晃的软腰将人半抱下来，任由温热饱满的 36D 曲线擦过胸口，在闷热暗影里贴耳低笑',
    ),
    'nianwei_academy_corridor': (
        '迎上她锐利目光干脆不再装傻，坦言讨厌外人拿徐家名头恶心她，反问二姐是不是早就看穿了',
        '递过随手买的两瓶冰苏打水，把她手边撕碎的商业名牌顺手收进廊角垃圾桶，表态绝不干涉画展安排',
        '反手掩上展厅与后廊间的防火半门，大步逼近把她困在展板与胸膛之间，盯着她泛红的冷白耳尖低声问姐姐平时是不是一直盯着我',
    ),
    'nianwei_rain_studio': (
        '目光停在被她死死压住的亚麻布边角，装作随口问那幅旧画是不是很要紧、怎么雨夜这么紧张',
        '立刻搁下雨伞大步上前把拍开的旧木窗关紧扣上插销，再取出随身纸巾与创可贴放到调色桌边',
        '顺手拨上画室木门暗闩隔绝外面雨声，无视她冷眼直接跨到画架前，扣住她藏在身后的冷白手腕拉到灯下查看那道渗血指节',
    ),
    'nianwei_midnight_clue': (
        '拿起那张便签扫过字迹，反问二姐既然早就看透家里这些暗流，为什么独独肯把这张牌抛给我',
        '把便签折好妥善收进衣袋，顺手取过廊椅上搭着的薄披毯递给她，劝她夜深风凉早点回房休息',
        '撑着窗台木沿将她圈在夜风与胸膛之间，指尖直接轻扣住她夹过纸条的偏凉腕骨，低声笑问二姐半夜守在这儿是不是专门在等我',
    ),
    'zhiyun_sunday_noon': (
        '顺势在母亲身旁落座，借着点评这盒贺礼试探大哥在南边的动静，暗中观察席间三人的细微神色',
        '接过热茶壶依次替母亲、二姐和嫂子斟满热茶，温和打圆场顺手把母亲桌沿的餐巾铺整',
        '落座在母亲与嫂子之间，面上从容迎着母亲目光接招，桌布下脚尖却借挪椅轻蹭过母亲微凉丝滑的脚踝试探反应',
    ),
    'duo_shen_su_tea': (
        '笑着接过母亲的话头顺势拆解南边风声，一边迎合母亲的敲打节奏，一边暗看嫂子眼底的慌乱',
        '先稳稳接过苏婉青微晃的茶壶替母亲与嫂子各自续满热茶，温和转开话锋先替茶局缓和气氛',
        '不动声色往嫂子身侧靠回半寸，在矮几阴影里用膝侧稳稳抵住她微颤发凉的小腿安抚，嘴上却含笑直视母亲替嫂子递台阶',
    ),
    'duo_xu_su_corridor': (
        '停在廊中打量两人神色，顺着二姐的话头半开玩笑问大嫂是不是在跟大哥汇报午宴菜单，看谁先露出破绽',
        '温和打圆场说是自己让大嫂帮忙顺道问候大哥，顺手递过刚从楼下捎上来的温水杯先把僵持气氛岔开',
        '径直走到两人中间半步挡住二姐审视的视线，指背暗中轻擦过嫂子攥紧手机的发凉手背安抚，抬眼迎着二姐冷眸反客为主',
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
        'value': 85,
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
