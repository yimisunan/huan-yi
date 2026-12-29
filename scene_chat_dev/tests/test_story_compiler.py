"""Unit tests for read-only deterministic context projection, streaming parser, and guardrails."""
from pathlib import Path
import hashlib
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

import round_runtime as rr
import save_store
import story_compiler as sc


class StoryCompilerTests(unittest.TestCase):
    def setUp(self):
        self.memory_text = save_store.render_memory_txt(save_store.default_state(), save_store.default_layers())
        self.state = {
            'location': '徐家主宅',
            'cast': ['沈知韫', '徐念薇'],
            'presence': {
                '徐志北': {'location': '徐家主宅', 'reason': '在家'},
                '沈知韫': {'location': '徐家主宅', 'reason': '在客厅'},
                '徐念薇': {'location': '徐家主宅', 'reason': '刚回来'},
                '苏婉青': {'location': '市中心顶层公寓', 'reason': '在顶层公寓'},
            },
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 50 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
                '[徐念薇] 好感 50 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
            ],
            'items': [],
            'tasks': {'current': None, 'history': []},
        }

    def test_compile_relationships_lossless_and_compact(self):
        raw_rel = (ROOT / 'txt文件/关系称谓库.json').read_text(encoding='utf-8')
        compiled = sc.compile_relationships(ROOT, ['沈知韫', '徐念薇'], ['苏婉青'])
        compact = json.dumps(compiled, ensure_ascii=False, separators=(',', ':'))
        # Huge reduction compared to full relationship library / legacy bundle.
        self.assertLess(len(compact), 3500)
        self.assertLess(len(compact), len(raw_rel) * 0.2)
        # Critical secret knowledge boundaries must stay intact.
        self.assertIn('secret_boundaries', compiled)
        self.assertIn('known_only_by', compiled['secret_boundaries'])
        self.assertIn('unknown_by_present', compiled['secret_boundaries'])
        # Present cast forms and beliefs preserved.
        self.assertTrue(compiled['forms'])
        self.assertTrue(compiled['shared'])

        # Full-cast address & self-address boundary checks (no awkward given-name leaks in regular occasions).
        full = sc.compile_relationships(ROOT, ['沈知韫', '苏婉青', '徐念薇', '徐承邺', '次要NPC'])
        forms = full['forms']
        # Younger brother -> elder sister: regular occasions use 二姐/姐/姐姐 only; 念薇 only in intimate after 姐姐.
        zb_nw = forms['徐志北->徐念薇']
        self.assertNotIn('念薇', zb_nw['f'].get('a', []))
        self.assertIn('二姐', zb_nw['f'].get('a', []))
        self.assertNotIn('念薇', zb_nw['r'].get('a', []))
        self.assertIn('姐姐', zb_nw['r'].get('a', []))
        self.assertEqual(zb_nw['i'].get('a'), ['姐姐', '念薇'])
        # Brother-in-law -> sister-in-law & younger brother -> elder brother: kinship only in f/r.
        zb_wq = forms['徐志北->苏婉青']
        self.assertNotIn('婉青', zb_wq['f'].get('a', []))
        self.assertNotIn('婉青', zb_wq['r'].get('a', []))
        self.assertIn('嫂子', zb_wq['f'].get('a', []))
        self.assertEqual(zb_wq['i'].get('a'), ['嫂子', '婉青'])
        zb_cy = forms['徐志北->徐承邺']
        self.assertNotIn('承邺', zb_cy['f'].get('a', []))
        self.assertNotIn('承邺', zb_cy['r'].get('a', []))
        self.assertIn('大哥', zb_cy['f'].get('a', []))
        # Younger sister -> sister-in-law / elder brother: no given-name leak in regular occasions.
        self.assertNotIn('婉青', forms['徐念薇->苏婉青']['f'].get('a', []))
        self.assertNotIn('承邺', forms['徐念薇->徐承邺']['f'].get('a', []))
        # Regular self-address: seniors & peers do not self-refer by given name; intimate retains it.
        self.assertNotIn('念薇', forms['徐念薇->徐志北']['f'].get('s', []))
        self.assertNotIn('婉青', forms['苏婉青->徐志北']['f'].get('s', []))
        self.assertNotIn('知韫', forms['沈知韫->次要NPC'].get('s', []))
        self.assertIn('知韫', forms['沈知韫->徐志北']['i'].get('s', []))
        # Secondary NPCs use formal titles, never given names.
        self.assertNotIn('知韫', forms['次要NPC->沈知韫']['f'].get('a', []))
        self.assertIn('沈董', forms['次要NPC->沈知韫']['f'].get('a', []))
        self.assertNotIn('婉青', forms['次要NPC->苏婉青']['f'].get('a', []))
        self.assertIn('少奶奶', forms['次要NPC->苏婉青']['f'].get('a', []))
        self.assertNotIn('念薇', forms['次要NPC->徐念薇'].get('a', []))
        self.assertIn('徐小姐', forms['次要NPC->徐念薇'].get('a', []))
        # Elder -> junior and spouses still keep natural given-name address.
        self.assertIn('志北', forms['沈知韫->徐志北']['f'].get('a', []))
        self.assertIn('婉青', forms['徐承邺->苏婉青']['f'].get('a', []))
        self.assertIn('承邺', forms['苏婉青->徐承邺']['f'].get('a', []))

    def test_compile_event_catalog_preserves_regex_and_strips_scoring_params(self):
        raw_ev = (ROOT / 'txt文件/事件注册表.json').read_text(encoding='utf-8')
        catalog = sc.compile_event_catalog(ROOT)
        compact = json.dumps(catalog, ensure_ascii=False, separators=(',', ':'))
        self.assertLess(len(compact), len(raw_ev) * 0.15)
        self.assertIn('host_events', catalog)
        self.assertTrue(any('兑换道具_X' in tag for tag in catalog['host_events']))
        self.assertNotIn('base_delta_01', compact)
        self.assertNotIn('extra_delta', compact)

    def test_compile_characters_keeps_100_percent_persona_body(self):
        chars = sc.compile_characters(ROOT, ['沈知韫'], ['苏婉青'])
        self.assertEqual([c['name'] for c in chars], ['沈知韫', '苏婉青', '徐志北'])
        self.assertEqual(chars[0]['scope'], 'present')
        self.assertEqual(chars[1]['scope'], 'referenced_background_offstage')
        self.assertEqual(chars[2]['scope'], 'host')
        # Original persona content is untouched except the repeated boundary footer.
        raw_entries = sc._load_kb_entries(ROOT, '角色类')
        shen_raw = next(item['content'] for item in raw_entries if '※索引key※ char.沈知韫' in item.get('content', ''))
        self.assertGreater(len(chars[0]['body']), len(shen_raw) - 300)
        self.assertNotIn('【正式互动入口适用边界】', chars[0]['body'])

    def test_compile_knowledge_rules_strips_redundancy_and_gates_inactive_subsystems(self):
        fg_rules = sc.compile_knowledge_rules(ROOT, self.state, self.memory_text, '聊聊近况', mode='foreground')
        fg_keys = {b['key'] for b in fg_rules}
        self.assertNotIn('narrative.vigilance', fg_keys)
        self.assertNotIn('sys.pregnancy', fg_keys)
        joined_fg = '\n'.join(b['body'] for b in fg_rules)
        self.assertNotIn('【注册表生成表】', joined_fg)
        self.assertNotIn('【正式互动入口适用边界】', joined_fg)

        # Transient per-turn text does NOT flip Zone 1 vigilance (prevents KV cache thrashing);
        # persistent vigilance state activates narrative.vigilance reliably.
        fg_transient = sc.compile_knowledge_rules(ROOT, self.state, self.memory_text, '查看监视和警惕值', mode='foreground')
        self.assertNotIn('narrative.vigilance', {b['key'] for b in fg_transient})
        vig_mem = self.memory_text.replace('徐承邺位置：外地', '徐承邺位置：徐家住宅')
        fg_vig = sc.compile_knowledge_rules(ROOT, self.state, vig_mem, '聊聊近况', mode='foreground')
        self.assertIn('narrative.vigilance', {b['key'] for b in fg_vig})

        # Stage 2 settlement always keeps sys.pregnancy and sys.vigilance loaded so autonomous Stage 1 events never miss rules.
        st_rules = sc.compile_knowledge_rules(ROOT, self.state, self.memory_text, '闲聊', mode='settlement')
        st_keys = {b['key'] for b in st_rules}
        self.assertIn('sys.pregnancy', st_keys)
        self.assertIn('sys.vigilance', st_keys)

    def test_zone0_zone1_determinism_and_size_reduction(self):
        z0_a = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z0_b = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        self.assertEqual(hashlib.sha256(z0_a.encode()).hexdigest(), hashlib.sha256(z0_b.encode()).hexdigest())

        z1_a = sc.build_zone1_scene(ROOT, self.state, ['沈知韫', '徐念薇'], [], self.memory_text, '打招呼', mode='dual_stream_v2')
        z1_b = sc.build_zone1_scene(ROOT, self.state, ['沈知韫', '徐念薇'], [], self.memory_text, '换一句日常问候', mode='dual_stream_v2')
        self.assertEqual(hashlib.sha256(z1_a.encode()).hexdigest(), hashlib.sha256(z1_b.encode()).hexdigest())

        # Total static system prefix for 2 NPCs stays compact (< 25K chars vs ~120K+ baseline).
        self.assertLess(len(z0_a) + len(z1_a), 26000)

    def test_incremental_user_delta_is_compact(self):
        projection = {'text': '【L1】当前回合核心记忆', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        delta = sc.build_user_delta(
            ROOT, self.state, projection, history=[], new_history_only=[],
            text='坐下来喝茶', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
        )
        self.assertLess(len(delta), 3000)
        parsed = json.loads(delta)
        self.assertEqual(parsed['anchor'], 'incremental_delta')
        self.assertNotIn('accepted_history', parsed)
        self.assertNotIn('sensory_lens', parsed)
        # Intimate turn regex covers current sensual/contact triggers
        for sample in (
            '轻吻她的耳垂',
            '轻轻摩挲她修长偏凉的手指',
            '贴近嗅着她发间的沐浴露体香',
            '替她解开衬衫领口',
            '掌心贴着她大腿内侧',
            '指尖掠过她丝袜边缘',
            '搂腰把她带进怀里',
        ):
            self.assertTrue(sc._needs_intimate_turn(sample), f'Expected intimate match for: {sample}')
        self.assertFalse(sc._needs_intimate_turn('坐下来喝茶'))

    def test_parse_stream_story_complete_and_partial(self):
        script = (
            '[N] 客厅里的茶雾缓缓散开。\n'
            '[A:沈知韫] 沈知韫放下瓷杯，目光温和地落到你身上。\n'
            '[D:沈知韫] 志北，昨晚睡得怎么样？\n'
            '[D:徐念薇] 哥，你今天怎么起这么早呀？\n'
            '---DECISION---\n'
            'PROMPT: 客厅气氛轻松，你打算如何回应？\n'
            'A: 笑着说睡得不错，顺手替母亲续上半杯热茶。\n'
            'B: 轻轻拍了拍念薇的发顶，问她画展准备得如何。\n'
            'C: 顺势提起公司近期的动向，探听母亲的看法。\n'
        )
        parsed = sc.parse_stream_story(script, allowed_speakers=['沈知韫', '徐念薇'], partial=False)
        self.assertEqual(len(parsed['messages']), 4)
        self.assertEqual(parsed['messages'][0], {'kind': 'narration', 'speaker': '', 'text': '客厅里的茶雾缓缓散开。'})
        self.assertEqual(parsed['messages'][2]['speaker'], '沈知韫')
        self.assertEqual([o['id'] for o in parsed['decision']['options']], ['A', 'B', 'C'])

        # Partial streaming drops incomplete trailing line cleanly.
        partial_raw = '[N] 第一句完整旁白。\n[D:沈知韫] 这句还没打完'
        partial = sc.parse_stream_story(partial_raw, allowed_speakers=['沈知韫'], partial=True)
        self.assertEqual(len(partial['messages']), 1)

        # Player dialogue rejected when allow_player_dialogue=False (silent mode).
        bad_player = '[D:徐志北] 我自己说一句。\n---DECISION---\nPROMPT: p\nA: a\nB: b\nC: c'
        with self.assertRaises(rr.RoundError):
            sc.parse_stream_story(bad_player, allowed_speakers=['沈知韫'], partial=False)

        # Natural (up to 10) & Faithful (up to 5) modes allow [D:徐志北] and strip any stray Fish tags.
        ok_player = (
            '[A:徐志北] 你接过热茶。\n'
            '[D:徐志北] [whisper] 谢谢，刚巧有些渴了。\n'
            '[D:沈知韫] 慢点喝。\n'
            '---DECISION---\nPROMPT: p\nA: a\nB: b\nC: c'
        )
        parsed_faithful = sc.parse_stream_story(
            ok_player, allowed_speakers=['沈知韫'], partial=False,
            allow_player_dialogue=True, max_player_dialogue=sc.max_player_dialogue_for_style('faithful'),
        )
        self.assertEqual(parsed_faithful['messages'][1], {'kind': 'dialogue', 'speaker': '徐志北', 'text': '谢谢，刚巧有些渴了。'})

        six_player = (
            ''.join(f'[D:徐志北] 第{i}句。\n' for i in range(1, 7))
            + '---DECISION---\nPROMPT: p\nA: a\nB: b\nC: c'
        )
        # 6 lines pass in natural (cap 10), rejected in faithful (cap 5)
        parsed_nat = sc.parse_stream_story(
            six_player, allowed_speakers=['沈知韫'], partial=False,
            allow_player_dialogue=True, max_player_dialogue=sc.max_player_dialogue_for_style('natural'),
        )
        self.assertEqual(sum(1 for m in parsed_nat['messages'] if m['speaker'] == '徐志北'), 6)
        with self.assertRaises(rr.RoundError) as ctx_faithful_many:
            sc.parse_stream_story(
                six_player, allowed_speakers=['沈知韫'], partial=False,
                allow_player_dialogue=True, max_player_dialogue=sc.max_player_dialogue_for_style('faithful'),
            )
        self.assertIn('主角台词超出单幕防呆上限', str(ctx_faithful_many.exception))

        eleven_player = (
            ''.join(f'[D:徐志北] 第{i}句。\n' for i in range(1, 12))
            + '---DECISION---\nPROMPT: p\nA: a\nB: b\nC: c'
        )
        with self.assertRaises(rr.RoundError) as ctx_many:
            sc.parse_stream_story(eleven_player, allowed_speakers=['沈知韫'], partial=False, allow_player_dialogue=True)
        self.assertIn('主角台词超出单幕防呆上限', str(ctx_many.exception))

        bad_offstage = '[D:苏婉青] 场外发言。\n---DECISION---\nPROMPT: p\nA: a\nB: b\nC: c'
        with self.assertRaises(rr.RoundError):
            sc.parse_stream_story(bad_offstage, allowed_speakers=['沈知韫'], partial=False, allow_player_dialogue=True)

    def test_parse_stream_story_strips_chinese_prefixes_and_never_glues_narration_into_dialogue(self):
        # Reproduces real deepseek-v4-flash output with `旁白：[N]`, bare `旁白：`, markdown bullets, and inline tags.
        raw = (
            '旁白：[N] 你的掌心落下去，覆在她手背上。\n'
            '人物动作：[A:沈知韫] 她抬眼看了你一眼。\n'
            '[D:沈知韫] [low restrained voice] 手这么凉，还说不困。\n'
            '角色对白：[D:沈知韫] 第三条，对价分两期。\n'
            '旁白：[N] 她抬手用笔帽点了点那一行字。\n'
            '[D:沈知韫] 换作你接手，会怎么压这一截尾款？ 旁白：[N] 她问得很平。\n'
            '- 旁白：冷气还在往下沉。\n'
            '---DECISION---\n'
            '**PROMPT:** 下一步怎么回应？\n'
            '- **A:** 顺着条款问她的想法。\n'
            '- **B:** 轻捏一下她的指尖让她别熬太晚。\n'
            '- **C:** 直接替她合上文件夹。\n'
        )
        parsed = sc.parse_stream_story(raw, allowed_speakers=['沈知韫'], partial=False)
        msgs = parsed['messages']
        self.assertEqual([m['kind'] for m in msgs], ['narration', 'action', 'dialogue', 'dialogue', 'narration', 'dialogue', 'narration', 'narration'])
        self.assertEqual(msgs[0]['text'], '你的掌心落下去，覆在她手背上。')
        self.assertEqual(msgs[2]['text'], '[low restrained voice] 手这么凉，还说不困。')
        self.assertEqual(msgs[3]['text'], '第三条，对价分两期。')
        self.assertEqual(msgs[4], {'kind': 'narration', 'speaker': '', 'text': '她抬手用笔帽点了点那一行字。'})
        self.assertEqual(msgs[5], {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '换作你接手，会怎么压这一截尾款？'})
        self.assertEqual(msgs[6], {'kind': 'narration', 'speaker': '', 'text': '她问得很平。'})
        self.assertEqual(msgs[7], {'kind': 'narration', 'speaker': '', 'text': '冷气还在往下沉。'})
        for m in msgs:
            self.assertNotIn('旁白：', m['text'])
            self.assertNotIn('[N]', m['text'])
        self.assertEqual(parsed['decision']['prompt'], '下一步怎么回应？')
        self.assertEqual(len(parsed['decision']['options']), 3)

    def test_guardrail_check_catches_info_gap_and_residence_conflicts(self):
        # Clean scene passes with zero warnings.
        ok = [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '哥，今天阳光很好，我们去花园走走吧。'}]
        self.assertEqual(sc.guardrail_check(ROOT, '徐家主宅', ['徐念薇'], ok), {'ok': True, 'warnings': []})

        # Dynamic known_by check: 徐念薇 does NOT know the inheritance/will secret -> hard block.
        leak = [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '哥，我听说遗嘱和继承权的事全交给大哥了？'}]
        with self.assertRaises(rr.RoundError) as ctx:
            sc.guardrail_check(ROOT, '徐家主宅', ['徐念薇'], leak)
        self.assertIn('信息差红线拦截', str(ctx.exception))

        # Residence boundary check: 苏婉青 must not be described as residing in 徐家主宅.
        res_bad = [{'kind': 'narration', 'speaker': '', 'text': '苏婉青就住在徐家主宅二楼，每天在主宅常住。'}]
        res_out = sc.guardrail_check(ROOT, '徐家主宅', ['沈知韫'], res_bad)
        self.assertTrue(res_out['warnings'], 'Expected Su Wanqing main-manor residence conflict warning')

    def test_parse_stream_story_handles_split_decision_separator_and_variants(self):
        # Exact real-world failure: model inserted a newline between `---` and `DECISION---`.
        real_output = (
            '[N] 冷气从天花出风口直往下沉，桌面上那叠纸的边缘被吹得一起一伏。你把那句“要不要搭把手”问进门缝里，声音不高，落在安静的书房里反倒清楚。\n\n'
            '[A:沈知韫] 她先把红笔帽扣上，才抬起头，视线在你脸上停了一瞬，像在掂量这句话里有几分客气、几分真心。随后她把摊开的并购文件往左边推开半尺，从下面抽出一只薄一些的硬纸文件夹。\n\n'
            '[D:沈知韫] [low restrained voice] 来得正好。你替我拿一下。\n\n'
            '[A:沈知韫] 她半侧过身，一手托着文件夹递过来，另一手还压在文件背脊上。\n\n'
            '[A:徐志北] 你探手过去接，掌心先贴住文件夹底部，把往下滑的几张散页一起兜稳。\n\n'
            '[N] 硬纸板边角在掌心硌出一道折痕，纸面带着空调吹久的干凉。\n\n'
            '[A:沈知韫] 她收回手，指尖在自己袖口边缘捻了一下，又松开。\n\n'
            '[D:沈知韫] 深圳分部递上来的东西。我看了半个晚上，总觉得里头有三处不对。\n\n'
            '[A:沈知韫] 说到“三处”时她抬手按了按眉心，很快又放下来。\n\n'
            '[D:沈知韫] 你从头翻，找三处出来。找错了也不要紧，我要的是你看见的东西。\n\n'
            '[N] 你把文件夹翻过来，里面夹的是对账底稿。\n\n'
            '[D:沈知韫] 明早七点，餐桌上说给我听。\n\n'
            '[A:沈知韫] 她往椅背上靠了一点，手掌搭在扶手上，眼睛看着你手里的文件夹，没有催。\n\n'
            '---\n'
            'DECISION---\n'
            'PROMPT: 她递来的是深圳分部的对账底稿，只说要你找“三处不对”，却没提她自己在哪一行停过笔；翻扣的手机压在文件堆边，屏幕刚才亮过。明早七点的餐桌，是她给这件事定的期限。\n'
            'A: 应下就翻，先从她铅笔圈过又擦掉的那几行问一句，把话题往具体账目上引。\n'
            'B: 把文件夹往桌心挪半尺，就着她的手边摊开，顺势凑近同看，探她为什么把这份东西交给你而不是交给分部。\n'
            'C: 合上文件夹放回桌面，直接点出她按眉心那一下和翻扣手机的动作，问她深圳那边究竟出了什么事。\n'
        )
        parsed = sc.parse_stream_story(real_output, allowed_speakers=['沈知韫'], partial=False)
        self.assertEqual(len(parsed['messages']), 13)
        self.assertEqual(parsed['messages'][-1]['text'], '她往椅背上靠了一点，手掌搭在扶手上，眼睛看着你手里的文件夹，没有催。')
        self.assertNotIn('DECISION', parsed['messages'][-1]['text'])
        self.assertNotIn('---', parsed['messages'][-1]['text'])
        self.assertIn('明早七点的餐桌', parsed['decision']['prompt'])
        self.assertEqual([o['id'] for o in parsed['decision']['options']], ['A', 'B', 'C'])

        # Variant 1: unmarked decision block (no ---DECISION--- at all) + Chinese punctuation + tier labels + bold MOVE.
        unmarked = (
            '[N] 客厅安静下来。\n'
            '[D:沈知韫] 你自己拿主意。\n\n'
            '提示：\n'
            '她在等你给个明确答复。\n'
            'A、先顺着她的话问清楚细节。\n'
            'B · 社交接触：递一杯温水过去，顺手轻触她的手背。\n'
            '**C[MOVE:公司]**：起身告辞，直接去公司查对账单。\n'
        )
        p_unmarked = sc.parse_stream_story(
            unmarked, allowed_speakers=['沈知韫'], partial=False,
            valid_destinations=['徐家主宅', '公司', '大学', '市中心顶层公寓', '工作室'],
            current_location='徐家主宅',
        )
        self.assertEqual(len(p_unmarked['messages']), 2)
        self.assertEqual(p_unmarked['decision']['prompt'], '她在等你给个明确答复。')
        self.assertEqual(p_unmarked['decision']['options'][0]['text'], '先顺着她的话问清楚细节。')
        self.assertEqual(p_unmarked['decision']['options'][1]['text'], '递一杯温水过去，顺手轻触她的手背。')
        self.assertEqual(p_unmarked['decision']['options'][2]['operation'], {'code': 'move_player', 'destination': '公司'})

        # Variant 2: inline separator + omitted PROMPT + bracketed/lowercase options.
        inline_no_prompt = (
            '[A:沈知韫] 她合上文件夹。---DECISION---\n'
            '[a] 问她今晚几点休息。\n'
            '【B】 帮她把桌角的文件理齐。\n'
            '(c) 直接问她刚才谁打的电话。\n'
        )
        p_inline = sc.parse_stream_story(inline_no_prompt, allowed_speakers=['沈知韫'], partial=False)
        self.assertEqual(p_inline['messages'][0]['text'], '她合上文件夹。')
        self.assertTrue(p_inline['decision']['prompt'])
        self.assertEqual([o['id'] for o in p_inline['decision']['options']], ['A', 'B', 'C'])

        # Variant 3: allow_missing_decision returns prose cleanly with reason.
        only_prose = '[N] 书房里只剩钟表轻响。\n[D:沈知韫] 明天再说吧。'
        p_missing = sc.parse_stream_story(only_prose, allowed_speakers=['沈知韫'], partial=False, allow_missing_decision=True)
        self.assertEqual(len(p_missing['messages']), 2)
        self.assertIsNone(p_missing['decision'])
        self.assertIn('未检测到', p_missing['decision_missing_reason'])

        # Preview leak sanitizer cleans legacy plugin leaked suffix without touching prose.
        leaked = '她往椅背上靠了一点，没有催。\n\n---\nDECISION---\nPROMPT: 局面\nA: 一\nB: 二\nC: 三'
        self.assertEqual(sc.strip_preview_decision_leak(leaked), '她往椅背上靠了一点，没有催。')
        self.assertEqual(sc.strip_preview_decision_leak('她往椅背上靠了一点。\n---'), '她往椅背上靠了一点。')

        # Zone 2 delta carries compact dual_stream_v2 output_format anchor.
        projection = {'text': '【L1】当前回合核心记忆', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        delta = json.loads(sc.build_user_delta(
            ROOT, self.state, projection, history=[], new_history_only=[],
            text='坐下', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
        ))
        self.assertIn('---DECISION---', delta.get('output_format', ''))
        self.assertIn('[D:徐志北]', delta.get('output_format', ''))

    def test_dialogue_action_split_fish_tag_strip_and_trailing_move(self):
        stream = (
            '[A:徐志北] 你把温水放到书桌边，顺口问了句画展哪天开幕。\n'
            '[A:沈知韫] [soft sigh] 她揉了揉眉心。\n'
            '[D:沈知韫] 她端起来抿了一口，没抬眼：“[calm low voice] 几点了，还端着水往书房跑。”\n'
            '[D:徐念薇] “下周三开幕，评审刚换成周教授。”\n'
            '---DECISION---\n'
            'PROMPT: 书房灯光微暗，两人都看着你。\n'
            'A: 顺着画展评审的话题继续聊几句。\n'
            'B: 走近书桌替沈知韫把散乱的画册理好。\n'
            'C: 先告辞去公司核对展厅合同。[MOVE:公司]\n'
        )
        parsed = sc.parse_stream_story(
            stream,
            allowed_speakers=['沈知韫', '徐念薇'],
            partial=False,
            valid_destinations=['徐家主宅', '公司', '大学', '市中心顶层公寓', '工作室'],
            current_location='徐家主宅',
        )
        msgs = parsed['messages']
        self.assertEqual(len(msgs), 5)
        self.assertEqual(msgs[0], {'kind': 'action', 'speaker': '徐志北', 'text': '你把温水放到书桌边，顺口问了句画展哪天开幕。'})
        self.assertEqual(msgs[1], {'kind': 'action', 'speaker': '沈知韫', 'text': '她揉了揉眉心。'})
        self.assertEqual(msgs[2], {'kind': 'action', 'speaker': '沈知韫', 'text': '她端起来抿了一口，没抬眼。'})
        self.assertEqual(msgs[3], {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[calm low voice] 几点了，还端着水往书房跑。'})
        self.assertEqual(msgs[4], {'kind': 'dialogue', 'speaker': '徐念薇', 'text': '下周三开幕，评审刚换成周教授。'})
        self.assertEqual(parsed['decision']['options'][2]['text'], '先告辞去公司核对展厅合同。')
        self.assertEqual(parsed['decision']['options'][2]['operation'], {'code': 'move_player', 'destination': '公司'})

    def test_settlement_spec_tags_match_registry_and_keys_aligned(self):
        reg = json.loads((ROOT / 'txt文件/事件注册表.json').read_text(encoding='utf-8'))
        all_tags = {item['tag'] for items in reg['groups'].values() for item in items}
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        spec = sc.build_settlement_spec(
            ROOT, self.state, projection, text='坐下', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        prompt = spec['system_prompt']
        self.assertNotIn('user_context.', prompt, 'All Stage 2 references must use context.* aligned with main.js')
        # Extract every tag(desc) entry inside the 多档标签判准速查 section and verify 100% match against 事件注册表.json
        import re
        m = re.search(r'多档标签判准速查（严禁自造白名单外标签）：([^\n]+)', prompt)
        self.assertIsNotNone(m)
        guide_line = m.group(1)
        cited_tags = re.findall(r'([\u4e00-\u9fffA-Za-z0-9_]+)\(', guide_line)
        self.assertGreaterEqual(len(cited_tags), 24, f'Expected >=24 multi-tier tags in guide, got {len(cited_tags)}')
        unknown = [t for t in cited_tags if t not in all_tags]
        self.assertEqual(unknown, [], f'Settlement guide cites tags absent from 事件注册表.json: {unknown}')

    def test_story_api_unhandled_exception_returns_json_500(self):
        from flask import Flask
        import story_service as ss
        app = Flask(__name__)
        app.config['PROPAGATE_EXCEPTIONS'] = False
        svc = ss.register_story_routes(app, ROOT)

        @app.get('/api/story/_test_boom')
        def _boom():
            raise RuntimeError('simulated boom')

        client = app.test_client()
        resp = client.get('/api/story/_test_boom')
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(resp.mimetype, 'application/json')
        data = resp.get_json()
        self.assertIn('error', data)
        self.assertEqual(data.get('status'), 500)
        _ = svc

    def test_zone0_slimming_and_drama3_syntax_unified(self):
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='faithful')
        self.assertLess(len(z0), 11500, f'Zone 0 should stay lean (<11500 chars), got {len(z0)}')
        for required in ('跨登记地点', '[MOVE:', 'surprise_directive', '4000字', '<whisper>', '<slow>', 'Drama 3'):
            self.assertIn(required, z0)
        self.assertNotIn('合法Fish英文方括号声学标签', z0)
        self.assertNotIn('每幕五条硬基线', z0)

    def test_sensory_lens_organic_and_cliche_sliding_window(self):
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        repeated_history = [
            {'id': 'seg-1', 'messages': [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她放下茶杯，指尖微微一顿，垂下眼。'},
                {'kind': 'narration', 'speaker': '', 'text': '徐志北喉结滚了一下。'},
            ]},
            {'id': 'seg-2', 'messages': [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她再次合上文件，指尖微顿。'},
                {'kind': 'narration', 'speaker': '', 'text': '徐志北喉结微动。'},
            ]},
        ]
        delta_raw = sc.build_user_delta(
            ROOT, self.state, projection, history=repeated_history, new_history_only=[],
            text='坐下聊两句', selected={'segment_id': 'seg-2', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '09:30'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
        )
        parsed = json.loads(delta_raw)
        self.assertNotIn('sensory_lens', parsed)
        self.assertIn('fresh_detail_hint', parsed)
        self.assertIn('喉结滚动', parsed['fresh_detail_hint'])

    def test_stream_normalizer_strips_stray_tags_from_player_and_narration(self):
        raw = (
            '[N] [低声旁白] 灯光暗了下来，<whisper>气氛微凉</whisper>。\n'
            '[A:沈知韫] [冷淡克制] <soft>她把账单推到桌角。</soft>\n'
            '[D:徐志北] [低声克制] 我只是<emphasis>顺口问一句</emphasis>。\n'
            '[D:沈知韫] [压着倦意，声音微冷] 账得<slow>先算清楚</slow>。[break] <whisper>别声张。</whisper>\n'
            '---DECISION---\n'
            'PROMPT: 桌上的账单还摊开着，你打算怎么接？\n'
            'A: 追问深圳分部回款周期\n'
            'B: 替她把文件边角压平\n'
            'C: 直接翻看压在最下面的签字页\n'
        )
        parsed = sc.parse_stream_story(raw, allowed_speakers=['沈知韫'], partial=False, allow_player_dialogue=True)
        msgs = parsed['messages']
        self.assertEqual(len(msgs), 4)
        self.assertNotIn('<whisper>', msgs[0]['text'])
        self.assertNotIn('[低声旁白]', msgs[0]['text'])
        self.assertNotIn('<soft>', msgs[1]['text'])
        self.assertNotIn('[冷淡克制]', msgs[1]['text'])
        self.assertEqual(msgs[2]['speaker'], '徐志北')
        self.assertEqual(msgs[2]['text'], '我只是顺口问一句。')
        self.assertEqual(msgs[3]['speaker'], '沈知韫')
        self.assertIn('[压着倦意，声音微冷]', msgs[3]['text'])
        self.assertIn('<slow>先算清楚</slow>', msgs[3]['text'])
        self.assertIn('<whisper>别声张。</whisper>', msgs[3]['text'])

    def test_zone0_zone1_whitelist_harmony_slimming_and_silent_rewrite(self):
        z0_n = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        z0_f = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='faithful')
        z0_s = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='silent')
        self.assertLess(len(z0_n), 9600)
        self.assertLess(len(z0_f), 9600)
        self.assertLess(len(z0_s), 9600)
        self.assertIn('自主神经生理本能反应', z0_n)
        self.assertIn('char.徐志北', z0_f)
        self.assertNotIn('※索引key※', z0_f)
        self.assertNotIn('系统推演：当前可选行动', z0_f)
        self.assertIn('主角档位（自然流畅）', z0_n)
        self.assertIn('自然连贯 [D:徐志北]', z0_n)
        self.assertIn('主角档位（克制忠实）', z0_f)
        self.assertIn('≤5句忠实 [D:徐志北]', z0_f)
        self.assertIn('主角档位（仅动作感官）', z0_s)
        self.assertIn('禁输出 [D:徐志北]', z0_s)
        self.assertNotIn('自然连贯 [D:徐志北]', z0_s)
        self.assertNotIn('[D:晚辈] 行，我知道了', z0_s)
        self.assertIn('自然活人口语', z0_f)
        self.assertIn('五维直白显影 × 稀疏自然契机', z0_f)
        self.assertIn('画声分轨原则', z0_f)

        state3 = dict(self.state, cast=['沈知韫', '苏婉青', '徐念薇'])
        z1_n = sc.build_zone1_scene(ROOT, state3, state3['cast'], [], self.memory_text, mode='dual_stream_v2', protagonist_style='natural')
        z1_f = sc.build_zone1_scene(ROOT, state3, state3['cast'], [], self.memory_text, mode='dual_stream_v2', protagonist_style='faithful')
        z1_s = sc.build_zone1_scene(ROOT, state3, state3['cast'], [], self.memory_text, mode='dual_stream_v2', protagonist_style='silent')
        self.assertLess(len(z1_f), 8500)
        self.assertNotIn('<<< char.徐志北', z1_f)
        self.assertNotIn('※索引key※', z1_f)
        self.assertIn('自然流畅模式下允许围绕当前意图自然交锋的 [D:徐志北]', z1_n)
        self.assertIn('克制忠实模式下另允许 ≤5 句紧扣玩家原意图的 [D:徐志北]', z1_f)
        self.assertIn('严禁 [D:徐志北]', z1_s)

        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        spec = sc.build_settlement_spec(
            ROOT, state3, proj, text='聊聊', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        self.assertLess(len(spec['system_prompt']), 12000)
        self.assertIn('欲拒还迎_嘴硬心软', spec['system_prompt'])
        self.assertNotIn('SHAME_EVENTS', spec['system_prompt'])
        self.assertNotIn('运行时数据层', spec['system_prompt'])

    def test_c_streak_intel002_delivered_gifts_and_incremental_recalled_memories(self):
        rich_state = dict(
            self.state,
            location='徐家主宅',
            cast=['沈知韫', '苏婉青'],
            panels=[
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 70 | 商业嗅觉 30',
                '[沈知韫] 好感 95 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
                '[苏婉青] 好感 50 | 羞耻 95 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
            ],
            mechanics={
                'c_streak': {'沈知韫': {'count': 2, 'last_tag': 'C烈度_轻度'}},
                'secrets_unlocked': ['INTEL-002'],
            },
            delivered_items=[
                {'name': '手工红茶礼盒', 'recipient': '沈知韫'},
                {'name': '水彩颜料盒', 'recipient': '徐念薇'},
            ],
            items=[{'id': 'ITEM-001', 'name': '温热精油', 'quantity': 1, 'fields': {'描述': '精油'}}],
        )
        brief = sc.compile_state_qualitative_brief(rich_state, self.memory_text, text='抚摸她的腰')
        self.assertIn('近轮连续高压接触(2轮', brief)
        self.assertIn('此前身份已经揭穿，尚无有效掩护承诺', brief)
        self.assertNotIn('主宅探访见闻事后会向丈夫徐承邺汇报', brief)

        proj = {
            'text': '【L1】当前回合',
            'current': None,
            'index': [],
            'transfers': {},
            'recalled_old_entries': [
                {'layer': 'L2', 'range': '3', 'body': '【3】沈知韫曾约定下周三复核深圳分部合同。'}
            ],
            'limits': {'round_chars': 600},
        }
        full_delta = json.loads(sc.build_user_delta(
            ROOT, rich_state, proj, history=[], new_history_only=[],
            text='提起红茶', selected=None, resolved_op=None, intent_evidence=None,
            preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '12:15'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, include_full_anchor=True, mode='dual_stream_v2',
        ))
        self.assertIn('held_items', full_delta)
        self.assertNotIn('items', full_delta)
        self.assertEqual(full_delta['held_items'][0]['desc'], '精油')
        self.assertEqual(full_delta.get('delivered_gifts_to_cast'), [{'name': '手工红茶礼盒', 'recipient': '沈知韫'}])

        inc_delta = json.loads(sc.build_user_delta(
            ROOT, rich_state, proj, history=[], new_history_only=[],
            text='深圳分部合同怎么了', selected=None, resolved_op=None, intent_evidence=None,
            preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '12:20'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
        ))
        self.assertIn('recalled_memories', inc_delta)
        self.assertIn('深圳分部合同', inc_delta['recalled_memories'][0]['body'])

    def test_custom_system_rules_primary_and_settlement_isolated_and_unlimited(self):
        import tempfile
        import importlib.util
        import interaction_runtime as ir

        base_z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        dummy_proj = {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        dummy_contract = {'checks': {'intent': '', 'knowledge': '', 'action': '', 'pace': ''}, 'resolution': None}
        base_settle = sc.build_settlement_spec(
            ROOT, self.state, dummy_proj, '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            {}, dummy_contract, None,
        )

        # Disabled rules must produce 100% byte-identical Zone 0 and Stage 2 system prompts.
        long_primary = ('主模型电影质感约束。' * 1500).strip()  # > 13,500 chars (no artificial cap!)
        long_settle = ('副模型额外审计偏好。' * 1500).strip()   # > 13,500 chars (no artificial cap!)
        off_prefs = {
            'custom_rules_enabled': False,
            'custom_rules_position': 'append',
            'custom_rules_text': long_primary,
            'settlement_custom_rules_enabled': False,
            'settlement_custom_rules_position': 'append',
            'settlement_custom_rules_text': long_settle,
        }
        self.assertEqual(sc.build_zone0_global(ROOT, mode='dual_stream_v2', custom_rules=off_prefs), base_z0)
        settle_off = sc.build_settlement_spec(
            ROOT, self.state, dummy_proj, '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            {}, dummy_contract, None, settlement_custom_rules=off_prefs,
        )
        self.assertEqual(settle_off['system_prompt'], base_settle['system_prompt'])
        self.assertEqual(settle_off['system_sha256'], base_settle['system_sha256'])

        # Primary ON (append & prepend) affects ONLY Zone 0, never Stage 2!
        primary_append_prefs = {**off_prefs, 'custom_rules_enabled': True, 'custom_rules_position': 'append'}
        z0_app = sc.build_zone0_global(ROOT, mode='dual_stream_v2', custom_rules=primary_append_prefs)
        self.assertTrue(z0_app.startswith(base_z0))
        self.assertIn(long_primary, z0_app)
        self.assertNotIn(long_settle, z0_app)

        primary_prepend_prefs = {**off_prefs, 'custom_rules_enabled': True, 'custom_rules_position': 'prepend'}
        z0_pre = sc.build_zone0_global(ROOT, mode='dual_stream_v2', custom_rules=primary_prepend_prefs)
        self.assertTrue(z0_pre.startswith('【玩家自定义系统级规则'))
        self.assertTrue(z0_pre.endswith(base_z0))

        # Stage 2 remains untouched when only primary rule is enabled.
        settle_with_primary_only = sc.build_settlement_spec(
            ROOT, self.state, dummy_proj, '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            {}, dummy_contract, None, settlement_custom_rules=primary_append_prefs,
        )
        self.assertEqual(settle_with_primary_only['system_prompt'], base_settle['system_prompt'])

        # Settlement ON (append & prepend) affects ONLY Stage 2 system_prompt, never Zone 0!
        settle_append_prefs = {**off_prefs, 'settlement_custom_rules_enabled': True, 'settlement_custom_rules_position': 'append'}
        settle_app = sc.build_settlement_spec(
            ROOT, self.state, dummy_proj, '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            {}, dummy_contract, None, settlement_custom_rules=settle_append_prefs,
        )
        self.assertTrue(settle_app['system_prompt'].startswith(base_settle['system_prompt']))
        self.assertIn(long_settle, settle_app['system_prompt'])
        self.assertNotEqual(settle_app['system_sha256'], base_settle['system_sha256'])
        self.assertEqual(sc.build_zone0_global(ROOT, mode='dual_stream_v2', custom_rules=settle_append_prefs), base_z0)

        settle_prepend_prefs = {**off_prefs, 'settlement_custom_rules_enabled': True, 'settlement_custom_rules_position': 'prepend'}
        settle_pre = sc.build_settlement_spec(
            ROOT, self.state, dummy_proj, '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            {}, dummy_contract, None, settlement_custom_rules=settle_prepend_prefs,
        )
        self.assertTrue(settle_pre['system_prompt'].startswith('【玩家自定义后台结算规则'))
        self.assertTrue(settle_pre['system_prompt'].endswith(base_settle['system_prompt']))
        self.assertNotIn('user_tail', settle_pre)

        # user_tail: leaves Zone 0 / Stage 2 system_prompt 100% byte-identical and appends cleanly at User tail!
        primary_tail_prefs = {**off_prefs, 'custom_rules_enabled': True, 'custom_rules_position': 'user_tail'}
        self.assertEqual(sc.build_zone0_global(ROOT, mode='dual_stream_v2', custom_rules=primary_tail_prefs), base_z0)
        base_delta_raw = sc.build_user_delta(
            ROOT, self.state, dummy_proj, [], [], '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
        )
        tail_delta_raw = sc.build_user_delta(
            ROOT, self.state, dummy_proj, [], [], '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            custom_rules=primary_tail_prefs,
        )
        self.assertTrue(tail_delta_raw.startswith(base_delta_raw + '\n\n【玩家自定义规则（消息末尾补充'))
        self.assertTrue(tail_delta_raw.endswith(long_primary))
        # Append/prepend mode must NOT alter build_user_delta
        self.assertEqual(
            sc.build_user_delta(
                ROOT, self.state, dummy_proj, [], [], '测试输入', None, None, None,
                {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
                custom_rules=primary_append_prefs,
            ),
            base_delta_raw,
        )

        settle_tail_prefs = {**off_prefs, 'settlement_custom_rules_enabled': True, 'settlement_custom_rules_position': 'user_tail'}
        settle_tail = sc.build_settlement_spec(
            ROOT, self.state, dummy_proj, '测试输入', None, None, None,
            {'kind': 'system'}, {'memory_round': 1, 'phase': 'ready'}, self.memory_text,
            {}, dummy_contract, None, settlement_custom_rules=settle_tail_prefs,
        )
        self.assertEqual(settle_tail['system_prompt'], base_settle['system_prompt'])
        self.assertEqual(settle_tail['system_sha256'], base_settle['system_sha256'])
        self.assertTrue(settle_tail.get('user_tail', '').startswith('【玩家自定义后台结算规则（消息末尾补充'))
        self.assertTrue(settle_tail.get('user_tail', '').endswith(long_settle))

        # Persistence via save_story_prefs/load_story_prefs + preservation across 存档清理器.plan_reset().
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            saved = ir.save_story_prefs(td_path, {
                'custom_rules_enabled': True,
                'custom_rules_position': 'user_tail',
                'custom_rules_text': long_primary + '\r\n第二行',
                'settlement_custom_rules_enabled': True,
                'settlement_custom_rules_position': 'user_tail',
                'settlement_custom_rules_text': long_settle,
            })
            loaded = ir.load_story_prefs(td_path)
            self.assertEqual(loaded, saved)
            self.assertEqual(loaded['custom_rules_position'], 'user_tail')
            self.assertEqual(loaded['settlement_custom_rules_position'], 'user_tail')
            self.assertEqual(loaded['custom_rules_text'], long_primary + '\n第二行')
            self.assertEqual(loaded['settlement_custom_rules_text'], long_settle)

            (td_path / 'injection_core.py').write_text('# stub\n', encoding='utf-8')
            (td_path / 'round_runtime.py').write_text('# stub\n', encoding='utf-8')
            spec = importlib.util.spec_from_file_location('save_cleaner', ROOT / '存档清理器.py')
            cleaner = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cleaner)
            plan = cleaner.plan_reset(td_path)
            planned_paths = {row['path'].replace('\\', '/') for row in plan}
            self.assertNotIn(ir.STORY_PREFS_PATH, planned_paths, '存档清理器 must preserve .round-runtime/story/prefs.json')

    def test_xu_chengye_no_depravity_and_tiered_vigilance_channel_gate(self):
        import tempfile
        import save_store
        import injection_core as ic
        import round_runtime as rr
        import interaction_runtime as ir

        # 1. Default state & v3 normalize_state must never emit [徐承邺] 堕落
        base_txt = save_store.render_memory_txt(save_store.default_state(), save_store.default_layers())
        self.assertNotIn('[徐承邺] 堕落', base_txt)
        dirty_st = save_store.default_state()
        dirty_st['panels']['徐承邺'] = {'堕落': 10}
        st_mig = save_store.normalize_state(dirty_st)
        self.assertNotIn('徐承邺', st_mig['panels'])
        self.assertNotIn('[徐承邺] 堕落', save_store.render_memory_txt(st_mig, save_store.default_layers()))

        # 2. _validate_event_fields rejects 徐承邺 in depravity_events
        with self.assertRaises(rr.RoundError):
            rr._validate_event_fields(ROOT, ic, {
                'shame_events': {}, 'depravity_events': {'徐承邺': ['死亡查岗_沉沦期']},
                'ds_events': {}, 'affection_events': {}, 'host_events': [], 'vigilance_events': {},
            })

        # 3. Perception gate, multipliers, traces, defection, spillover, per-char decay, 5-tier thresholds & blindspot
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / 'mem.txt'
            st0 = save_store.default_state()
            mp.write_text(save_store.render_memory_txt(st0, save_store.default_layers()), encoding='utf-8')

            # 3a. Abroad + private room -> blocked (+0)
            ic.process_vigilance_system(
                {'苏婉青': ['异常行迹'], '沈知韫': ['目击确认']}, {}, str(mp),
                elapsed_hours=0, roll_home=False, active_cast=['苏婉青', '沈知韫'],
                event_evidences={'苏婉青': '卧室灯光昏暗，两人贴近低声交谈。', '沈知韫': '她轻声叹了口气。'},
                scene_privacy='private_room', enforce_channel_gate=True,
            )
            vig = ic._parse_vigilance_block(mp.read_text(encoding='utf-8'))
            self.assertEqual(vig['目标']['苏婉青']['警惕'], 0)
            self.assertEqual(vig['目标']['沈知韫']['警惕'], 0)

            # 3b. Real external channel -> 苏 14 / 沈 10 / 念薇 6 + 30% spillover to 徐志北 (9)
            ic.process_vigilance_system(
                {'苏婉青': ['异常行迹'], '沈知韫': ['异常行迹'], '徐念薇': ['异常行迹']}, {}, str(mp),
                elapsed_hours=0, roll_home=False, active_cast=['苏婉青', '沈知韫', '徐念薇'],
                event_evidences={
                    '苏婉青': '查岗电话里她停顿了两秒才开口敷衍过去。',
                    '沈知韫': '管家端茶推门时瞥见两人神色微变。',
                    '徐念薇': '物业保安顺口提了一句二少爷深夜离开画室。',
                },
                enforce_channel_gate=True,
            )
            vig = ic._parse_vigilance_block(mp.read_text(encoding='utf-8'))
            self.assertEqual(vig['目标']['苏婉青']['警惕'], 14)
            self.assertEqual(vig['目标']['沈知韫']['警惕'], 10)
            self.assertEqual(vig['目标']['徐念薇']['警惕'], 6)
            self.assertEqual(vig['目标']['徐志北']['警惕'], 9)
            self.assertIn('电话', vig['目标']['苏婉青']['动因'])
            self.assertIn('连带', vig['目标']['徐志北']['动因'])

            # 3c. Public vigilance hides 发现几率 / prob and exposes role_label + stage + reason
            pub = ir.parse_public_vigilance(mp.read_text(encoding='utf-8'), save_state=st0)
            pub_json = json.dumps(pub, ensure_ascii=False)
            self.assertNotIn('prob', pub_json)
            self.assertNotIn('发现几率', pub_json)
            su_pub = next(x for x in pub['targets'] if x['name'] == '苏婉青')
            self.assertEqual(su_pub['role_label'], '妻子 · 极敏')
            self.assertIn('电话', su_pub['reason'])

            # 3d. Per-character hourly decay (2h: 苏 -3 -> 11, 沈 -4 -> 6, 念薇 -6 -> 0 cleared, 志北 -4 -> 5)
            ic.process_vigilance_system({}, {}, str(mp), elapsed_hours=2, roll_home=False)
            vig = ic._parse_vigilance_block(mp.read_text(encoding='utf-8'))
            self.assertEqual(vig['目标']['苏婉青']['警惕'], 11)
            self.assertEqual(vig['目标']['沈知韫']['警惕'], 6)
            self.assertEqual(vig['目标']['徐念薇']['警惕'], 0)
            self.assertEqual(vig['目标']['徐念薇']['发现'], 0)
            self.assertEqual(vig['目标']['徐念薇']['动因'], '')
            self.assertEqual(vig['目标']['徐志北']['警惕'], 5)

            # 3e. Su Wanqing defected (x1.0) + traces bonus (+3) => 11 + 10 + 3 = 24
            ic.process_vigilance_system(
                {'苏婉青': ['异常行迹']}, {}, str(mp),
                elapsed_hours=0, roll_home=False, active_cast=['苏婉青'],
                event_evidences={'苏婉青': '公寓门禁记录显示访客深夜离开。'},
                traces={'苏婉青': [{'kind': 'mark', 'desc': '颈侧红痕', 'turns': 3}]},
                intel_state={'consumed': ['INTEL-002'], 'su_defection_confirmed': True},
                su_stats={'好感': 75, '羞耻': 45},
                enforce_channel_gate=True,
            )
            vig = ic._parse_vigilance_block(mp.read_text(encoding='utf-8'))
            self.assertEqual(vig['目标']['苏婉青']['警惕'], 24)

            # 3f. 5-tier return thresholds
            self.assertEqual(ic._vigilance_return_prob('苏婉青', 40), 0.15)
            self.assertEqual(ic._vigilance_return_prob('沈知韫', 40), 0.0)
            self.assertEqual(ic._vigilance_return_prob('沈知韫', 50), 0.10)
            self.assertEqual(ic._vigilance_return_prob('苏婉青', 65), 0.40)
            self.assertEqual(ic._vigilance_return_prob('沈知韫', 65), 0.30)
            self.assertEqual(ic._vigilance_return_prob('徐念薇', 85), 0.65)

            # 3g. Compiler blindspot note for 沈知韫 when 0 < vig < 45 & 动因 roundtrip via save_store
            st_brief = {'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': [], 'presence': {}}
            brief = sc.compile_state_qualitative_brief(st_brief, mp.read_text(encoding='utf-8'))
            self.assertIn('伦理盲区', brief)
            self.assertIn('争家业', brief)
            self.assertIn('门禁', mp.read_text(encoding='utf-8'))

            # 3h. Regression: heroines questioning host in open_public living room while 徐承邺 is abroad
            # (with daily words like "看见"/"消息"/"徐承邺" in evidence or prose) MUST be blocked cleanly
            # with zero vigilance gain, zero spillover to 徐志北, and empty filtered events (no bogus close-call/leverage).
            st_clean = save_store.default_state()
            mp_clean = Path(td) / 'mem_clean.txt'
            mp_clean.write_text(save_store.render_memory_txt(st_clean, save_store.default_layers()), encoding='utf-8')
            raw_vig_ev = {'沈知韫': ['异常行迹'], '徐念薇': ['异常行迹']}
            ev_map_living = {
                '沈知韫': '念薇刚从画室赶回来一路畅通，怎么偏偏你这辆车就撞上积水堵了两个钟头？',
                '徐念薇': '刚才路灯底下我看见你的车从西口直接拐上主道的，哪来的积水堵车。',
            }
            prose_living = (
                '你低声嘱咐苏婉青随便发条敷衍消息稳住大哥徐承邺，随后开车回到徐家主宅一楼客厅。'
                '狂风吹过平时绝难看见的轮廓。徐念薇冷声说：刚才路灯底下我看见你的车从西口直接拐上主道的。'
            )
            filtered_ev = ic.filter_vigilance_events(
                st_clean['vigilance'],
                raw_vig_ev,
                active_cast=['沈知韫', '徐念薇'],
                event_evidences=ev_map_living,
                scene_prose=prose_living,
                scene_privacy='open_public',
                intel_state=st_clean['intel'],
                su_stats=st_clean['panels']['苏婉青'],
                enforce_channel_gate=True,
                log_blocked=False,
            )
            self.assertEqual(filtered_ev, {})

            # Also blocks bogus out-of-town 眼线汇报 / 证据实锤 when evidence lacks any informant or external channel
            bogus_extra = ic.filter_vigilance_events(
                st_clean['vigilance'],
                {'沈知韫': ['眼线汇报', '证据实锤', '目击确认']},
                active_cast=['沈知韫', '徐念薇'],
                event_evidences={'沈知韫': '念薇刚从画室赶回来一路畅通，哪来的积水堵车？'},
                scene_prose=prose_living,
                scene_privacy='open_public',
                intel_state=st_clean['intel'],
                su_stats=st_clean['panels']['苏婉青'],
                enforce_channel_gate=True,
                log_blocked=False,
            )
            self.assertEqual(bogus_extra, {})

            # Direct process_vigilance_system with enforce_channel_gate=True must leave all 4 targets at 0
            ic.process_vigilance_system(
                raw_vig_ev, {}, str(mp_clean),
                elapsed_hours=0, roll_home=False, active_cast=['沈知韫', '徐念薇'],
                event_evidences=ev_map_living,
                scene_prose=prose_living,
                scene_privacy='open_public',
                enforce_channel_gate=True,
            )
            vig_clean = ic._parse_vigilance_block(mp_clean.read_text(encoding='utf-8'))
            for tname in ('沈知韫', '徐念薇', '苏婉青', '徐志北'):
                self.assertEqual(vig_clean['目标'][tname]['警惕'], 0, f'{tname} vigilance leaked')
                self.assertEqual(vig_clean['目标'][tname]['发现'], 0, f'{tname} discovery leaked')

            # Undefeated 苏婉青 mentioning in evidence still counts as 眼线汇报 for another target,
            # while defected 苏婉青 is blocked.
            su_tip = ic.filter_vigilance_events(
                st_clean['vigilance'],
                {'沈知韫': ['眼线汇报']},
                active_cast=['沈知韫', '苏婉青'],
                event_evidences={'沈知韫': '苏婉青悄悄留意到两人的异样动静。'},
                intel_state={'consumed': []},
                su_stats={'好感': 40, '羞耻': 80},
                enforce_channel_gate=True,
                log_blocked=False,
            )
            self.assertEqual(su_tip, {'沈知韫': ['眼线汇报']})
            su_tip_defected = ic.filter_vigilance_events(
                st_clean['vigilance'],
                {'沈知韫': ['眼线汇报']},
                active_cast=['沈知韫', '苏婉青'],
                event_evidences={'沈知韫': '苏婉青悄悄留意到两人的异样动静。'},
                intel_state={'consumed': ['INTEL-002'], 'su_defection_confirmed': True},
                su_stats={'好感': 75, '羞耻': 45},
                enforce_channel_gate=True,
                log_blocked=False,
            )
            self.assertEqual(su_tip_defected, {})

            # Filtered-out vigilance events must NOT trigger bogus vigilance_close_call adrenaline_window
            st_adr = save_store.default_state()
            meta_adr = ic.advance_intimate_state(
                st_adr,
                {'vigilance_events': filtered_ev},
                scene_state={'intimate_active': False, 'privacy': 'open_public', 'present_actors': ['沈知韫', '徐念薇']},
                active_cast=['沈知韫', '徐念薇'],
                category='A',
            )
            self.assertEqual(meta_adr.get('adrenaline_mounted') or [], [])
            self.assertEqual(st_adr['intimate']['adrenaline_window']['沈知韫']['turns'], 0)
            self.assertEqual(st_adr['intimate']['adrenaline_window']['徐念薇']['turns'], 0)

    def test_attribute_rebalance_plan_b_invariants(self):
        """Plan B (P0+P1+P2) comprehensive invariants."""
        import tempfile
        import injection_core as ic
        import save_store
        import story_progression as sp

        # 1. Opening baselines & leverage_charges persistence roundtrip
        st0 = save_store.default_state()
        self.assertEqual(st0['panels']['沈知韫']['好感'], 52)
        self.assertEqual(st0['panels']['沈知韫']['羞耻'], 100)
        self.assertEqual(st0['panels']['徐念薇']['羞耻'], 96)
        self.assertEqual(st0['panels']['苏婉青']['羞耻'], 92)
        self.assertEqual(st0['intel']['leverage_charges'], 0)
        st0['intel']['leverage_charges'] = 2
        rendered0 = save_store.render_memory_txt(st0, save_store.default_layers())
        self.assertIn('商业杠杆护盾：剩余 2 次', rendered0)
        self.assertEqual(sp.parse_intel_block(rendered0)['leverage_charges'], 2)
        st_rt = save_store.normalize_state(st0)
        self.assertEqual(st_rt['intel']['leverage_charges'], 2)

        # 2. Passive EXP curve 20/50/110/220
        tiers = sp.passive_levels(ROOT)
        self.assertEqual([t['cost'] for t in tiers], [0, 20, 50, 90, 150])

        # 3. Charm <68 penalty tier + fluid lock creampie >=3 floor (58 vs 54)
        low_c = ic.charm_tier_info(64)
        self.assertEqual(low_c['name'], '朴素直接')
        self.assertEqual(low_c['release_vigor_cost'], 12)
        self.assertEqual(low_c['bt_floor'], 70)
        self.assertEqual(ic.charm_tier_info(70)['name'], '清俊克制')
        self.assertEqual(ic.fluid_lock_floor_for_turns(5, creampie_count=0), 54)
        self.assertEqual(ic.fluid_lock_floor_for_turns(5, creampie_count=3), 58)

        # 4. Orgasm multiplier soft cap 1.50, edging_streak >=3 (+0.15) & vigor <15 (-0.15)
        max_m, _ = ic._compute_orgasm_mult(
            100, 100, host_charm=100, body_dev={'沈知韫': {'foot': 90}}, char_name='沈知韫',
            body_acts={'沈知韫': ['foot']}, host_desire=95, edging_streak=4, host_vigor=100, creampie_count=5,
        )
        self.assertEqual(max_m, 1.50)
        m_base, _ = ic._compute_orgasm_mult(60, 20, host_charm=70, host_desire=50, edging_streak=0, host_vigor=60, creampie_count=0)
        m_edge3, _ = ic._compute_orgasm_mult(60, 20, host_charm=70, host_desire=90, edging_streak=3, host_vigor=60, creampie_count=0)
        m_tired, _ = ic._compute_orgasm_mult(60, 20, host_charm=70, host_desire=50, edging_streak=0, host_vigor=10, creampie_count=0)
        self.assertAlmostEqual(m_edge3 - m_base, 0.15, places=4)
        self.assertAlmostEqual(m_base - m_tired, 0.15, places=4)

        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / 'mem.txt'
            st = save_store.default_state()
            # 5. Lv.3 no longer stacks unconditional fatigue shame; Lv.4 intact_defense requires control>=15 & 75% mitigation cap
            st['panels']['沈知韫'].update({'好感': 80, '羞耻': 90, '堕落': 0, '体力': 50, '被动': 3})
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            sh_tired = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, str(mp))['沈知韫']
            st['panels']['沈知韫']['体力'] = 80
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            sh_fresh = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, str(mp))['沈知韫']
            self.assertEqual(sh_fresh, sh_tired)

            # High aff keeps >60 tier (-6 for SHAME_04); stacked mitigations capped at 75% (min -2 on -6)
            aff_lv3 = ic.process_affection_system({}, {'沈知韫': ['C烈度_重度']}, str(mp))['沈知韫']
            self.assertEqual(aff_lv3, 74)  # raw -6 (>60 tier), passive Lv.3 does not mitigate heavy SHAME_04
            aff_stacked = ic.process_affection_system(
                {}, {'沈知韫': ['C烈度_重度']}, str(mp),
                business_leverage=True, host_charm=95,
            )['沈知韫']
            self.assertEqual(aff_stacked, 77)  # business leverage halves -6 -> -3 (above 75% cap floor -2)
            st['panels']['沈知韫']['被动'] = 4
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            aff_lv4 = ic.process_affection_system(
                {}, {'沈知韫': ['C烈度_重度']}, str(mp),
                control_map={'沈知韫': 20},
            )['沈知韫']
            self.assertEqual(aff_lv4, 74)  # control alone does not soften heavy SHAME_04 drop

            # 6. Same-turn shame_cap clamp after depravity rise + clean A-tier gentle recovery (+5 cap 30) + nap +15
            prev_paths = (ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
            try:
                ic.BASE_DIR = td
                ic.DATA_DIR = str(Path(td) / '存档')
                ic.MEMORY_FILE = str(Path(td) / save_store.RENDERED_MEMORY_PATH)
                ic.ITEM_FILE = str(Path(td) / save_store.RENDERED_ITEMS_PATH)
                ic.DATA_JSON_FILE = str(Path(td) / 'data.json')
                st['panels']['沈知韫'].update({'羞耻': 98, '堕落': 0, '体力': 20, '被动': 0, '欲望': 10})
                save_store.save_bundle(td, st, save_store.default_layers())
                ic.apply_story_events(
                    {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'depravity_events': {'沈知韫': ['内射_首次核爆']}},
                    None, 1, action_category='C', active_cast=['沈知韫'],
                )
                st_c_after, _, _ = save_store.load_bundle(td)
                # C轻 interaction reduces shame 98 -> 96 (depravity remains 0, cap 100) and stamina 20 -> 18
                self.assertEqual(st_c_after['panels']['沈知韫']['羞耻'], 96)
                self.assertEqual(st_c_after['panels']['沈知韫']['体力'], 18)

                st['panels']['沈知韫'].update({'体力': 20, '欲望': 10})
                save_store.save_bundle(td, st, save_store.default_layers())
                ic.apply_story_events({}, None, 2, action_category='A', active_cast=['沈知韫'])
                st_a_after, _, _ = save_store.load_bundle(td)
                self.assertEqual(st_a_after['panels']['沈知韫']['体力'], 20)
            finally:
                ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev_paths

            st['panels']['沈知韫'].update({'体力': 20, '欲望': 10})
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            panels_nap = ic.process_desire_stamina_system({'沈知韫': ['恢复_小憩']}, str(mp))
            self.assertEqual(panels_nap['沈知韫']['体力'], 35)  # 20 + 15

            # 7. Independent biz settlement + primary 100% / secondary 50% synergy + biz >= 80 (+15%)
            st['panels']['系统宿主'].update({'积分': 0, '经验值': 0, '商业嗅觉': 80})
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            host_res = ic.process_host_system(['侵蚀_防线坍塌', '商业_信息获取'], {}, str(mp))
            # 深局棋手(嗅觉80+)主轨36积分/25经验 + 商业嗅觉独立+4
            self.assertEqual(host_res['积分'], 36)
            self.assertEqual(host_res['经验值'], 25)
            self.assertEqual(host_res['商业嗅觉'], 84)  # +4 independent

            st_v = save_store.default_state()
            mp.write_text(save_store.render_memory_txt(st_v, save_store.default_layers()), encoding='utf-8')
            ic.process_vigilance_system(
                {'苏婉青': ['异常行迹']}, {}, str(mp),
                elapsed_hours=0, roll_home=False, active_cast=['苏婉青'],
                event_evidences={'苏婉青': '查岗电话里她声音微顿。'},
                enforce_channel_gate=True, host_biz=85, leverage_active=True,
            )
            vig = ic._parse_vigilance_block(mp.read_text(encoding='utf-8'))
            # Base 10 * 1.4 = 14 -> biz 80+ *0.85 = 12 -> leverage -10 => 2
            self.assertEqual(vig['目标']['苏婉青']['警惕'], 2)

        # 8. body_dev +4/+8, max 2 focus zones, edging_streak >= 3 vigor -2, single-turn Charm cap +1
        st_i = save_store.default_state()
        st_i['panels']['系统宿主']['魅力'] = 72
        st_i['intimate']['body_dev']['沈知韫']['foot'] = 44
        st_i['intimate']['scene_active'] = True
        st_i['intimate']['host_phys'] = {'desire': 90, 'climax': 85, 'vigor': 50, 'release_count': 0, 'edging_streak': 2, 'fetishes': []}
        body_facts = [
            {
                'order': i, 'message_index': 0, 'offset': 0, 'evidence': zone,
                'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
                'region': zone, 'observers': [], 'occurred': True, 'result': 'confirmed',
                'zone': zone, 'eligible': True,
            }
            for i, zone in enumerate(['oral', 'chest', 'foot', 'hand'])
        ]
        meta = ic.advance_intimate_state(
            st_i,
            {'shame_events': {'沈知韫': ['C烈度_深度']}},
            scene_state={'body_acts': {'沈知韫': ['mouth', 'chest', 'waist', 'foot', 'hand']}},
            active_cast=['沈知韫'],
            category='C',
            charm_gained_this_turn=True,
            facts=body_facts,
        )
        # Only 2 zones developed (signature 'foot' prioritized + 1 other)
        developed = [z for z, v in st_i['intimate']['body_dev']['沈知韫'].items() if (v > 0 and z != 'foot') or (z == 'foot' and v > 44)]
        self.assertEqual(len(developed), 2)
        self.assertEqual(st_i['intimate']['body_dev']['沈知韫']['foot'], 55)  # 44 + round(8*1.35)=11
        self.assertEqual(meta['charm_milestone_gain'], 0)  # capped because charm_gained_this_turn=True
        self.assertEqual(st_i['panels']['系统宿主']['魅力'], 72)
        self.assertEqual(st_i['intimate']['host_phys']['edging_streak'], 3)
        self.assertLessEqual(st_i['intimate']['host_phys']['vigor'], 43)  # extra -2 edging fatigue

        # 9. Shop unlock_req (SHOP-011..014) + Compiler Plan B briefings
        cat = {it['id']: it for it in sp.load_shop_catalog(ROOT)['items']}
        ok11_charm = sp.evaluate_unlock_req(cat['SHOP-011']['unlock_req'], 0, {'沈知韫': 52}, max_depravity=0, host_charm=75)
        ok11_aff = sp.evaluate_unlock_req(cat['SHOP-011']['unlock_req'], 0, {'沈知韫': 72}, max_depravity=0, host_charm=70)
        ok11_low = sp.evaluate_unlock_req(cat['SHOP-011']['unlock_req'], 0, {'沈知韫': 60}, max_depravity=0, host_charm=70)
        self.assertTrue(ok11_charm['unlocked'])
        self.assertTrue(ok11_aff['unlocked'])
        self.assertFalse(ok11_low['unlocked'])
        ok14_low = sp.evaluate_unlock_req(cat['SHOP-014']['unlock_req'], 20, {'沈知韫': 60}, max_depravity=5, host_charm=70)
        ok14_ok = sp.evaluate_unlock_req(cat['SHOP-014']['unlock_req'], 20, {'沈知韫': 40}, max_depravity=10, host_charm=70)
        ok14_aff = sp.evaluate_unlock_req(cat['SHOP-014']['unlock_req'], 20, {'沈知韫': 72}, max_depravity=0, host_charm=70)
        self.assertFalse(ok14_low['unlocked'])
        self.assertTrue(ok14_ok['unlocked'])
        self.assertTrue(ok14_aff['unlocked'])

        st_b = save_store.default_state()
        st_b['panels']['系统宿主']['商业嗅觉'] = 85
        st_b['panels']['沈知韫']['怀孕'] = True
        st_b['intel']['leverage_charges'] = 2
        st_b['intimate']['scene_active'] = True
        st_b['intimate']['host_phys'].update({'desire': 90, 'climax': 85, 'edging_streak': 3, 'vigor': 12})
        mem_b = save_store.render_memory_txt(st_b, save_store.default_layers())
        brief_b = sc.compile_state_qualitative_brief(
            {
                'location': '徐家主宅',
                'cast': ['沈知韫'],
                'panels': [ln for ln in mem_b.splitlines() if ln.startswith('[') and ']' in ln],
                'presence': {},
                'intimate': st_b['intimate'],
                'physiology': {'沈知韫': {'pregnancy_stage': 'observed'}},
            },
            mem_b,
        )
        self.assertIn('深局棋手', brief_b)
        self.assertIn('极限控场', brief_b)
        self.assertIn('动作略沉', brief_b)
        self.assertIn('商业牵制底气（余2次', brief_b)
        self.assertIn('只知道周期有变化', brief_b)

        # 10. Event registry table sync in 一键注入指南.txt & frontend parity checks
        reg = rr._event_registry(ROOT, ic)
        self.assertEqual(len(reg), 6)
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn('levObj.remaining_charges', js_txt)
        self.assertIn('intel-tier-strip is-five', js_txt)
        self.assertIn('host_charm_tier: w.host_charm_tier', js_txt)
        self.assertIn('intimate: w.intimate', js_txt)

    def test_living_character_agency_plan_b_five_pillars(self):
        """Five-pillar living character agency (anti-puppetry) invariants."""
        import copy
        import save_store
        import story_progression as sp

        # 1. Pillar 1: De-numericized qualitative brief + role-specific tiers + micro-trend
        st = save_store.default_state()
        st['npc_mind']['沈知韫']['aff_delta_last'] = 4
        st['npc_mind']['徐念薇']['aff_delta_last'] = -3
        mem_txt = save_store.render_memory_txt(st, save_store.default_layers())
        state3 = {
            'location': '徐家主宅',
            'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'panels': [ln for ln in mem_txt.splitlines() if ln.startswith('[') and ']' in ln],
            'presence': st['presence'],
            'intimate': st['intimate'],
            'mechanics': st['mechanics'],
            'npc_mind': st['npc_mind'],
        }
        brief = sc.compile_state_qualitative_brief(state3, mem_txt)
        self.assertIn('近期关系明显升温', brief)
        self.assertIn('近期关系明显受损', brief)
        self.assertNotIn('近期关系变化+4', brief)
        self.assertNotIn('近期关系变化-3', brief)
        self.assertNotIn('未消芥蒂', brief)
        self.assertNotIn('好感82/羞耻100/堕落0', brief)
        self.assertNotIn('凡人体质', brief)
        self.assertNotIn('好感天花板85未解锁', brief)

        # 2. Pillar 2: npc_mind normalization, sanitizer whitelist, TTL decay & overnight cooling
        upgraded = save_store.normalize_state({})
        self.assertEqual(set(upgraded['npc_mind'].keys()), set(save_store.NPC_MIND_TARGETS))
        cat = sp.load_world_beats(ROOT, optional=True)
        dstate = sp.parse_director_block(mem_txt)
        san = sp._sanitize_director_echo(
            {
                'mind_updates': {
                    '徐念薇': {'mood': '被敷衍戳得有点堵', 'preoccupation': '改画展二稿', 'impression': '觉得志北今天话里有话'},
                    '路人甲': {'mood': '非法角色应被过滤'},
                    '沈知韫': {'mood': '无'},
                }
            },
            cat, dstate, is_action=True,
        )
        self.assertIn('mind_updates', san)
        self.assertIn('徐念薇', san['mind_updates'])
        self.assertNotIn('路人甲', san['mind_updates'])
        self.assertNotIn('沈知韫', san['mind_updates'])

        st_m = copy.deepcopy(st)
        sp.advance_npc_mind(st_m, san['mind_updates'], active_cast=['徐念薇'], aff_deltas={'徐念薇': 2})
        self.assertEqual(st_m['npc_mind']['徐念薇']['mood'], '被敷衍戳得有点堵')
        self.assertEqual(st_m['npc_mind']['徐念薇']['mood_ttl'], 2)
        self.assertEqual(st_m['npc_mind']['徐念薇']['aff_delta_last'], 2)
        self.assertEqual(len(st_m['npc_mind']['徐念薇']['impressions']), 1)
        # Next turn decays mood_ttl 2 -> 1 (still present)
        sp.advance_npc_mind(st_m, None, active_cast=['徐念薇'])
        self.assertEqual(st_m['npc_mind']['徐念薇']['mood_ttl'], 1)
        self.assertTrue(st_m['npc_mind']['徐念薇']['mood'])
        # Overnight clears mood immediately while keeping subjective impression & preoccupation
        sp.advance_npc_mind(st_m, None, active_cast=['徐念薇'], overnight=True)
        self.assertEqual(st_m['npc_mind']['徐念薇']['mood'], '')
        self.assertEqual(st_m['npc_mind']['徐念薇']['mood_ttl'], 0)
        self.assertEqual(st_m['npc_mind']['徐念薇']['preoccupation'], '改画展二稿')
        self.assertEqual(len(st_m['npc_mind']['徐念薇']['impressions']), 1)

        # 3 & 4. Pillar 3 & 4: Zone 0 anti-puppetry, Zone 2 cast_mind (cast-only), scene_entry_residue (turn 1 only), lateral hint
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='faithful')
        self.assertLess(len(z0), 9600)
        for token in ('活人本位与实感推进', '人物各有正在处理的事务', '紧扣眼前证据与在场关系决定她如何接话', '也会判断失误'):
            self.assertIn(token, z0)

        z1 = sc.build_zone1_scene(ROOT, state3, state3['cast'], [], mem_txt, mode='dual_stream_v2')
        self.assertLess(len(z1), 8500)
        self.assertIn('【关系敏感度与伦理盲区】', z1)

        proj = {'text': '【L1】周日午宴', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        d1 = json.loads(sc.build_user_delta(
            ROOT, state3, proj, history=[], new_history_only=[],
            text='坐下倒水', selected=None, resolved_op=None, intent_evidence=None,
            preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '12:15'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, include_full_anchor=True, mode='dual_stream_v2',
            director_roll={'scene_turns_in_place': 1},
        ))
        self.assertIn('cast_mind', d1)
        self.assertNotIn('徐承邺', d1['cast_mind']['people'])
        self.assertIn('scene_entry_residue', d1)
        self.assertIn('沈知韫', d1['scene_entry_residue']['moments'])
        self.assertIn('自然交锋', d1['output_format'])
        self.assertIn('各自知情范围与性格防线', d1['output_format'])

        # Turn 2 in same place omits scene_entry_residue
        d2 = json.loads(sc.build_user_delta(
            ROOT, state3, proj, history=[], new_history_only=[],
            text='继续聊', selected=None, resolved_op=None, intent_evidence=None,
            preview_cost={'before': 95, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '12:30'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, include_full_anchor=False, mode='dual_stream_v2',
            director_roll={'scene_turns_in_place': 2},
        ))
        self.assertNotIn('scene_entry_residue', d2)

        # 5. Pillar 5 + Stage 2 budget & mind_updates piggyback
        settle = sc.build_settlement_spec(
            ROOT, state3, proj, text='聊聊', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '12:15'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        self.assertLess(len(settle['system_prompt']), 12500)
        self.assertIn('mind_updates', settle['system_prompt'])
        self.assertIn('director_context', settle['user_context'])

        # 6. Post-audit hardening assertions (P1-1 / P1-2 / P1-3 / P2-1 / P2-2)
        # P1-1: prologue_active suppresses scene_entry_residue on Turn 1 unless move_player
        state_pro = dict(state3, prologue_active=True)
        d_pro = json.loads(sc.build_user_delta(
            ROOT, state_pro, proj, history=[], new_history_only=[],
            text='继续聊', selected=None, resolved_op=None, intent_evidence=None,
            preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '12:15'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, include_full_anchor=True, mode='dual_stream_v2',
            director_roll={'scene_turns_in_place': 1},
        ))
        self.assertNotIn('scene_entry_residue', d_pro)
        d_pro_move = json.loads(sc.build_user_delta(
            ROOT, dict(state_pro, location='工作室', cast=['徐念薇']), proj, history=[], new_history_only=[],
            text='去画室', selected=None, resolved_op={'code': 'move_player', 'destination': '工作室'}, intent_evidence=None,
            preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '19:30'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, include_full_anchor=True, mode='dual_stream_v2',
            director_roll={'scene_turns_in_place': 1},
        ))
        self.assertIn('scene_entry_residue', d_pro_move)
        self.assertNotIn('晚霞', d_pro_move['scene_entry_residue']['moments']['徐念薇'])

        # P1-1 room-level present_actors filter + P1-2 no cross-location mismatch
        snap_room = sp.build_scene_entry_snapshot(
            ROOT, '徐家主宅', ['沈知韫', '徐念薇'], clock={'day': 1, 'time': '23:30'}, present_actors=['徐念薇'],
        )
        self.assertEqual(list(snap_room.keys()), ['徐念薇'])
        snap_shen_studio = sp.build_scene_entry_snapshot(ROOT, '工作室', ['沈知韫'], clock={'day': 1, 'time': '15:00'})
        self.assertNotIn('厨房', snap_shen_studio['沈知韫'])
        snap_su_comp = sp.build_scene_entry_snapshot(ROOT, '公司', ['苏婉青'], clock={'day': 1, 'time': '11:00'})
        self.assertNotIn('餐边柜', snap_su_comp['苏婉青'])

        # P1-3: K01 hard guard blocks non-Shen mind_updates & new_thread when locked; allows Shen or when unlocked
        k01_locked = sp._sanitize_director_echo(
            {
                'new_thread': {'who': ['徐念薇'], 'topic': '遗嘱写着唯一合法继承人是志北', 'tension': 'hard'},
                'mind_updates': {
                    '徐念薇': {'impression': '怀疑遗嘱写着千亿家产唯一合法继承人是志北', 'mood': '略显烦躁不想寒暄'},
                    '沈知韫': {'preoccupation': '独守遗嘱秘密怕志北察觉'},
                },
            },
            cat, dstate, is_action=True, secrets_unlocked=(),
        )
        self.assertNotIn('new_thread', k01_locked)
        self.assertNotIn('impression', k01_locked['mind_updates']['徐念薇'])
        self.assertEqual(k01_locked['mind_updates']['徐念薇']['mood'], '略显烦躁不想寒暄')
        self.assertIn('沈知韫', k01_locked['mind_updates'])
        k01_unlocked = sp._sanitize_director_echo(
            {'mind_updates': {'徐念薇': {'impression': '已知遗嘱写着唯一合法继承人是志北'}}},
            cat, dstate, is_action=True, secrets_unlocked=('K01',),
        )
        self.assertIn('impression', k01_unlocked['mind_updates']['徐念薇'])

        # P2-1 & P2-2: no internal cast_mind literal in Zone 0, single_prefix_v2 parity, healthy Zone 0/1 headroom
        self.assertNotIn('`cast_mind`', z0)
        z0_single = sc.build_zone0_global(ROOT, mode='single_prefix_v2', protagonist_style='faithful')
        self.assertIn('mind_updates', z0_single)
        self.assertLess(len(z0), 9600)
        self.assertLess(len(z1), 8500)

    def test_v230_cache_stability_lossless_offstage_and_stage2_quality(self):
        """Verify Batch 1/2 guarantees:
        1) Zone 1 stays 100% byte-identical across 5 turns with offstage refs & mid-scene vig/intl flips;
        2) Zone 2 delivers 100% lossless offstage profile + directional address lock + single-shot craft guides;
        3) anchor_history_mode balanced vs full preserves last 2 turns verbatim;
        4) Stage 2 sys.* formula slimming preserves ALL 12 core AI trigger criteria & zero anchor truncation;
        5) Stage 2 mechanical pre-repair cleans noop 徐承邺 vigilance & disallowed task while rejecting real errors.
        """
        import interaction_runtime as ir

        mem_txt = (ROOT / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        base_state = {
            'location': '徐家主宅', 'cast': ['沈知韫'],
            'panels': [
                '[宿主] 体力 90 | 精力 100 | 魅力 60',
                '[沈知韫] 位置 徐家主宅 | 体力 85 | 好感 40 | 羞耻 20 | 欲望 15 | 堕落 10 | 警惕 10',
            ],
            'presence': {'沈知韫': {'location': '徐家主宅'}, '徐承邺': {'location': '外地'}},
            'intimate': {'scene_active': False, 'session_beats': 0, 'privacy': 'open_public', 'present_actors': ['沈知韫']},
            'tasks': [], 'items': [], 'deployed_items': [],
        }
        frozen_flags = {'vig': False, 'intl': False}

        # (1) Zone 1 byte-identical across 5 turns even when desire/vigilance spikes & offstage refs vary.
        z1_base = sc.build_zone1_scene(ROOT, base_state, ['沈知韫'], (), memory_text=mem_txt, mode='dual_stream_v2', frozen_flags=frozen_flags)
        hot_state = dict(base_state)
        hot_state['panels'] = [
            '[宿主] 体力 70 | 精力 90 | 魅力 60',
            '[沈知韫] 位置 徐家主宅 | 体力 60 | 好感 55 | 羞耻 60 | 欲望 85 | 堕落 45 | 警惕 45',
        ]
        hot_state['intimate'] = {'scene_active': True, 'session_beats': 2, 'privacy': 'private_room', 'present_actors': ['沈知韫']}
        hot_mem = mem_txt + '\n徐承邺_沈知韫：警惕 35 | 发现 1 | 发现几率 10\n'
        z1_hot = sc.build_zone1_scene(ROOT, hot_state, ['沈知韫'], (), memory_text=hot_mem, mode='dual_stream_v2', frozen_flags=frozen_flags)
        self.assertEqual(z1_base, z1_hot, 'Zone 1 MUST remain 100% byte-identical under frozen_flags')

        # (2) Zone 2 delivers 100% lossless offstage profile + 徐志北->徐承邺 address lock + single-shot guides.
        s_delta_1 = {}
        d1 = json.loads(sc.build_user_delta(
            ROOT, hot_state, {'text': '', 'omitted_count': 0}, [], [], '顺便提一下徐承邺在电话里的事',
            None, None, None, None, {'clock': {'day': 1, 'time': '20:00'}, 'memory_round': 1, 'phase': 'ready'},
            hot_mem, include_full_anchor=True, mode='dual_stream_v2',
            references=[{'name': '徐承邺', 'matched_aliases': ['二叔'], 'basis': 'input'}],
            injected_refs=(), zone1_flags=frozen_flags, injected_guides=(), session_delta_out=s_delta_1,
        ))
        self.assertIn('referenced_offstage', d1)
        off_names = [c['name'] for c in d1['referenced_offstage']['characters']]
        self.assertIn('徐承邺', off_names)
        self.assertIn('徐承邺', s_delta_1['newly_injected_refs'])
        rels_blob = json.dumps(d1['referenced_offstage'].get('relationships_delta', {}), ensure_ascii=False)
        self.assertIn('徐承邺', rels_blob, 'Offstage directional address lock for 徐承邺 must be preserved')
        self.assertIn('vigilance_craft_guide', d1)
        self.assertIn('intimate_craft_guide', d1)
        self.assertIn('vigilance', s_delta_1['newly_injected_guides'])
        self.assertIn('intimate', s_delta_1['newly_injected_guides'])

        # Subsequent turn deduplicates full profile & craft guides cleanly!
        s_delta_2 = {}
        d2 = json.loads(sc.build_user_delta(
            ROOT, hot_state, {'text': '', 'omitted_count': 0}, [], [], '徐承邺什么时候回来',
            None, None, None, None, {'clock': {'day': 1, 'time': '20:05'}, 'memory_round': 1, 'phase': 'ready'},
            hot_mem, include_full_anchor=False, mode='dual_stream_v2',
            references=[{'name': '徐承邺', 'matched_aliases': [], 'basis': 'input'}],
            injected_refs=s_delta_1['newly_injected_refs'],
            zone1_flags=frozen_flags,
            injected_guides=s_delta_1['newly_injected_guides'],
            session_delta_out=s_delta_2,
            prev_state_hashes=s_delta_1['state_hashes'],
        ))
        self.assertNotIn('referenced_offstage', d2)
        self.assertIn('徐承邺', (d2.get('referenced_offstage_active') or {}).get('names', []))
        self.assertNotIn('vigilance_craft_guide', d2)
        self.assertNotIn('intimate_craft_guide', d2)
        self.assertTrue(d2.get('unchanged_from_prev_turn'), 'True diff should collapse unchanged state fields')

        # (3) anchor_history_mode balanced vs full preserves last 2 turns 100% verbatim.
        long_hist = [
            {'id': f'seg-{i}', 'input': f'输入{i}', 'messages': [{'kind': 'narration', 'speaker': '', 'text': f'第{i}轮剧情：' + ('长文测试。' * 400)}]}
            for i in range(6)
        ]
        bal = sc._apply_anchor_history_mode(long_hist, 'balanced')
        full = sc._apply_anchor_history_mode(long_hist, 'full')
        self.assertEqual(len(full), 6)
        self.assertGreaterEqual(len(bal), 2)
        self.assertEqual(bal[-2:], long_hist[-2:], 'balanced mode must keep last 2 turns 100% verbatim')

        # (4) Stage 2 sys.* formula slimming keeps ALL 12 core AI tagging trigger criteria & lossless anchors.
        long_anchor_text = '沈知韫在书房亲口承诺：无论徐承邺下周是否追查海外信托与遗嘱附件，她都会先把老宅保险柜钥匙交给徐志北并当面核对全部流水清单。'
        spec = sc.build_settlement_spec(
            ROOT, hot_state, {'text': '', 'omitted_count': 0}, '继续交谈',
            {'option_id': 'B', 'text': '继续交谈'}, None, None, {'kind': 'action', 'total': 10},
            {'clock': {'day': 1, 'time': '20:05'}, 'memory_round': 5, 'phase': 'ready'},
            mem_txt, {'category_policy': 'fixed_option', 'required_category': 'B'},
            {'operation': '', 'handoff': '', 'checks': {}, 'resolution': {'category': 'B', 'events': [], 'memory': {}}},
            {},
            memory_view={
                'active_anchors_index': [
                    {'id': 'anc-001', 'category': 'promise', 'actors': ['沈知韫', '徐志北'], 'importance': 5, 'text': long_anchor_text},
                ],
                'pending_digest_episodes': [],
            },
        )
        s2_sys = spec['system_prompt']
        required_12_triggers = (
            '羞耻>70', '主动破锁_30阶梯', '苏婉青_真相揭露', '触发高潮_绝顶清算',
            '自慰_暗中纾解', '解离保护', '外地', '内射',
            'effective_progress', '优雅掌控_魅力精进', '完成验孕', '≤15禁高负荷',
        )
        for marker in required_12_triggers:
            self.assertIn(marker, s2_sys, f'Stage 2 system_prompt lost critical AI tagging trigger: {marker}')
        self.assertLess(len(s2_sys), 12000, 'Stage 2 system_prompt (including moved static schema) must stay below 12K chars')
        u_ctx = spec['user_context']
        self.assertNotIn('output_contract', u_ctx, 'Static output_contract must live in system_prompt, not dynamic user_context')
        self.assertTrue(any(long_anchor_text in line for line in u_ctx['memory_store_context']['active_anchors']),
                        'Stage 2 active_anchors must NOT truncate anchor text!')

        # (5) Stage 2 mechanical pre-repair cleans noop 徐承邺 vigilance & disallowed task, while keeping real errors for strict rejection.
        ctx_mock = {
            'cast': ['沈知韫'], 'location': '徐家主宅',
            'turns': [{'content': json.dumps({'resolution_policy': {'category_policy': 'fixed_option', 'required_category': 'B'}}, ensure_ascii=False)}],
        }
        settle_noop = {
            'operation': '', 'handoff': '',
            'checks': {'intent': 'i', 'knowledge': 'k', 'action': 'a', 'pace': 'p'},
            'resolution': {
                'category': 'B', 'basis': 'b',
                'clock': {'day': 1, 'time': '20:10', 'basis': '5min'},
                'events': [
                    {'group': 'vigilance_events', 'target': '徐承邺', 'tags': ['无异常回合'], 'evidence': '平静'},
                    {'group': 'affection_events', 'target': '沈知韫', 'tags': ['温和对话'], 'evidence': '交谈'},
                ],
                'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
                'conditions': {'intensity': 'B', 'effective_progress': True, 'scene': '徐家主宅', 'npc': '', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []},
                'sleep': {'kind': 'none', 'start': '', 'evidence': ''},
                'task': {'title': '误发任务'},
                'items': [],
            },
        }
        import copy as _copy
        import save_store as _ss
        st_active, ly_active = _ss.default_state(), _ss.default_memory_store()
        st_active = _copy.deepcopy(st_active)
        st_active['tasks'] = {'current': {'id': 'TASK-001', 'status': '进行中'}, 'history': []}
        mock_files = {
            _ss.SAVE_STATE_PATH: json.dumps(st_active, ensure_ascii=False).encode('utf-8'),
            _ss.MEMORY_STORE_PATH: json.dumps(ly_active, ensure_ascii=False).encode('utf-8'),
        }
        cleaned_actions = ir._sanitize_settlement_mechanical_noise(
            settle_noop, ctx_mock, mock_files, ROOT,
        )
        self.assertTrue(cleaned_actions)
        self.assertIsNone(settle_noop['resolution']['task'])
        self.assertEqual(len(settle_noop['resolution']['events']), 1)
        self.assertEqual(settle_noop['resolution']['events'][0]['target'], '沈知韫')

        # Real non-noop vigilance event on 徐承邺 MUST NOT be silently dropped (must survive for strict validator rejection)!
        settle_real_err = {
            'resolution': {
                'category': 'B',
                'events': [{'group': 'vigilance_events', 'target': '徐承邺', 'tags': ['深夜留宿起疑'], 'evidence': '可疑'}],
            },
        }
        ir._sanitize_settlement_mechanical_noise(settle_real_err, ctx_mock, mock_files, ROOT)
        self.assertEqual(len(settle_real_err['resolution']['events']), 1,
                         'Non-noop monitor-target vigilance event must NOT be stripped so strict validator rejects it')

    def test_xunianwei_elder_sister_kinship_lock_and_guardrail(self):
        # 1. Offstage cast (only 沈知韫 present) still includes R10 (徐念薇是徐志北的养姐、二姐) & seniority lock
        rels = sc.compile_relationships(ROOT, cast=['沈知韫'])
        self.assertTrue(any('徐念薇是徐志北的养姐、二姐' in s for s in rels['shared']), rels['shared'])
        self.assertIn('徐念薇系徐志北二姐', rels['rule'])
        self.assertIn('禁误称妹妹', rels['rule'])

        # 2. Destination hints explicitly mark 二姐徐念薇
        dests = sc._build_available_destinations(ROOT, '徐家主宅', '周一', {'day': 1, 'time': '16:55'})
        joined_dests = ' | '.join(dests)
        self.assertIn('二姐徐念薇校外画室', joined_dests)
        self.assertIn('二姐徐念薇', joined_dests)

        # 3. Vigilance profile & Zone 0 disambiguate 承邺养妹 vs 宿主二姐
        import injection_core as ic
        self.assertIn('二姐', ic.VIGILANCE_PROFILE['徐念薇']['role_label'])
        zone0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        self.assertIn('徐念薇（23岁养姐/二姐', zone0)

        # 4. Guardrail catches real-world regression from 存档.zip (decision option calling 徐念薇 妹妹)
        bad_decision = {
            'prompt': '天色将近五点，你打算？',
            'options': [
                {'id': 'A', 'text': '留在主宅陪母亲喝茶。'},
                {'id': 'B', 'text': '谢过母亲的提点，动身去徐念薇的校外画室探望妹妹。'},
                {'id': 'C', 'text': '上楼回房整理账本。'},
            ],
        }
        res_bad = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫'],
            [{'kind': 'narration', 'speaker': '', 'text': '窗外渐暗。'}],
            decision=bad_decision,
        )
        self.assertTrue(any('辈分称谓纠偏' in w for w in res_bad['warnings']), res_bad)
        self.assertTrue(any(sig.get('character') == '徐念薇' and sig.get('code') == 'GUARD_XNW_KINSHIP' for sig in res_bad.get('review_signals') or ()), res_bad)
        rev_bad = sc.build_review_payload(res_bad.get('review_signals'), [{'kind': 'narration', 'speaker': '', 'text': '窗外渐暗。'}])
        self.assertIsNotNone(rev_bad)
        self.assertIn('妹妹', rev_bad['summary'])
        self.assertIn('二姐', rev_bad['correction_hint'])

        # 5. Legitimate elder-brother framing (徐承邺 speaking or explicit 承邺养妹) MUST NOT false-positive
        res_ok = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫', '徐承邺'],
            [
                {'kind': 'dialogue', 'speaker': '徐承邺', 'text': '念薇这妹妹整天泡在画室。'},
                {'kind': 'narration', 'speaker': '', 'text': '徐念薇虽是徐承邺的养妹，却是徐志北的二姐。'},
            ],
            decision={
                'prompt': '此刻你打算？',
                'options': [
                    {'id': 'A', 'text': '动身去二姐徐念薇的校外画室看看。'},
                    {'id': 'B', 'text': '留下来继续陪母亲。'},
                    {'id': 'C', 'text': '给大嫂发条消息。'},
                ],
            },
        )
        self.assertFalse(any('辈分称谓纠偏' in w for w in res_ok['warnings']), res_ok)

    def test_stage2_sanitizer_handles_operation_echo_dup_tags_reroute_and_empty_scene_state(self):
        import interaction_runtime as ir
        import save_store as _ss

        st_cur, ms_cur = _ss.default_state(), _ss.default_memory_store()
        mock_files = {
            _ss.SAVE_STATE_PATH: json.dumps(st_cur, ensure_ascii=False).encode('utf-8'),
            _ss.MEMORY_STORE_PATH: json.dumps(ms_cur, ensure_ascii=False).encode('utf-8'),
        }
        ctx_mock = {'action': '测试', 'operation': None}

        # Reproduces logs [33], [34], [36], [38]:
        # - operation: "C" (category echo instead of "")
        # - scene_state.body_acts: [] (empty list instead of {})
        # - shame_events duplicating C烈度_深度 across 2 entries + misplacing 刺激_物理 (ds_events) inside shame_events
        settle = {
            'operation': 'C',
            'resolution': {
                'category': 'C',
                'scene_state': {'body_acts': [], 'attire_updates': '', 'keepsake_adds': {}},
                'events': [
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_深度', '刺激_物理'], 'evidence': '片段1'},
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_深度'], 'evidence': '片段2'},
                    {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理', '消耗_剧烈抗拒'], 'evidence': '片段3'},
                ],
            },
        }
        cleaned = ir._sanitize_settlement_mechanical_noise(settle, ctx_mock, mock_files, ROOT)
        self.assertIsNone(settle['operation'])
        self.assertEqual(settle['resolution']['scene_state']['body_acts'], {})
        self.assertEqual(settle['resolution']['scene_state']['attire_updates'], {})
        self.assertEqual(settle['resolution']['scene_state']['keepsake_adds'], [])

        evs = settle['resolution']['events']
        shame_tags = [t for e in evs if e['group'] == 'shame_events' and e['target'] == '沈知韫' for t in e['tags']]
        ds_tags = [t for e in evs if e['group'] == 'ds_events' and e['target'] == '沈知韫' for t in e['tags']]
        self.assertEqual(shame_tags, ['C烈度_深度'])
        self.assertEqual(ds_tags, ['刺激_物理', '消耗_剧烈抗拒'])
        self.assertTrue(any('reroute(刺激_物理' in c for c in cleaned), cleaned)
        self.assertTrue(any('dedup(' in c for c in cleaned), cleaned)

        # Non-category bogus string in operation (e.g. "move_player") MUST NOT be silently cleared
        bad_op = {'operation': 'move_player', 'resolution': {'category': 'C', 'events': []}}
        ir._sanitize_settlement_mechanical_noise(bad_op, ctx_mock, mock_files, ROOT)
        self.assertEqual(bad_op['operation'], 'move_player')

    def test_intimate_vocal_anchor_injected_only_when_intimate_active(self):
        # 1. Knowledge base narrative.intimate carries anti-split moan-while-speaking choreography & 4-tier ladder
        kb = json.loads((ROOT / 'txt文件/知识库/叙事判断.json').read_text(encoding='utf-8'))
        entries = {e['name'].split('（')[0]: e['content'] for e in kb['data']['entries']}
        self.assertIn('边喘边说', entries['narrative.intimate'])
        self.assertIn('L1 压抑漏气', entries['narrative.intimate'])
        self.assertIn('L2 边喘边说', entries['narrative.intimate'])
        self.assertIn('L3 娇喘破碎', entries['narrative.intimate'])
        self.assertNotIn('撞碎用破折号或句号硬断', entries['narrative.intimate'])
        self.assertIn('[moaning]', entries['narrative.dialogue_tts'])

        # 2. build_user_delta injects intimate vocal anchor ONLY when intimate.scene_active is True
        mem_txt = (ROOT / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        base_state = {
            'location': '徐家主宅', 'cast': ['沈知韫'],
            'panels': [
                '[宿主] 体力 90 | 精力 100 | 魅力 60',
                '[沈知韫] 位置 徐家主宅 | 体力 80 | 好感 40 | 羞耻 60 | 欲望 55 | 堕落 15 | 警惕 10',
            ],
            'presence': {'沈知韫': {'location': '徐家主宅'}},
            'intimate': {'scene_active': True, 'session_beats': 2, 'privacy': 'locked_private', 'present_actors': ['沈知韫']},
            'tasks': [], 'items': [], 'deployed_items': [],
        }
        proj = {'text': mem_txt, 'meta': {}}
        delta_intl = sc.build_user_delta(
            ROOT, base_state, proj, [], [], '继续动作', None,
            None, None, None, {}, mem_txt,
            include_full_anchor=True, mode='dual_stream_v2', protagonist_style='faithful',
        )
        self.assertIn('亲密[D:]须边喘边说', delta_intl)
        delta_intl_t2 = sc.build_user_delta(
            ROOT, base_state, proj, [], [], '继续动作', None,
            None, None, None, {}, mem_txt,
            include_full_anchor=False, mode='dual_stream_v2', protagonist_style='faithful',
        )
        self.assertIn('亲密[D:]须边喘边说', delta_intl_t2)

        daily_state = {
            **base_state,
            'intimate': {**base_state['intimate'], 'scene_active': False, 'session_beats': 0},
        }
        delta_daily = sc.build_user_delta(
            ROOT, daily_state, proj, [], [], '聊聊近况', None,
            None, None, None, {}, mem_txt,
            include_full_anchor=True, mode='dual_stream_v2', protagonist_style='faithful',
        )
        self.assertNotIn('亲密[D:]须边喘边说', delta_daily)

    def test_prose_rhythm_radar_detects_real_save_slop_patterns(self):
        # 1. Forensic replay of real SEQ 2-5 slop patterns: prop echoes (披肩/袖口), verbatim clause echo,
        #    89% [pause] broadcaster habit, 0 back-to-back dialogues (1动1说), repeated openings & question endings.
        slop_history = [
            {'id': 's2', 'messages': [
                {'kind': 'action', 'speaker': '徐志北', 'text': '他没急着答，湿袖口搭在栏杆上。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '就是问问。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她把披肩往颈后拉高了些，脚踝在拖鞋里换了个姿势。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[measured] 棘手谈不上。[pause] [dry] 先看下去再说。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她手指在披肩边缘捻了两下。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[cool] 你今天问这些，倒不像随口。[pause] [quiet] 那你说说，这笔字该不该签？'},
            ]},
            {'id': 's3', 'messages': [
                {'kind': 'action', 'speaker': '徐志北', 'text': '他没立刻开口，把湿袖口从栏杆上拿下来。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '大哥想让您放心。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '披肩滑到手肘，脚踝在拖鞋里换了个姿势，手指在披肩边上捻了捻。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[quiet] 这两样不是一回事。[pause] [dry] 人还在外地，话先到了。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她抬手把披肩拉回肩上，袖口扫过桌角。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[cool] 就这么一句让他放心，够不够替他签？[pause] [light] 你觉得呢？'},
            ]},
        ]
        hint = sc.analyze_recent_prose_rhythm(slop_history, current_cast=['沈知韫'], intimate_active=False)
        self.assertIn('披肩', hint)
        self.assertIn('没急着/没立刻开口', hint)
        self.assertIn('[pause]', hint)
        self.assertIn('1动1说', hint)

        # 2. Chinese "鱼八股" density (不是…是… & ultra-short staccato triplets) + question ending streak
        fish_history = [
            {'id': 'f1', 'messages': [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[dry] 这不是体面，这是算计。嗯。行。走吧。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '我只是提醒一句。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[cool] 那你打算怎么办？'},
            ]},
            {'id': 'f2', 'messages': [
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '先看明天消息。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[dry] 不是我多心，是账对不上。你觉得够了吗？'},
            ]},
        ]
        fish_hint = sc.analyze_recent_prose_rhythm(fish_history, current_cast=['沈知韫'], intimate_active=False)
        self.assertIn('追问句收尾', fish_hint)
        self.assertIn('不是…是…', fish_hint)

        # 3. Clean natural prose with varied openings, consecutive [D], no prop echoes -> zero noise!
        clean_history = [
            {'id': 'c1', 'messages': [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[matter-of-fact] 物业说车库明天洗地，车挪到东门去。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '行，晚上我顺路挪过去。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她把钥匙挂回玄关第二个钩，转身进了书房。'},
            ]},
            {'id': 'c2', 'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '客厅电视低低放着晚间财经新闻，阿姨端了切好的橙子放上餐桌。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[warm] 刚切好的，顺手拿两瓣。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '妈你忙完了？'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[dry] 差不多了，剩下的明天进公司再看。'},
            ]},
        ]
        self.assertEqual(sc.analyze_recent_prose_rhythm(clean_history, current_cast=['沈知韫'], intimate_active=False), '')

        # 4. Daily broadcaster-pause cue fires normally but is suppressed in intimate scenes, while clean prose stays silent
        pause_slop = [
            {'id': 'g1', 'messages': [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[pause] 先这样。[pause] 明天再说。[pause] 别催。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[pause] 账我看过了。[pause] 回头谈。[pause] 先回吧。'},
            ]},
            {'id': 'g2', 'messages': [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[pause] 不是这句。[pause] 你记错了。[pause] 再说。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[pause] 先放着。[pause] 明天核。[pause] 出去。'},
            ]},
        ]
        daily_cue = sc.analyze_recent_prose_rhythm(pause_slop, current_cast=['沈知韫'], intimate_active=False)
        self.assertIn('[pause]', daily_cue)
        intimate_cue = sc.analyze_recent_prose_rhythm(pause_slop, current_cast=['沈知韫'], intimate_active=True)
        self.assertNotIn('[pause]', intimate_cue)
        self.assertEqual(sc.analyze_recent_prose_rhythm(clean_history, current_cast=['沈知韫'], intimate_active=True), '')

        # 5. Markdown **bold** sanitizer: heroine short bold -> <emphasis>, narration/action/protagonist -> stripped plain
        raw_md = (
            '[N] 灯光下**气氛**微凉。\n'
            '[A:沈知韫] 她把**快递单**压在桌角。\n'
            '[D:沈知韫] [quiet] 让**我**放心，还是让他自己放心。\n'
            '[D:徐志北] 我只是**顺口**问问。\n'
            '---DECISION---\n'
            'PROMPT: 接下来怎么接？\n'
            'A: 转移话题\n'
            'B: 替她倒杯水\n'
            'C: 直接追问底细\n'
        )
        parsed_md = sc.parse_stream_story(raw_md, allowed_speakers=['沈知韫'], partial=False, allow_player_dialogue=True)
        msgs_md = parsed_md['messages']
        self.assertEqual(msgs_md[0]['text'], '灯光下气氛微凉。')
        self.assertEqual(msgs_md[1]['text'], '她把快递单压在桌角。')
        self.assertIn('让<emphasis>我</emphasis>放心', msgs_md[2]['text'])
        self.assertNotIn('**', msgs_md[2]['text'])
        self.assertEqual(msgs_md[3]['text'], '我只是顺口问问。')

        # 6. Zone 0 base removes plot-bleed exemplar strings ("南城那块地"/"账得算清") & adapts to silent mode cleanly
        z0_faithful = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='faithful')
        z0_silent = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='silent')
        self.assertNotIn('南城那块地', z0_faithful)
        self.assertNotIn('账得算清', z0_faithful)
        self.assertIn('拒绝电报式碎短句', z0_faithful)
        self.assertNotIn('[D:徐志北] 我顺路过来看看你忙完没有', z0_silent)

    def test_phase3_radars_and_intimate_threshold(self):
        # 1. Replay 最新存档.zip Seg 2-4 failure pattern: telegraphic <=8 char dialogue,
        #    0 [A:徐志北] & low protagonist explicit share (<11% across >=600 chars), and omniscient [T:] thought.
        save_like_hist = [
            {'id': 'seg2', 'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '落地窗外的城市灯火映在办公室深色桌面，整间屋子只剩空调出风口极轻的气流声与文件翻页时纸张摩擦的微响。你站在办公桌斜前方，视线落在她收腰白衬衫绷出的饱满弧度与桌上摊开的几份报批文件之间，暖黄台灯光顺着她雪白颈线滑进领口，屋里安静得只剩腕表秒针轻轻走动。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她没抬头，指尖沿着合同一侧的压痕慢慢滑过，把最后一页往桌边推了半寸，真丝衬衫的袖口顺着细白腕骨滑落一点，露出一截纤细白皙的手腕，连同包臀裙下若隐若现的曲线也跟着挪动了半分。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[cool] 东西放着。十一点半。十二点。看情况。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '嗯，好。车呢？谁开？'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[dry] 怎么？查岗？'},
                {'kind': 'thought', 'speaker': '徐志北', 'text': '她这样反问，往往其实是递了个台阶，也开了一条缝，就看我是顺着往下问还是就此收手。'},
            ]},
            {'id': 'seg3', 'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '台灯暖黄的光线压在她眼睫下，映得侧脸轮廓精致得近乎冷艳。屋里静了几秒，桌角那只玻璃杯里的温水早凉透了，杯壁凝着几颗细小水珠。你站在原处没挪步，能闻到她身上若有若无的冷香随着空调微风一点点飘过来，勾得人心头莫名发紧，连带着呼吸都跟着慢了半拍。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她往靠背里微微一仰，双腿在桌下自然交叠，超薄黑丝包裹着修长匀称的小腿线，高跟鞋尖轻轻点了一下地毯，目光重新落回你脸上，神色依旧看不出半点松动。'},
                {'kind': 'narration', 'speaker': '', 'text': '窗外远处写字楼的霓虹灯牌明暗交替，把办公桌边缘拉出一道细长的影子。她垂在椅背边的手轻轻敲了两下真皮扶手，既没有起身送客，也没有再把桌上那份合同往你这边挪一寸，整间办公室像被按下了静音键。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[measured] 先回去吧。'},
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '那我先走了。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[quiet] 门带上。'},
                {'kind': 'thought', 'speaker': '沈知韫', 'text': '他今天来得突兀，说明真有事，多半是在掂量这笔账该怎么开口。'},
            ]},
        ]
        hint_daily = sc.analyze_recent_prose_rhythm(save_like_hist, current_cast=['沈知韫'], intimate_active=False)
        self.assertIn('近两幕短句较多', hint_daily)
        self.assertIn('近两幕主角参与较少', hint_daily)
        self.assertIn('旁观者点评局势', hint_daily)

        # Intimate active suppresses telegraphic dialogue cue (breathy short gasps are intentional)
        hint_intl = sc.analyze_recent_prose_rhythm(save_like_hist, current_cast=['沈知韫'], intimate_active=True)
        self.assertNotIn('近两幕短句较多', hint_intl)
        self.assertIn('近两幕主角参与较少', hint_intl)
        self.assertIn('旁观者点评局势', hint_intl)

        # 2. Dynamic prop echo threshold raised to >= 4: 3 mentions across 2 turns should NOT be flagged
        mild_prop_hist = [
            {'id': 'p1', 'messages': [{'kind': 'action', 'speaker': '沈知韫', 'text': '她翻开桌上的文件看了一行。'}]},
            {'id': 'p2', 'messages': [{'kind': 'action', 'speaker': '沈知韫', 'text': '她把两份文件合拢放到文件架旁。'}]},
        ]
        hot_props, _ = sc._extract_dynamic_prop_echoes(mild_prop_hist)
        self.assertNotIn('文件', hot_props)

        # 3. _needs_intimate_zone1 strictly gates on active intimate scene (and not contact_stopped)
        active_state = {
            'cast': ['沈知韫'],
            'panels': ['[沈知韫] 好感 86 | 羞耻 96 | 欲望 36 | 堕落 0 | 高潮 0 | 体力 95 | 被动 Lv.1'],
            'intimate': {'scene_active': True},
        }
        stopped_state = {
            'cast': ['沈知韫'],
            'panels': ['[沈知韫] 好感 86 | 羞耻 96 | 欲望 36 | 堕落 0 | 高潮 0 | 体力 95 | 被动 Lv.1'],
            'intimate': {'scene_active': True},
            'contact_stopped': True,
        }
        calm_state = {
            'cast': ['沈知韫'],
            'panels': ['[沈知韫] 好感 86 | 羞耻 96 | 欲望 36 | 堕落 0 | 高潮 0 | 体力 95 | 被动 Lv.1'],
            'intimate': {'scene_active': False},
        }
        self.assertTrue(sc._needs_intimate_zone1(active_state, ''))
        self.assertFalse(sc._needs_intimate_zone1(stopped_state, ''))
        self.assertFalse(sc._needs_intimate_zone1(calm_state, ''))

    def test_kinship_drought_sensual_rotation_mixed_action_split_and_mid_move(self):
        # 1. Kinship seniority guard catches mislabeling 二姐徐念薇 as 妹妹, while accepting 二姐 and ignoring out-of-cast/徐承邺
        kin_bad_narr = sc._detect_xnw_kinship_inversion(
            {'徐念薇'}, [{'kind': 'narration', 'speaker': '', 'text': '他伸手摸了摸妹妹的头发。'}]
        )
        self.assertEqual(kin_bad_narr['term'], '妹妹')
        self.assertEqual(kin_bad_narr['source'], 'narration')

        kin_bad_dialog = sc._detect_xnw_kinship_inversion(
            {'徐念薇'}, [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '妹妹，画展准备得怎么样了？'}]
        )
        self.assertEqual(kin_bad_dialog['term'], '妹妹')

        self.assertIsNone(sc._detect_xnw_kinship_inversion(
            {'徐念薇'}, [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '二姐，画展准备得怎么样了？'}]
        ))
        self.assertIsNone(sc._detect_xnw_kinship_inversion(
            {'沈知韫'}, [{'kind': 'narration', 'speaker': '', 'text': '他伸手摸了摸妹妹的头发。'}]
        ))
        self.assertIsNone(sc._detect_xnw_kinship_inversion(
            {'徐念薇'}, [{'kind': 'dialogue', 'speaker': '徐承邺', 'text': '妹妹，外面风大。'}]
        ))
        guard_res = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫', '徐念薇'],
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '妹妹，画展准备得怎么样了？'}],
        )
        self.assertTrue(any(sig.get('code') == 'GUARD_XNW_KINSHIP' for sig in (guard_res.get('review_signals') or ())), guard_res)

        # 2. Sensual motif near-duplicate repetition radar catches real save Seg 1/2/4 black-silk/heel repeats
        repeat_sensual_hist = [
            {'id': 'r1', 'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '超薄的黑丝绷在足背上，把底下雪白皮肉全透出来，泛着温润的粉白光，细跟鞋虚虚挂在足尖上一晃。'},
            ]},
            {'id': 'r2', 'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '超薄黑丝从脚背绷上去，底下雪白的皮肉透成温润粉白光，尖头细跟鞋半褪着悬空轻晃。'},
            ]},
        ]
        rep_hint = sc.analyze_recent_prose_rhythm(repeat_sensual_hist, current_cast=['沈知韫'], intimate_active=False)
        self.assertIn('黑丝透肤/粉白光', rep_hint)
        self.assertIn('高跟鞋半脱/悬晃', rep_hint)

        # 3. Deterministic taboo-friction anchor prioritizes the mentioned present heroine and its ordering is stable
        proj = {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {}}
        st_three = {
            **self.state,
            'location': '徐家主宅',
            'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 50 | 羞耻 80 | 体力 100 | 欲望 60 | 堕落 10 | 怀孕 False',
                '[苏婉青] 好感 50 | 羞耻 80 | 体力 100 | 欲望 60 | 堕落 10 | 怀孕 False',
                '[徐念薇] 好感 50 | 羞耻 80 | 体力 100 | 欲望 60 | 堕落 10 | 怀孕 False',
            ],
            'intimate': {'scene_active': False, 'privacy': 'locked_private', 'present_actors': ['沈知韫', '苏婉青', '徐念薇']},
        }
        anchors = []
        for probe in ('妈，先冷静。', '嫂子，别怕。', '二姐，慢一点。'):
            d_obj = json.loads(sc.build_user_delta(
                ROOT, st_three, proj, [], [], probe, None,
                None, None, None, {'clock': {'day': 1, 'time': '20:00'}, 'memory_round': 1, 'phase': 'ready'},
                self.memory_text, include_full_anchor=False, mode='dual_stream_v2', protagonist_style='natural',
            ))
            anchors.append(str(d_obj.get('taboo_friction_anchor') or ''))
        self.assertEqual(len(set(anchors)), 3)
        self.assertIn('母子血缘与守寡体面', anchors[0])
        self.assertIn('大嫂名分', anchors[1])
        self.assertIn('姐弟名分', anchors[2])

        # 4. Deterministic [A:non-protagonist] mixed protagonist action auto-split (Python + JS parity)
        raw_mixed = (
            '[A:沈知韫] 她把碗放下，那只脚却还悬着。你没起身，手掌就势从鞋后跟挪上去，覆在她绷起的足背上。\n'
            '[A:沈知韫] 她抬眼看着你，把碗往你手边推了半寸。\n'
            '[D:沈知韫] [soft] 别总站着，过来坐。\n'
            '---DECISION---\n'
            'PROMPT: 她看着你。\n'
            'A: 不追问，顺势告退[MOVE:徐家主宅]，临走只留一句“汤记得喝完”。\n'
            'B: 替她把凉咖啡端开\n'
            'C: 顺势坐到她手边\n'
        )
        parsed = sc.parse_stream_story(
            raw_mixed, allowed_speakers=['沈知韫'], partial=False,
            valid_destinations=['徐家主宅', '公司', '市中心顶层公寓', '工作室', '大学'],
            current_location='公司', allow_player_dialogue=True,
        )
        msgs = parsed['messages']
        self.assertEqual(msgs[0], {'kind': 'action', 'speaker': '沈知韫', 'text': '她把碗放下，那只脚却还悬着。'})
        self.assertEqual(msgs[1], {'kind': 'action', 'speaker': '徐志北', 'text': '你没起身，手掌就势从鞋后跟挪上去，覆在她绷起的足背上。'})
        # Non-protagonist action merely mentioning "你" as object MUST NOT be split
        self.assertEqual(msgs[2], {'kind': 'action', 'speaker': '沈知韫', 'text': '她抬眼看着你，把碗往你手边推了半寸。'})

        # 5. Mid-sentence [MOVE:徐家主宅] extracts move_player operation AND strips raw tag from button text
        opt_a = parsed['decision']['options'][0]
        self.assertEqual(opt_a.get('operation'), {'code': 'move_player', 'destination': '徐家主宅'})
        self.assertNotIn('[MOVE:', opt_a['text'])
        self.assertIn('顺势告退，临走只留一句', opt_a['text'])

        # 6. JS bridge normalizeStreamNodeJs parity check
        import subprocess
        js_code = (
            "const fs = require('fs');"
            "const src = fs.readFileSync('scene_chat_dev/local.story.operit_bridge/main.js', 'utf8');"
            "const start = src.indexOf('const STREAM_TAG_RE');"
            "const end = src.indexOf('function normalizeSettlementJson');"
            "const fn = new Function('const MAX_PLAYER_DIALOGUE_PER_TURN = 10;\\n' + src.slice(start, end) + '; return parseStreamMessages;')();"
            "const out = fn('[A:沈知韫] 她把碗放下，那只脚却还悬着。你没起身，手掌就势从鞋后跟挪上去。\\n[A:沈知韫] 她抬眼看着你，把碗推了半寸。\\n', ['沈知韫'], true, true);"
            "console.log(JSON.stringify(out));"
        )
        proc = subprocess.run(['node', '-e', js_code], cwd=str(ROOT), capture_output=True, text=True, check=True)
        js_msgs = json.loads(proc.stdout.strip())
        self.assertEqual(len(js_msgs), 3)
        self.assertEqual(js_msgs[0]['speaker'], '沈知韫')
        self.assertEqual(js_msgs[1]['speaker'], '徐志北')
        self.assertEqual(js_msgs[2]['speaker'], '沈知韫')

    def test_mother_obsession_optional_cue_and_anti_checklist_cooldown(self):
        # 1. Silent when no heroine is present
        self.assertEqual(
            sc._build_protagonist_wound_trigger([], '问起大哥和公司近况', []),
            '',
        )
        # 2. Silent on plain neutral chat with no contextual trigger
        self.assertEqual(
            sc._build_protagonist_wound_trigger(['沈知韫'], '拉开窗帘看外头雨势', []),
            '',
        )
        # 3. Fires optional non-mandatory wound cue when contextual trigger hits & not on cooldown
        cue_div = sc._build_protagonist_wound_trigger(
            ['沈知韫'], '顺口问起大哥在外的并购动向', [],
        )
        self.assertIn('【主角心底暗涌刺点】', cue_div)
        self.assertIn('十二年', cue_div)
        self.assertIn('行动立场全归玩家', cue_div)
        cue_crack = sc._build_protagonist_wound_trigger(
            ['沈知韫'],
            '走近半步看着她',
            [{'messages': [{'kind': 'narration', 'speaker': '', 'text': '她把董事会文件推到一边，语气淡得像在划清界限。'}]}],
        )
        self.assertIn('【主角心底暗涌刺点】', cue_crack)
        self.assertIn('隐秘执念', cue_crack)

        # 4. 2-turn cooldown suppresses cue if either of the last 2 turns already surfaced obsession
        hist_one_hit = [
            {'messages': [{'kind': 'thought', 'speaker': '徐志北', 'text': '凭什么外人能分走她的目光，真想撕碎她那层冷漠面具。'}]},
            {'messages': [{'kind': 'narration', 'speaker': '', 'text': '书房灯光安静地洒在桌面。'}]},
        ]
        self.assertEqual(
            sc._build_protagonist_wound_trigger(
                ['沈知韫'], '问起大哥与公司账目', hist_one_hit,
            ),
            '',
        )
        # Radar #13 stays silent on single hit (only triggers anti-checklist dampening on 2 consecutive hits)
        hint_one = sc.analyze_recent_prose_rhythm(hist_one_hit, current_cast=['沈知韫'])
        self.assertNotIn('打卡式复读', hint_one)

        # 5. Radar #13 activates when 2 consecutive turns both contain maternal-obsession motifs
        hist_two_hits = [
            {'messages': [{'kind': 'thought', 'speaker': '徐志北', 'text': '十二年的冷落又涌上心头，真想扯下她这副冷漠面具。'}]},
            {'messages': [{'kind': 'narration', 'speaker': '', 'text': '你压下心底那股偏执的独占欲，只想让她眼里只有我。'}]},
        ]
        hint_two = sc.analyze_recent_prose_rhythm(hist_two_hits, current_cast=['沈知韫'])
        self.assertIn('打卡式复读', hint_two)

    def test_phase1_phase2_persona_and_guardrail_regressions(self):
        import round_runtime as rr

        # 1. Stage 2 static system_prompt carries full-cast kinship/residence/K01 baseline within 12K budget
        proj = {
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '书房灯光安静落下。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '坐吧。'},
            ],
            'decision': {
                'prompt': '此刻你打算？',
                'options': [
                    {'id': 'A', 'text': '日常闲聊'},
                    {'id': 'B', 'text': '替她斟茶'},
                    {'id': 'C', 'text': '起身靠近'},
                ],
            },
        }
        spec = sc.build_settlement_spec(
            ROOT, self.state, proj, text='坐下', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        s2_sys = spec['system_prompt']
        self.assertLess(len(s2_sys), 12000)
        for token in ('念薇23二姐', '长3岁禁称妹妹', '亡夫遗嘱唯一合法继承人'):
            self.assertIn(token, s2_sys)
        anchors = (spec.get('user_context') or {}).get('persona_anchors') or {}
        self.assertIn('40岁生母/代掌董事长·常住主宅', anchors.get('沈知韫', ''))

        # 2. Tier-2 secret regex catches action & narration leaks while exempting thought & host-inner narration
        res_act = sc.guardrail_check(
            ROOT, '徐家主宅', ['苏婉青'],
            [{'kind': 'action', 'speaker': '苏婉青', 'text': '她把手机屏幕往桌边一推，上面正是替承邺打听主宅动向的聊天记录。'}],
            secrets_unlocked=(),
        )
        self.assertTrue(any(sig.get('code') == 'S01_SU_SPY' for sig in (res_act.get('review_signals') or ())), res_act)

        res_nar = sc.guardrail_check(
            ROOT, '徐家主宅', ['苏婉青'],
            [{'kind': 'narration', 'speaker': '', 'text': '苏婉青刚刚发完那条向承邺汇报主宅动向的短信，屏幕还亮着。'}],
            secrets_unlocked=(),
        )
        self.assertTrue(any(sig.get('code') == 'S01_SU_SPY' for sig in (res_nar.get('review_signals') or ())), res_nar)

        res_exempt = sc.guardrail_check(
            ROOT, '徐家主宅', ['苏婉青'],
            [
                {'kind': 'thought', 'speaker': '苏婉青', 'text': '要是被发现替承邺打听主宅动向就完了。'},
                {'kind': 'narration', 'speaker': '', 'text': '你心里清楚苏婉青平时可能替承邺打听，却不动声色地把茶推了过去。'},
            ],
            secrets_unlocked=(),
        )
        self.assertFalse(any(sig.get('code') == 'S01_SU_SPY' for sig in (res_exempt.get('review_signals') or ())), res_exempt)

        # 3. S02_SHEN_LEDGER solo scene replaces locked branch with surface_cover without raw taboo keyword 眼线
        z1_shen = sc.build_zone1_scene(ROOT, self.state, ['沈知韫'], memory_text=self.memory_text)
        self.assertIn('具体分部走账疑点暂不公开', z1_shen)
        self.assertNotIn('心知肚明苏婉青是眼线', z1_shen)
        self.assertNotIn('眼线', z1_shen)

        # 4. Offstage [T:场外角色] is rejected directly by guardrail_check
        with self.assertRaises(rr.RoundError):
            sc.guardrail_check(
                ROOT, '徐家主宅', ['沈知韫'],
                [{'kind': 'thought', 'speaker': '徐念薇', 'text': '我在画室里突然想到家里。'}],
            )

    def test_ooc_anti_homogenization_guardrails(self):
        # 1. Zone 0 contains silent thinking anti-OOC verification gate
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        self.assertIn('【输出前自检】', z0)
        self.assertIn('未代做重大决定', z0)

        # 2. Biz 80/100 privileges fix 养子 typo and avoid submissive collapse while preserving compatibility prefixes
        st_high = {
            **self.state,
            'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'location': '公司',
            'panels': [
                '[系统宿主] 积分 500 | 经验值 500 | 体力 90 | 魅力 95 | 商业嗅觉 100',
                '[沈知韫] 好感 100 | 堕落 85 | 欲望 80 | 羞耻 0 | 体力 80 | 高潮 10% | 内射 2次 | 怀孕 False | 被动 Lv.4',
                '[苏婉青] 好感 86 | 堕落 65 | 欲望 70 | 羞耻 20 | 体力 80 | 高潮 10% | 内射 0次 | 怀孕 False | 被动 Lv.4',
                '[徐念薇] 好感 90 | 堕落 65 | 欲望 70 | 羞耻 20 | 体力 80 | 高潮 10% | 内射 0次 | 怀孕 False | 被动 Lv.4',
            ],
            'intimate': {'privacy': 'locked_private', 'scene_active': False},
        }
        brief = sc.compile_state_qualitative_brief(st_high, self.memory_text)
        self.assertIn('【深局谈判筹码】', brief)
        self.assertIn('【继承者令箭】', brief)
        self.assertNotIn('【80阶商业谈判】', brief)
        self.assertNotIn('【100阶继承者令箭】', brief)
        self.assertIn('继承者视野', brief)
        self.assertIn('深局棋手', brief)
        self.assertNotIn('被养子拿捏', brief)
        self.assertNotIn('全心托底愿顺从掌局', brief)
        self.assertNotIn('彻底倒戈依附', brief)
        # Differentiated yielding directives for all three heroines
        self.assertIn('病态母性独占', brief)
        self.assertIn('偷情共犯', brief)
        self.assertIn('清醒共毁的偏执共犯', brief)

        # 3. Stage3 spine slicing preserves all three tiers and masks the locked secret branch
        z1_s3 = sc.build_zone1_scene(ROOT, st_high, ['沈知韫'], [], self.memory_text, mode='dual_stream_v2')
        for trait in ('[高墙]', '[撕扯]', '[深渊共犯]'):
            self.assertIn(trait, z1_s3)
        self.assertIn('具体分部走账疑点暂不公开', z1_s3)
        self.assertNotIn('心知肚明苏婉青是眼线', z1_s3)

        # 4. World beats catalog contains agency beats and 3 phases for CLK_SZY
        import story_progression as sp
        cat = sp.load_world_beats(ROOT, optional=False)
        self.assertGreaterEqual(len(cat['offstage_clocks']['CLK_SZY']['phases']), 3)
        beat_ids = {b['id'] for b in cat['beats']}
        for req_id in (
            'BEAT-T2-SHEN-COUNTER-STRIKE',
            'BEAT-T2-SHEN-READ-HOST',
            'BEAT-T2-SHEN-PRESS-BACK',
            'BEAT-T2-SU-CALCULATED-CARD',
            'BEAT-T2-XNW-REJECT-FAVOR',
        ):
            self.assertIn(req_id, beat_ids)

    def test_prompt_slimming_headroom_and_dynamic_shop_schema(self):
        # 1. Stage 1 Zone 0 stays well below 8,500 chars across all 3 protagonist styles and stays deterministic
        for style in ('natural', 'faithful', 'silent'):
            z0_a = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style=style)
            z0_b = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style=style)
            self.assertEqual(z0_a, z0_b, f'Zone 0 ({style}) must stay byte-deterministic')
            self.assertLess(len(z0_a), 8500, f'Zone 0 ({style}) slimming headroom regressed: {len(z0_a)}')
            self.assertNotIn('关系与知情唯一源为 txt文件/关系称谓库.json', z0_a)
            self.assertNotIn('【第一视角鲜活互动】', z0_a)

        # 2. Stage 1 Zone 1 (3 heroines) stays lean with compact lossless relationship rendering
        # (徐家主宅 + 苏婉青 activates narrative.vigilance ~690 chars: down from ~7,815 to ~6,779; without vigilance ~6,087)
        state3 = {**self.state, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '徐家主宅'}
        z1_a = sc.build_zone1_scene(ROOT, state3, state3['cast'], (), self.memory_text, mode='dual_stream_v2')
        z1_b = sc.build_zone1_scene(ROOT, state3, state3['cast'], (), self.memory_text, mode='dual_stream_v2')
        self.assertEqual(z1_a, z1_b, 'Zone 1 must stay byte-deterministic')
        self.assertLess(len(z1_a), 7100, f'Zone 1 (3 heroines + vigilance) slimming headroom regressed: {len(z1_a)}')
        state3_calm = {**state3, 'location': '公司'}
        z1_calm = sc.build_zone1_scene(ROOT, state3_calm, state3_calm['cast'], (), self.memory_text, mode='dual_stream_v2')
        self.assertLess(len(z1_calm), 6400, f'Zone 1 (3 heroines calm) slimming headroom regressed: {len(z1_calm)}')
        self.assertIn('绝密隔离：仅[徐志北/沈知韫]知晓', z1_a)
        self.assertIn('严禁向[徐念薇/苏婉青]泄露', z1_a)
        self.assertIn('外人敬称：', z1_a)
        self.assertIn('沈知韫->徐志北：', z1_a)
        # compile_relationships() dict contract remains 100% backwards-compatible
        rels_dict = sc.compile_relationships(ROOT, state3['cast'], ())
        self.assertIn('known_only_by', rels_dict['secret_boundaries'])
        self.assertIn('forms', rels_dict)

        # 3. Stage 2 static system_prompt stays well below 10,600 chars and injects shop_adds Schema dynamically
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        spec_plain = sc.build_settlement_spec(
            ROOT, self.state, projection, text='递一杯温水', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        s2_sys = spec_plain['system_prompt']
        self.assertLess(len(s2_sys), 10600, f'Stage 2 slimming headroom regressed: {len(s2_sys)}')
        self.assertIn('女主盘问/起疑禁打走mind_updates', s2_sys)
        self.assertIn('严禁把女主本人对徐志北的怀疑', s2_sys)
        self.assertNotIn('"pack_qty":1-3', s2_sys, 'Low-frequency shop_adds schema should not bloat static Stage 2 prompt')
        self.assertNotIn('肾上腺素奖励', s2_sys)

        spec_shop = sc.build_settlement_spec(
            ROOT, self.state, projection, text='【商城定制】想要一款隔音香薰', selected=None,
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:15'}, 'memory_round': 2, 'phase': 'ready'},
            memory_text=self.memory_text, resolution_policy={'category_policy': 'custom'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        self.assertEqual(spec_plain['system_prompt'], spec_shop['system_prompt'], 'Stage 2 static prompt must stay byte-invariant')
        self.assertTrue(spec_shop['user_context'].get('shop_custom_requested'))
        shop_rule = str(spec_shop['user_context'].get('shop_custom_rule') or '')
        self.assertIn('"pack_qty":1-3', shop_rule)
        self.assertIn('"system_effect"', shop_rule)
        self.assertIn('items严禁重复consume/archive', s2_sys)

    def test_batch_item_actions_injects_transfer_gift_rule(self):
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        batch_op = {
            'code': 'batch_item_actions',
            'actions': [
                {'code': 'transfer_item', 'item_id': 'ITEM-007', 'quantity': 1, 'recipient': '沈知韫'},
                {'code': 'use_item', 'item_id': 'ITEM-004', 'target': '室内氛围'},
            ],
        }
        spec_batch = sc.build_settlement_spec(
            ROOT, self.state, projection, text='递出药膏并暗中捏碎晶囊', selected=None,
            resolved_op=batch_op, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '23:40'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=self.memory_text, resolution_policy={'category_policy': 'custom'},
            output_contract={'operation': batch_op, 'handoff': '', 'checks': {}, 'resolution': {}},
            operation_context={'requested': batch_op},
        )
        self.assertIn('transfer_gift_rule', spec_batch['user_context'])
        self.assertIn('gift_rejected', spec_batch['user_context']['transfer_gift_rule'])

    def test_intimate_heroine_differentiation_cards_and_calm_isolation(self):
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        # 1. Calm daily turn must NOT inject intimate transient fields
        calm_st = {
            **self.state,
            'cast': ['沈知韫'],
            'intimate': {'scene_active': False, 'privacy': 'open_public', 'present_actors': ['沈知韫']},
        }
        calm_delta = json.loads(sc.build_user_delta(
            ROOT, calm_st, projection, [], [], '坐下来聊聊今天安排', None,
            None, None, None, {'clock': {'day': 1, 'time': '09:30'}, 'memory_round': 1, 'phase': 'ready'},
            self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
        ))
        self.assertNotIn('intimate_mode', calm_delta)
        self.assertNotIn('taboo_friction_anchor', calm_delta)
        self.assertNotIn('intimate_heroine_acting_card', calm_delta)

        # 2. Each heroine gets a distinct taboo-friction anchor without bleeding other heroines' framing
        expected_markers = {
            '沈知韫': '母子血缘与守寡体面',
            '苏婉青': '大嫂名分',
            '徐念薇': '姐弟名分',
        }
        cards_by_h = {}
        for h, marker in expected_markers.items():
            st_h = {
                **self.state,
                'cast': [h],
                'panels': [
                    '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                    f'[{h}] 好感 80 | 羞耻 55 | 体力 90 | 欲望 65 | 堕落 20 | 怀孕 False',
                ],
                'intimate': {'scene_active': True, 'privacy': 'locked_private', 'present_actors': [h]},
            }
            d_h = json.loads(sc.build_user_delta(
                ROOT, st_h, projection, [], [], '把她按在桌沿贴近深吻', None,
                None, None, None, {'clock': {'day': 1, 'time': '22:10'}, 'memory_round': 2, 'phase': 'ready'},
                self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
            ))
            self.assertTrue(d_h.get('intimate_mode'))
            card = str(d_h.get('taboo_friction_anchor') or '')
            self.assertTrue(card, f'Expected taboo_friction_anchor for {h}')
            self.assertIn('【禁忌摩擦锚】', card)
            self.assertIn(marker, card)
            # Must not bleed other heroines' friction framing into single-heroine scene
            for other, other_marker in expected_markers.items():
                if other != h:
                    self.assertNotIn(other_marker, card)
            cards_by_h[h] = card
        self.assertEqual(len(set(cards_by_h.values())), 3)

        # 3. Two heroines in same intimate scene carry both distinct anchors and exclude absent heroines
        pair_state = {
            **self.state,
            'cast': ['沈知韫', '徐念薇'],
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 80 | 羞耻 55 | 体力 90 | 欲望 65 | 堕落 20 | 怀孕 False',
                '[徐念薇] 好感 80 | 羞耻 55 | 体力 90 | 欲望 65 | 堕落 20 | 怀孕 False',
            ],
            'intimate': {'scene_active': True, 'privacy': 'locked_private', 'present_actors': ['沈知韫', '徐念薇']},
        }
        pair_delta = json.loads(sc.build_user_delta(
            ROOT, pair_state, projection, [], [], '把她按在桌沿贴近深吻', None,
            None, None, None, {'clock': {'day': 1, 'time': '22:10'}, 'memory_round': 2, 'phase': 'ready'},
            self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
        ))
        pair_card = str(pair_delta.get('taboo_friction_anchor') or '')
        self.assertIn('母子血缘与守寡体面', pair_card)
        self.assertIn('姐弟名分', pair_card)
        self.assertNotIn('大嫂名分', pair_card)

    def test_intimate_somatic_retag_spark_and_cliche_radar(self):
        # 1. Identical high-arousal / high-shame / high-orgasm stats yield distinct heroine somatic briefs
        briefs = {}
        for h in ('沈知韫', '苏婉青', '徐念薇'):
            st_h = {
                **self.state,
                'cast': [h],
                'panels': [
                    '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                    f'[{h}] 好感 70 | 羞耻 82 | 体力 85 | 欲望 75 | 高潮 75 | 堕落 15 | 怀孕 False',
                ],
                'intimate': {'scene_active': True, 'privacy': 'locked_private', 'present_actors': [h], 'wetness': {h: 55}},
            }
            briefs[h] = sc.compile_state_qualitative_brief(st_h, memory_text='')
        self.assertIn('熟龄躯体滚烫充血、腰臀发软泛热、细汗浸湿冷白颈侧', briefs['沈知韫'])
        self.assertIn('个人敏感差异（仅相关接触时参考）：足踝与足弓', briefs['沈知韫'])
        self.assertIn('个人敏感差异（仅相关接触时参考）：锁骨与胸口', briefs['苏婉青'])
        self.assertIn('个人敏感差异（仅相关接触时参考）：指尖与腕骨', briefs['徐念薇'])
        self.assertNotEqual(briefs['沈知韫'], briefs['苏婉青'])
        self.assertNotEqual(briefs['苏婉青'], briefs['徐念薇'])

        # 2. Per-heroine continuation retag differentiates voice timber while preserving stop/refusal overrides
        base_line = '[panting, breathy] 嗯……轻一点。别停。'
        self.assertIn('[clenched teeth, husky, breathless]', sc._ensure_intimate_sentence_retag(base_line, '沈知韫'))
        self.assertIn('[moaning softly, breathy, whimpering]', sc._ensure_intimate_sentence_retag(base_line, '苏婉青'))
        self.assertIn('[tight, breathless, shaky breath]', sc._ensure_intimate_sentence_retag(base_line, '徐念薇'))
        stop_line = '[panting, breathy] 别碰那里！手拿开一点。'
        for h in ('沈知韫', '苏婉青', '徐念薇'):
            self.assertEqual(sc._ensure_intimate_sentence_retag(stop_line, h), stop_line)

        # 3. Intimate scene delta provides per-heroine taboo-friction framing and stable active state
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        anchors = {}
        for h in ('沈知韫', '苏婉青', '徐念薇'):
            st_i = {
                **self.state,
                'cast': [h],
                'panels': [
                    '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                    f'[{h}] 好感 70 | 羞耻 82 | 体力 85 | 欲望 75 | 高潮 75 | 堕落 15 | 怀孕 False',
                ],
                'intimate': {'scene_active': True, 'privacy': 'locked_private', 'present_actors': [h]},
            }
            d_i = json.loads(sc.build_user_delta(
                ROOT, st_i, projection, [], [], '贴近她耳边', None,
                None, None, None, {'clock': {'day': 1, 'time': '23:00'}, 'memory_round': 2, 'phase': 'ready'},
                self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
            ))
            self.assertTrue(d_i.get('intimate_mode'))
            anchors[h] = str(d_i.get('taboo_friction_anchor') or '')
        self.assertEqual(len(set(anchors.values())), 3)
        self.assertIn('母子血缘与守寡体面', anchors['沈知韫'])
        self.assertIn('大嫂名分', anchors['苏婉青'])
        self.assertIn('姐弟名分', anchors['徐念薇'])

        # 4. Intimate generic-cliché radar fires when 2 consecutive intimate turns repeat bland tropes
        bland_bed_hist = [
            {'id': 't1', 'messages': [
                {'kind': 'action', 'speaker': '徐念薇', 'text': '她腿根发软，死咬下唇，脚趾无意识蜷紧，指尖微颤。'},
            ]},
            {'id': 't2', 'messages': [
                {'kind': 'action', 'speaker': '徐念薇', 'text': '她再次双腿发软，咬紧下唇，脚趾蜷紧在床单上。'},
            ]},
        ]
        radar_hint = sc.analyze_recent_prose_rhythm(bland_bed_hist, current_cast=['徐念薇'], intimate_active=True)
        self.assertIn('近两幕重复了', radar_hint)
        self.assertIn('腿根发软/发颤', radar_hint)
        self.assertIn('咬紧下唇', radar_hint)

    def test_option_move_companions_parsing_and_entry_residue_exclusion(self):
        # 1. [MOVE:地点|同行人] parses companions strictly filtered by allowed_speakers (no offstage bleed)
        script = (
            '[A:徐念薇] 她把画笔收进木箱。\n'
            '[D:徐念薇] 画材有点重，你真要送我？\n'
            '---DECISION---\n'
            'PROMPT: 你打算怎么安排？\n'
            'A[MOVE:工作室|徐念薇]: 接过她的画箱，顺路陪她一起回工作室。\n'
            'B[MOVE:市中心顶层公寓|苏婉青,徐念薇]: 顺路去顶层公寓看看（苏婉青不在场须被自动过滤）。\n'
            'C[MOVE:公司]: 告辞后独自去公司处理事务。\n'
        )
        parsed = sc.parse_stream_story(
            script,
            allowed_speakers=['徐念薇'],
            partial=False,
            valid_destinations=['徐家主宅', '公司', '大学', '市中心顶层公寓', '工作室'],
            current_location='徐家主宅',
        )
        opts = {o['id']: o for o in parsed['decision']['options']}
        self.assertEqual(opts['A']['operation'], {'code': 'move_player', 'destination': '工作室', 'companions': ['徐念薇']})
        # 苏婉青 is not in allowed_speakers -> filtered out; 徐念薇 stays
        self.assertEqual(opts['B']['operation'], {'code': 'move_player', 'destination': '市中心顶层公寓', 'companions': ['徐念薇']})
        # Solo move keeps exact legacy schema without companions key
        self.assertEqual(opts['C']['operation'], {'code': 'move_player', 'destination': '公司'})

        # 2. When moving with a companion to an empty destination, scene_entry_residue must NOT describe the arriving companion as already inside
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        st_arr = {
            **self.state,
            'location': '工作室',
            'cast': ['徐念薇'],
            'intimate': {'scene_active': False, 'privacy': 'open_public', 'present_actors': ['徐念薇']},
        }
        move_op = {'code': 'move_player', 'destination': '工作室', 'companions': ['徐念薇']}
        delta_arr = json.loads(sc.build_user_delta(
            ROOT, st_arr, projection, [], [], '陪二姐回工作室', None,
            resolved_op=move_op, intent_evidence=None, preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': {'day': 1, 'time': '18:10'}, 'memory_round': 2, 'phase': 'ready'},
            memory_text=self.memory_text, include_full_anchor=False, mode='dual_stream_v2',
            operation_context={'requested': move_op, 'detail': {'kind': 'move_player', 'companions': ['徐念薇']}},
        ))
        self.assertNotIn('scene_entry_residue', delta_arr)

    def test_day1_glass_wall_brief_business_barrier_and_neglect_empathy_wound(self):
        import copy
        import save_store

        st0 = save_store.default_state()
        mem0 = save_store.render_memory_txt(st0, save_store.default_layers())
        view0 = {
            'location': '徐家主宅',
            'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 魅力 70 | 商业嗅觉 0',
                '[沈知韫] 好感 52 | 堕落 0 | 欲望 0 | 羞耻 100 | 体力 100 | 被动 Lv.0',
                '[苏婉青] 好感 40 | 堕落 0 | 欲望 0 | 羞耻 92 | 体力 100 | 被动 Lv.0',
                '[徐念薇] 好感 30 | 堕落 0 | 欲望 0 | 羞耻 96 | 体力 100 | 被动 Lv.0',
            ],
            'presence': st0['presence'],
            'intimate': st0['intimate'],
            'mechanics': st0['mechanics'],
            'npc_mind': st0['npc_mind'],
        }
        brief = sc.compile_state_qualitative_brief(view0, mem0)
        self.assertIn('善意冷落·玻璃墙', brief)
        self.assertIn('谨守大嫂礼数与客套周到', brief)
        self.assertIn('保持干净清冷的疏离距离', brief)
        self.assertIn('未显商业实绩前，沈知韫与公司人士本能将其视作普通在校生', brief)
        self.assertNotIn('好感52', brief)

        # Business barrier lifts cleanly once host_biz >= 30
        self.assertNotIn('普通在校生', sc._biz_sense_desc(30))
        self.assertIn('非机密决策讨论', sc._biz_sense_desc(30))

        # Early glass-wall neglect empathy wound triggers before high-aggression predation cue
        pmap_early = {'沈知韫': {'好感': '52', '堕落': '0', '羞耻': '100'}}
        cue_emp = sc._build_protagonist_wound_trigger(
            ['沈知韫'], '她客气叮嘱早点睡，公司的事别操心', [], panel_map=pmap_early,
        )
        self.assertIn('主角隐形人共情刺点', cue_emp)

        # Adversarial 1: 2-turn cooldown catches neglect-empathy motifs & intimate_active suppresses neglect cue
        hist_emp = [{'sequence': 1, 'messages': [{'kind': 'narration', 'text': '像借住客般静默空洞，玻璃墙后偏执暗流悄然发紧。'}]}]
        self.assertEqual(
            sc._build_protagonist_wound_trigger(['沈知韫'], '早点睡吧', hist_emp, panel_map=pmap_early),
            '',
        )
        self.assertNotIn(
            '主角隐形人共情刺点',
            sc._build_protagonist_wound_trigger(['沈知韫'], '早点睡吧', [], panel_map=pmap_early, intimate_active=True),
        )

        # Adversarial 2: Active intimacy/afterglow suppresses cold glass-wall text; high biz>=30 drops business-outsider subclause
        st_intl = copy.deepcopy(view0)
        st_intl['intimate'] = copy.deepcopy(st0['intimate'])
        st_intl['intimate']['scene_active'] = True
        st_intl['intimate']['afterglow_window']['沈知韫'] = {'turns': 2, 'fluid_relief_grace': False, 'orgasm_count': 1}
        brief_intl = sc.compile_state_qualitative_brief(st_intl, mem0)
        self.assertNotIn('善意冷落·玻璃墙', brief_intl)

        st_hibiz = copy.deepcopy(view0)
        st_hibiz['panels'][0] = '[系统宿主] 积分 50 | 经验值 20 | 体力 100 | 魅力 70 | 商业嗅觉 80'
        brief_hibiz = sc.compile_state_qualitative_brief(st_hibiz, mem0)
        self.assertIn('善意冷落·玻璃墙', brief_hibiz)
        self.assertNotIn('视志北为无需操心的后辈局外人', brief_hibiz)

        # Adversarial 3: Stage 2 persona_anchors adapts dynamically once heroine exits early glass wall
        proj_s2 = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}}
        spec_early = sc.build_settlement_spec(
            ROOT, view0, proj_s2, '看看周围', None, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '22:40'}, 'action_index': 1},
            mem0, {'kind': 'action'}, {'format': 'json'}, None,
        )
        self.assertLess(len(spec_early['system_prompt']), 10600)
        self.assertIn('低好感期', spec_early['user_context']['persona_anchors']['沈知韫'])
        self.assertIn('主角商嗅尚低', spec_early['user_context']['persona_anchors']['沈知韫'])

        view_late = copy.deepcopy(view0)
        view_late['panels'][1] = '[沈知韫] 好感 85 | 堕落 20 | 欲望 40 | 羞耻 60 | 体力 100 | 被动 Lv.2'
        spec_late = sc.build_settlement_spec(
            ROOT, view_late, proj_s2, '聊聊近况', None, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 4, 'time': '20:00'}, 'action_index': 5},
            mem0, {'kind': 'action'}, {'format': 'json'}, None,
        )
        self.assertNotIn('低好感期', spec_late['user_context']['persona_anchors']['沈知韫'])
        self.assertIn('已越过初期疏离', spec_late['user_context']['persona_anchors']['沈知韫'])


if __name__ == '__main__':
    unittest.main()



