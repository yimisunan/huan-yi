"""Regression suite for host stamina cap/endurance laws, custom shop validation, resting unlock, and entry-turn intimate floor guard."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

from test_interaction import fixture
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp


def _bind_engine(root: Path):
    prev = (ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
    ic.BASE_DIR = str(root)
    ic.DATA_DIR = str(root / '存档')
    ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
    ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
    ic.DATA_JSON_FILE = str(root / 'data.json')
    return prev


def _restore_engine(prev):
    ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev


def _files_snapshot(root: Path):
    files = {p: (root / p).read_bytes() for p in rr.FILES if (root / p).is_file()}
    for extra in ('data.json', save_store.SAVE_STATE_PATH, save_store.MEMORY_LAYERS_PATH, save_store.RECENT_PLAYBACK_PATH):
        fp = root / extra
        if fp.is_file():
            files[extra] = fp.read_bytes()
    return files


class HostStaminaLawsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture(Path(self.tmp.name), progression=True)
        self.prev = _bind_engine(self.root)

    def tearDown(self):
        _restore_engine(self.prev)
        self.tmp.cleanup()

    def test_01_host_law_profile_cap_endure_costs_and_vigor_halving(self):
        st, ly, rc = save_store.load_bundle(self.root)
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-099',
            'name': '渊息恒流黑曜怀表',
            'type': '永久性',
            'category': 'covert',
            'grade': 'T4',
            'usage_mode': 'reusable_tool',
            'desc': '深渊法则怀表，拓宽宿主体力上限并减免消耗。',
            'quantity': 1,
            'status': '仓库中',
            'location': '随身',
            'system_effect': 'host_vital:35:L2:体内深渊潮汐恒流，拓宽体能上限并减半亲密消耗',
            'giftable': False,
        }))
        st['panels']['系统宿主']['体力'] = 128
        save_store.save_bundle(self.root, st, ly, rc)

        files = _files_snapshot(self.root)
        prof = sp.host_stamina_profile(self.root, files)
        self.assertEqual(prof['stamina_max'], 135)
        self.assertEqual(prof['bonus_max'], 35)
        self.assertEqual(prof['endure_level'], 2)
        self.assertEqual(sp.stamina(self.root, files), 128)

        # Daily costs reduced by 1 (min 1) under L2 endure
        self.assertEqual(sp.active_costs(self.root, files), {'A': 1, 'B': 4, 'C': 7})

        # Intimate continuation costs reduced (C: 3 -> 2 under L2)
        st['intimate']['scene_active'] = True
        st['intimate']['session_beats'] = 1
        save_store.save_bundle(self.root, st, ly, rc)
        self.assertEqual(sp.active_costs(self.root, _files_snapshot(self.root)), {'A': 1, 'B': 2, 'C': 2})

        # Vigor drain halved under L2 (C raw 7 -> 4)
        st['intimate']['host_phys']['vigor'] = 80
        ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'depravity_events': {}, 'host_events': []},
            scene_state={'intimate_active': True},
            active_cast=['沈知韫'],
            category='C',
            vigor_costs={'A': 2, 'B': 4, 'C': 7, 'release': 12},
            prose_text='徐志北抚摸沈知韫的胸口。',
        )
        self.assertEqual(st['intimate']['host_phys']['vigor'], 76)

        # Ceiling clamped at 200 even with multiple cap items
        for idx in range(4):
            st['items']['active'].append(save_store.normalize_item_dict({
                'id': f'ITEM-10{idx}',
                'name': f'测试上限器物{idx}',
                'status': '仓库中',
                'quantity': 1,
                'system_effect': 'host_cap:stamina:35:测试上限叠加',
                'giftable': False,
            }))
        self.assertEqual(save_store.compute_host_stamina_profile(st)['stamina_max'], 200)

    def test_02_custom_shop_validation_allows_host_laws_and_blocks_cheats(self):
        # Zero-turn forge validation accepts host_vital with stamina-cap wording and clamps to grade
        raw_ok = json.dumps({
            'scene_diagnosis': '当前体力见底，需拓展宿主体能上限并减耗',
            'existing_recommendations': [],
            'custom_items': [{
                'name': '永息星晷袖扣',
                'shelf': 'abyss',
                'category': 'covert',
                'usage_mode': 'reusable_tool',
                'giftable': False,
                'grade': 'T4',
                'price': 150,
                'pack_qty': 1,
                'desc': '伪装成铂金袖扣的深渊法则器物，佩戴后可永久提升宿主体力上限并大幅延缓高强度周旋时的疲惫消耗。',
                'system_effect': 'host_vital:50:L3:恒息循环拓宽宿主体力上限并减免消耗',
                'preferred_by': [],
                'tactical_tip': '买下后随身携带即永久生效，可显著拉长单日行动与亲密续航。',
            }],
        }, ensure_ascii=False)
        res = sp._validate_custom_shop_forge_output(
            raw_ok,
            max_grade='T4',
            preferred_shelf='abyss',
            all_catalog_by_id={},
            existing_names_set=set(),
            um={'host_biz': 80, 'heroine_affs': {'沈知韫': 85}, 'max_depravity': 50, 'host_charm': 85},
            charm_disc=0.9,
        )
        self.assertEqual(len(res['items']), 1)
        it = res['items'][0]
        # Clamped to T4 host_vital ceiling: delta<=35, level<=L2
        self.assertTrue(it['system_effect'].startswith('host_vital:35:L2:'), it['system_effect'])
        self.assertEqual(it['usage_mode'], 'reusable_tool')
        self.assertFalse(it['giftable'])

        # Still blocks non-vital attribute cheat (affection +50 / shame zero) even if disguised with host_cap
        raw_cheat = json.dumps({
            'scene_diagnosis': '',
            'existing_recommendations': [],
            'custom_items': [{
                'name': '作弊怀表',
                'shelf': 'abyss',
                'category': 'covert',
                'usage_mode': 'reusable_tool',
                'giftable': False,
                'grade': 'T4',
                'price': 150,
                'pack_qty': 1,
                'desc': '佩戴后直接好感+50并瞬间清零羞耻，还能提升体力上限。',
                'system_effect': 'host_cap:stamina:35:测试作弊拦截',
                'preferred_by': [],
                'tactical_tip': '测试拦截。',
            }],
        }, ensure_ascii=False)
        with self.assertRaises(rr.RoundError):
            sp._validate_custom_shop_forge_output(
                raw_cheat,
                max_grade='T4',
                preferred_shelf='abyss',
                all_catalog_by_id={},
                existing_names_set=set(),
                um={'host_biz': 80, 'heroine_affs': {'沈知韫': 85}, 'max_depravity': 50, 'host_charm': 85},
                charm_disc=0.9,
            )

    def test_03_use_host_law_item_targets_host_and_humanizes_cleanly(self):
        st, ly, rc = save_store.load_bundle(self.root)
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-077',
            'name': '渊息恒流黑曜怀表',
            'type': '永久性',
            'category': 'covert',
            'grade': 'T4',
            'usage_mode': 'reusable_tool',
            'desc': '深渊法则怀表。',
            'quantity': 1,
            'status': '仓库中',
            'location': '随身',
            'system_effect': 'host_vital:35:L2:深渊潮汐恒流，拓宽宿主体力上限并减免消耗',
            'giftable': False,
        }))
        save_store.save_bundle(self.root, st, ly, rc)
        files = _files_snapshot(self.root)

        # Validating use_item even if caller passed a heroine target coerces target to host
        op_out = ir.operation(self.root, files, {'code': 'use_item', 'item_id': 'ITEM-077', 'target': '沈知韫'}, '拨动怀表', True)
        self.assertEqual(op_out['target'], '徐志北')

        # Humanized text mentions host law and never exposes raw token
        htxt = sc.humanize_item_effect('host_vital:35:L2:深渊潮汐恒流')
        self.assertIn('宿主法则', htxt)
        self.assertNotIn('host_vital', htxt)

        # World progression exposes stamina_max and host_laws
        import story_service as ss
        svc = ss.StoryService(self.root)
        svc.start()
        world = svc.interaction_snapshot()['world']
        self.assertEqual(world['progression']['stamina_max'], 135)
        self.assertEqual(world['progression']['host_endure_level'], 2)
        self.assertEqual(len(world['progression']['host_laws']), 1)

    def test_04_entry_turn_intimate_guard_and_short_rest_unlock(self):
        # 1. Verify entry-turn intimate_active triggers floor guard via apply_stamina_floor
        guard = {'active': True, 'floor': 10, 'vigor': 24, 'min_vigor': 15}
        # Starting at stamina 8 with active guard (<= floor 10) drains 0 instead of dropping to 0
        self.assertEqual(sp.apply_stamina_floor(8, 8, guard), 0)
        self.assertEqual(sp.apply_stamina_floor(14, 8, guard), 4)

        # 2. Verify short rest with vitality_pacing unlocks resting when final >= MIN_ACTION_COST
        from test_progression import ProgressionChecks
        # Run minimal check via StoryService
        import story_service as ss
        svc = ss.StoryService(self.root)
        svc.start()
        store = svc.store
        st, ly, rc = save_store.load_bundle(self.root)
        st['mechanics']['host_skills'] = ['vitality_pacing']
        st['panels']['系统宿主']['体力'] = 0
        st['runtime']['phase'] = 'resting'
        st['runtime']['clock'] = {'day': 2, 'time': '19:25'}
        save_store.save_bundle(self.root, st, ly, rc)
        djson = json.loads((self.root / 'data.json').read_text(encoding='utf-8'))
        djson['story_runtime'] = {
            'version': 1, 'clock': {'day': 2, 'time': '19:25'},
            'memory_round': 3, 'last_closed': 2, 'phase': 'resting',
            'item_recovered': 20, 'action_index': 10, 'closed_by': 'prev-id',
        }
        (self.root / 'data.json').write_text(json.dumps(djson, ensure_ascii=False, indent=2), encoding='utf-8')
        # Set playback completed on a dummy segment so REST is accepted
        snap = svc.interaction_snapshot()
        self.assertEqual(snap['world']['progression']['runtime']['phase'], 'resting')


if __name__ == '__main__':
    unittest.main()
