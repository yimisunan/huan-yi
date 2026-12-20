import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import save_store
import story_progression as sp


class MemoryV3RecallAndAgingTests(unittest.TestCase):
    def test_four_slot_quota_guarantees_d1_clues_over_d3_intimate_flood(self):
        ms = save_store.default_memory_store('', prologue_active=False)
        # Seed D1 & D2 core clues (even with low imp=2 on A-001!)
        ms = save_store.record_memory_turn(
            ms,
            fact='第1日复核红签并购案，发现对赌条款不可抗力豁免期缩至7天。',
            anchor_ops=[{
                'op': 'add', 'kind': 'clue', 'importance': 2,
                'text': '红签并购案对赌线半年兜底，附注第三条将不可抗力豁免期缩至7天；若供应链被拖住将被迫溢价回购',
                'known_by': ['徐志北', '沈知韫'],
            }],
            day=1, time_str='20:00', location='公司', known_by=['徐志北', '沈知韫'],
        )
        ms = save_store.record_memory_turn(
            ms,
            fact='第2日徐念薇提及青年画展终审裁掉三分之一名额，需补交构图草稿。',
            anchor_ops=[{
                'op': 'add', 'kind': 'clue', 'importance': 3,
                'text': '青年画展终审裁掉三分之一名额，徐念薇须在48小时内补交最初构图草稿与手记',
                'known_by': ['徐志北', '徐念薇'],
            }],
            day=2, time_str='09:00', location='大学', known_by=['徐志北', '徐念薇'],
        )
        # Inject 15 D3 apartment high-importance anchors directly to stress-test recall against legacy bloat
        for idx in range(15):
            ms['anchors'].append({
                'id': f'A-{100 + idx:03d}',
                'kind': 'relationship' if idx % 2 else 'milestone',
                'day': 3,
                'topic_key': '',
                'keywords': ['公寓', f'温存{idx}'],
                'entities': ['徐志北', '苏婉青'],
                'known_by': ['徐志北', '苏婉青'],
                'status': 'active',
                'importance': 4,
                'text': f'第3日公寓主卧温存第{idx + 1}拍细节记录，苏婉青卸防依恋挽留徐志北。',
            })
        ms['next_anchor_seq'] = 120
        ms['episodes'].append({
            'id': 'EP-043',
            'day': 3,
            'time_range': '10:30-11:50',
            'location': '市中心顶层公寓',
            'sub_location': '主卧大床',
            'entities': ['徐志北', '苏婉青'],
            'known_by': ['徐志北', '苏婉青'],
            'tags': [],
            'summary': '第3日公寓主卧温存细节，苏婉青交底徐承邺回城习性并约定今晚同桌吃饭。',
            'is_prologue': False,
        })

        # Query explicitly mentions D1/D2 threads while standing in D3 apartment with Su Wanqing
        mv = save_store.retrieve_memory_view(
            ms,
            query='今晚同桌吃饭，同时核对红签并购案7天豁免期和徐念薇青年画展手稿',
            cast=['苏婉青'],
            present_actors=['徐志北', '苏婉青'],
            location='市中心顶层公寓',
            max_chars=3600,
            incremental=False,
        )
        sel = set(mv['selected_ids'])
        self.assertIn('A-001', sel, f'D1 core clue A-001 crowded out! selected={mv["selected_ids"]}')
        self.assertIn('A-002', sel, f'D2 exhibition clue A-002 crowded out! selected={mv["selected_ids"]}')
        # Verify D3 Su Wanqing flood anchors are capped strictly (<= 3 per hero/day)
        d3_flood_selected = [sid for sid in mv['selected_ids'] if sid.startswith('A-1')]
        self.assertLessEqual(len(d3_flood_selected), 3, f'Flood anchors not capped: {d3_flood_selected}')

        # Stage 2 anchor projection stays <= 18 and preserves hit clues
        s2_idx = save_store.select_stage2_anchors(
            ms, cast=['苏婉青'], query='红签并购案 青年画展', text='红签并购案对赌条款', max_count=12,
        )
        self.assertLessEqual(len(s2_idx), 12)
        s2_ids = {a['id'] for a in s2_idx}
        self.assertIn('A-001', s2_ids)
        self.assertIn('A-002', s2_ids)

    def test_anchor_supersede_anti_bloat_and_known_by_completion_and_share(self):
        ms = save_store.default_memory_store('', prologue_active=False)

        # 1. Explicit anchor known_by=['徐志北'] is strictly honored (no silent leak to onstage heroine);
        #    omitted known_by defaults to all unblinded on-stage witnesses.
        ms = save_store.record_memory_turn(
            ms,
            fact='九点闭门风控会签批锁死华东口子。',
            anchor_ops=[{
                'op': 'add', 'kind': 'clue', 'importance': 4,
                'text': '九点闭门风控会已由沈知韫与徐志北默契签批锁死华东异常过桥口子',
                'known_by': ['徐志北'],
            }],
            day=2, time_str='09:10', location='公司', known_by=['徐志北', '沈知韫'],
        )
        self.assertEqual(ms['anchors'][0]['known_by'], ['徐志北'])
        self.assertTrue(len(ms['anchors'][0]['keywords']) >= 2)

        ms = save_store.record_memory_turn(
            ms,
            fact='九点闭门风控会后续口径由两人共同确认。',
            anchor_ops=[{
                'op': 'add', 'kind': 'clue', 'importance': 3,
                'text': '两人在会议室共同确认了华东过桥口子的后续风控口径与汇报节奏',
            }],
            day=2, time_str='09:15', location='公司', known_by=['徐志北', '沈知韫'],
        )
        self.assertIn('沈知韫', ms['anchors'][-1]['known_by'])

        # 2. Blinded heroine (blindfold buff active) -> NOT added to known_by!
        ms = save_store.record_memory_turn(
            ms,
            fact='戴着归声覆目眼罩时苏婉青误认丈夫。',
            anchor_ops=[{
                'op': 'add', 'kind': 'milestone', 'importance': 3,
                'topic_key': '公寓眼罩初夜',
                'text': '第3日09:20苏婉青在眼罩下被徐志北亲密接触，仍误认丈夫',
                'known_by': ['徐志北'],
            }],
            day=3, time_str='09:20', location='市中心顶层公寓',
            known_by=['徐志北', '苏婉青'], blinded_actors=['苏婉青'],
        )
        blind_anchor = next(a for a in ms['anchors'] if a.get('topic_key') == '公寓眼罩初夜')
        self.assertEqual(blind_anchor['known_by'], ['徐志北'])

        # 3. Supersede old blindfold anchor when blindfold is removed + batch share!
        old_id = blind_anchor['id']
        ms = save_store.record_memory_turn(
            ms,
            fact='摘下眼罩亮明真身，苏婉青识破是小叔子并卸防交底。',
            anchor_ops=[
                {
                    'op': 'supersede', 'kind': 'milestone', 'importance': 4,
                    'topic_key': '公寓眼罩初夜',
                    'replaces': [old_id],
                    'text': '第3日09:58摘下眼罩亮明真身，苏婉青看清是小叔子徐志北后羞愤却防线失守并交底',
                },
            ],
            day=3, time_str='09:58', location='市中心顶层公寓',
            known_by=['徐志北', '苏婉青'], blinded_actors=[],
        )
        active_ids = {a['id'] for a in ms['anchors']}
        self.assertNotIn(old_id, active_ids)
        sup_rec = next((r for r in ms['resolved_anchors'] if r['id'] == old_id), None)
        self.assertIsNotNone(sup_rec)
        self.assertEqual(sup_rec['status'], 'superseded')
        self.assertTrue(sup_rec.get('superseded_by', '').startswith('A-'))
        new_rec = next(a for a in ms['anchors'] if a['id'] == sup_rec['superseded_by'])
        self.assertIn('苏婉青', new_rec['known_by'])

        # 4. Explicit share op adds on-stage heroine to an existing secret anchor
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'add', 'kind': 'secret', 'importance': 4, 'text': '替身在深圳暗中卡死徐承邺过桥尾款', 'private_host': True}],
            day=3, time_str='10:10', location='市中心顶层公寓', known_by=['徐志北', '苏婉青'],
        )
        sec_a = ms['anchors'][-1]
        self.assertEqual(sec_a['known_by'], ['徐志北'])
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'share', 'ids': [sec_a['id']], 'add_known_by': ['苏婉青']}],
            day=3, time_str='10:20', location='市中心顶层公寓', known_by=['徐志北', '苏婉青'],
        )
        sec_after = next(a for a in ms['anchors'] if a['id'] == sec_a['id'])
        self.assertIn('苏婉青', sec_after['known_by'])

        # 5. Anti-bloat safety valve: adding 5 distinct milestones for same (day, hero) keeps <= 3 active
        for k in range(5):
            ms = save_store.record_memory_turn(
                ms,
                anchor_ops=[{
                    'op': 'add', 'kind': 'milestone', 'importance': 3,
                    'text': f'第4日主宅客厅独立里程碑事件编号{k}，完全不同的道具与对话{k * 17}',
                }],
                day=4, time_str=f'1{k}:00', location='徐家主宅', known_by=['徐志北', '沈知韫'],
            )
        d4_milestones = [
            a for a in ms['anchors']
            if a['day'] == 4 and a['kind'] == 'milestone' and '沈知韫' in a['entities']
        ]
        self.assertLessEqual(len(d4_milestones), 3)

    def test_ep_anchor_fourgram_dedup_avoids_double_budget(self):
        ms = save_store.default_memory_store('', prologue_active=False)
        shared_text = '第3日11:35徐志北赠苏婉青渊织暖脉承息腰封并亲手系上，约定今晚同桌吃饭。'
        ms['episodes'].append({
            'id': 'EP-010',
            'day': 3,
            'time_range': '11:35',
            'location': '市中心顶层公寓',
            'sub_location': '主卧',
            'entities': ['徐志北', '苏婉青'],
            'known_by': ['徐志北', '苏婉青'],
            'tags': [],
            'summary': shared_text,
            'is_prologue': False,
        })
        ms['anchors'].append({
            'id': 'A-057',
            'kind': 'milestone',
            'day': 3,
            'topic_key': '',
            'keywords': ['腰封'],
            'entities': ['徐志北', '苏婉青'],
            'known_by': ['徐志北', '苏婉青'],
            'status': 'active',
            'importance': 3,
            'text': shared_text,
        })
        mv = save_store.retrieve_memory_view(
            ms, query='日常继续互动', cast=['苏婉青'],
            present_actors=['徐志北', '苏婉青'], location='市中心顶层公寓', max_chars=2400,
        )
        # EP-010 enters Slot A; near-identical A-057 is skipped in Slot B/D when not explicitly queried
        self.assertIn('EP-010', mv['selected_ids'])
        self.assertNotIn('A-057', mv['selected_ids'])

    def test_world_aging_seeds_threads_offstage_mind_and_stale_task(self):
        # 1. Director seeds & stale threads aging
        dstate = save_store.default_director()
        dstate['last_time_slot'] = 'morning'
        dstate['pending_seeds'] = [
            {'seed_id': 'SEED-EXHIBITION-SLOT', 'summary': '美院青年画展初审名单变动', 'age': 24},
            {'seed_id': 'SEED-STORM', 'summary': '窗外天色突然压低，起风发闷，像要下急雨', 'age': 2},
            {'seed_id': 'SEED-FRESH-PLOT', 'summary': '新的商业线索刚刚浮出水面', 'age': 3},
        ]
        dstate['active_threads'] = [
            {'id': 'TH-35', 'who': ['徐承邺', '沈知韫'], 'topic': '九楼十点表决与公寓摊牌同刻撞车', 'tension': 'hard', 'age': 7, 'touches': 0},
            {'id': 'TH-38', 'who': ['苏婉青', '徐承邺'], 'topic': '今晚同桌饭局与苏婉青的投名状', 'tension': 'hard', 'age': 1, 'touches': 0},
        ]
        mem_txt = '【世界导演状态】\n' + json.dumps(dstate, ensure_ascii=False) + '\n\n▲ 第一层：\n'
        updated_txt = sp.advance_director_state(
            ROOT, mem_txt,
            location='市中心顶层公寓',
            director_roll={'triggered': False},
            effective_progress=True,
            had_events=True,
            memory_fact='',
            active_cast=['苏婉青'],
            new_clock={'day': 3, 'time': '14:00'},
            day_crossed=False,
        )
        new_d = sp.parse_director_block(updated_txt)
        seed_ids = [s['seed_id'] for s in new_d['pending_seeds']]
        self.assertEqual(seed_ids, ['SEED-FRESH-PLOT'])
        thread_ids = [t['id'] for t in new_d['active_threads']]
        self.assertNotIn('TH-35', thread_ids)
        self.assertIn('TH-38', thread_ids)

        # 2. Offstage npc_mind preoccupation aging on afternoon transition
        st = save_store.default_state()
        st['npc_mind']['沈知韫']['preoccupation'] = '八点深圳复核与承邺明早返城'
        st['npc_mind']['徐念薇']['preoccupation'] = '在画室独自赶画避开徐家争斗'
        st['npc_mind']['苏婉青']['preoccupation'] = '盼徐志北今晚护住她别露马脚'
        sp.advance_npc_mind(
            st, active_cast=['苏婉青'], overnight=False, day_crossed=False,
            new_clock={'day': 3, 'time': '14:15'}, slot_changed=True,
        )
        self.assertEqual(st['npc_mind']['沈知韫']['preoccupation'], '')
        self.assertEqual(st['npc_mind']['徐念薇']['preoccupation'], '在画室独自赶画避开徐家争斗')
        self.assertEqual(st['npc_mind']['苏婉青']['preoccupation'], '盼徐志北今晚护住她别露马脚')

        # 3. Stale affection task auto-reanchor after severe drop
        st['panels']['苏婉青']['好感'] = 25
        st['tasks']['current'] = {
            'id': 'TASK-013',
            'title': '同归主宅周旋',
            'target': '苏婉青',
            'attr': '好感',
            'value': 49,
            'tier': 'small',
            'item_desc': '青竹纹白玉茶匙',
            'status': '进行中',
            'issue_round': 2,
            'complete_round': None,
        }
        note = sp.heal_stale_task_if_needed(st, cur_round=4)
        self.assertIsNotNone(note)
        self.assertTrue(st['tasks']['current']['stale_reanchor_ready'])
        self.assertEqual(st['tasks']['current']['value'], 33)
        self.assertEqual(st['tasks']['current']['reanchored_from'], 49)


if __name__ == '__main__':
    unittest.main()
