import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import save_store


def _load_cleaner():
    spec = importlib.util.spec_from_file_location('save_cleaner_v3_test', ROOT / '存档清理器.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SaveV3SchemaTests(unittest.TestCase):
    def test_default_v3_structures(self):
        st = save_store.default_state()
        ms = save_store.default_memory_store('测试序幕', prologue_active=True)

        self.assertEqual(st['version'], save_store.SAVE_SCHEMA_VERSION)
        self.assertEqual(ms['version'], save_store.MEMORY_SCHEMA_VERSION)
        self.assertEqual(set(st['buffs'].keys()), {'host', 'actors', 'zones'})
        self.assertEqual(set(st['buffs']['actors'].keys()), set(save_store.HEROINES))
        self.assertEqual(st['just_expired_buffs'], [])
        self.assertNotIn('legacy_counters', st['lifecycle'])
        self.assertEqual(st['lifecycle']['version'], 2)
        self.assertFalse(hasattr(save_store, 'migrate_from_legacy_texts'))
        self.assertFalse(hasattr(save_store, '_parse_legacy_items'))
        self.assertFalse(hasattr(save_store, 'harvest_engine_txt_mutations'))

    def test_incompatible_v2_and_v1_rejected(self):
        with self.assertRaises(save_store.IncompatibleSaveVersionError):
            save_store.normalize_state({'version': 2, 'panels': {}})

        with self.assertRaises(save_store.IncompatibleSaveVersionError):
            save_store.normalize_memory_store({'version': 2, 'episodes': []})

        with self.assertRaises(save_store.IncompatibleSaveVersionError):
            save_store.normalize_memory_store({'version': 1, 'layers': {'L1': []}})

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / '存档').mkdir(parents=True)
            (d / save_store.SAVE_STATE_PATH).write_text(json.dumps({'version': 2}), encoding='utf-8')
            (d / save_store.MEMORY_STORE_PATH).write_text(json.dumps({'version': 2}), encoding='utf-8')
            with self.assertRaises(save_store.IncompatibleSaveVersionError):
                save_store.load_bundle(d)

    def test_scoped_buffs_and_expired_notices_normalization(self):
        raw = save_store.default_state()
        raw['buffs'] = {
            'host': [
                {'name': '因果代行', 'domain': 'proxy', 'tier': 'L3', 'turns': 4, 'effect': '替身履职'},
                {'name': '因果代行', 'domain': 'proxy', 'tier': 'L3', 'turns': 3, 'effect': '刷新后'},
                {'name': '无效归零', 'domain': 'mental', 'tier': 'L1', 'turns': 0, 'effect': '应被过滤'},
            ],
            'actors': {
                '沈知韫': [
                    {'name': '持续_体液锁定', 'domain': 'physiology', 'turns': 24, 'effect': '欲望锁底>=85'},
                    {'name': '冷萃急护镇痛', 'domain': 'medical', 'tier': 'L2', 'turns': 3, 'effect': '降温退红'},
                ],
                '苏婉青': [],
                '徐念薇': [],
            },
            'zones': [
                {
                    'name': '玄铁静界',
                    'domain': 'stealth',
                    'tier': 'L3',
                    'turns': 4,
                    'location': '公司',
                    'sub_location': '顶层董事长办公室',
                    'effect': '声息隔绝',
                }
            ],
        }
        raw['just_expired_buffs'] = [
            {'scope': 'actor', 'target': '苏婉青', 'name': '归声覆目', 'domain': 'stealth', 'effect': '替音结束', 'expired_at': {'day': 3, 'time': '09:52'}}
        ]
        norm = save_store.normalize_state(raw)
        self.assertEqual(len(norm['buffs']['host']), 1)
        self.assertEqual(norm['buffs']['host'][0]['turns'], 3)
        self.assertEqual(norm['buffs']['host'][0]['decay_mode'], 'global_turn')

        szy_buffs = norm['buffs']['actors']['沈知韫']
        self.assertEqual(len(szy_buffs), 2)
        self.assertEqual(szy_buffs[0]['domain'], 'physiology')
        self.assertEqual(szy_buffs[0]['decay_mode'], 'global_turn')
        self.assertEqual(szy_buffs[1]['domain'], 'medical')
        self.assertEqual(szy_buffs[1]['decay_mode'], 'presence_or_clock')

        self.assertEqual(len(norm['buffs']['zones']), 1)
        self.assertEqual(norm['buffs']['zones'][0]['location'], '公司')
        self.assertEqual(norm['buffs']['zones'][0]['sub_location'], '顶层董事长办公室')
        self.assertEqual(len(norm['just_expired_buffs']), 1)

        rendered_txt = save_store.render_memory_txt(norm, save_store.default_memory_store('', prologue_active=False))
        self.assertIn('▶ 系统宿主（持续法则）', rendered_txt)
        self.assertIn('[因果代行] [代行/L3]', rendered_txt)
        self.assertIn('▶ 房间环境法则', rendered_txt)
        self.assertIn('[玄铁静界] [潜行/L3@公司·顶层董事长办公室]', rendered_txt)
        self.assertIn('[冷萃急护镇痛] [医疗/L2]', rendered_txt)
        self.assertIn('▶ 本轮刚消退状态（只读提示）', rendered_txt)

    def test_memory_v3_anchor_fields_and_one_way_txt_isolation(self):
        ms = save_store.default_memory_store('', prologue_active=False)
        ms['anchors'] = [
            {
                'id': 'A-001',
                'kind': 'clue',
                'day': 1,
                'importance': 4,
                'topic_key': '红签并购案_对赌条款',
                'keywords': ['红签并购', '对赌', '7天豁免', '红签并购'],
                'known_by': ['徐志北', '沈知韫'],
                'text': '红签并购案对赌条款不可抗力豁免期仅7天',
            }
        ]
        ms['resolved_anchors'] = [
            {
                'id': 'A-002',
                'kind': 'milestone',
                'day': 2,
                'status': 'superseded',
                'superseded_by': 'A-001',
                'known_by': ['徐志北'],
                'text': '旧过程节点',
            }
        ]
        norm_ms = save_store.normalize_memory_store(ms)
        self.assertEqual(norm_ms['anchors'][0]['topic_key'], '红签并购案_对赌条款')
        self.assertEqual(norm_ms['anchors'][0]['keywords'], ['红签并购', '对赌', '7天豁免'])
        self.assertEqual(norm_ms['resolved_anchors'][0]['status'], 'superseded')
        self.assertEqual(norm_ms['resolved_anchors'][0]['superseded_by'], 'A-001')

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = save_store.default_state()
            st['panels']['系统宿主']['积分'] = 88
            save_store.save_bundle(d, st, norm_ms)
            # Tamper with one-way rendered .txt; load_bundle MUST ignore it and read pure JSON truth
            txt_p = d / save_store.RENDERED_MEMORY_PATH
            txt_p.write_text(txt_p.read_text(encoding='utf-8').replace('积分 88', '积分 99999'), encoding='utf-8')
            loaded_st, loaded_ms, _ = save_store.load_bundle(d)
            self.assertEqual(loaded_st['panels']['系统宿主']['积分'], 88)
            self.assertEqual(loaded_ms['version'], save_store.MEMORY_SCHEMA_VERSION)

    def test_cleaner_v3_templates_and_legacy_slot_rejection(self):
        cleaner = _load_cleaner()
        tpls = cleaner._initial_templates()
        ss_tpl = json.loads(tpls[save_store.SAVE_STATE_PATH])
        ms_tpl = json.loads(tpls[save_store.MEMORY_STORE_PATH])
        self.assertEqual(ss_tpl['version'], save_store.SAVE_SCHEMA_VERSION)
        self.assertEqual(ms_tpl['version'], save_store.MEMORY_SCHEMA_VERSION)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Minimal marker files required by cleaner.project_root
            (root / 'injection_core.py').write_text('# stub\n', encoding='utf-8')
            (root / 'round_runtime.py').write_text('# stub\n', encoding='utf-8')
            # Write a v3 save and create a v3 slot
            st_v3 = save_store.default_state()
            ms_v3 = save_store.default_memory_store('', prologue_active=False)
            save_store.save_bundle(root, st_v3, ms_v3)
            (root / 'data.json').write_text(json.dumps(cleaner._initial_data_dict(), ensure_ascii=False), encoding='utf-8')
            slot_v3 = cleaner.create_save_slot(root, label='v4测试槽', kind='manual')
            self.assertFalse(slot_v3['incompatible'])
            self.assertEqual(slot_v3['schema_version'], save_store.SAVE_SCHEMA_VERSION)

            # Create a legacy v2 slot manually and verify list/restore guards
            (root / save_store.SAVE_STATE_PATH).write_text(json.dumps({'version': 2, 'panels': {}}), encoding='utf-8')
            (root / save_store.MEMORY_STORE_PATH).write_text(json.dumps({'version': 2, 'episodes': []}), encoding='utf-8')
            slot_v2 = cleaner.create_save_slot(root, label='旧v2槽', kind='manual')
            self.assertTrue(slot_v2['incompatible'])

            listed = {s['id']: s for s in cleaner.list_save_slots(root)}
            self.assertFalse(listed[slot_v3['id']]['incompatible'])
            self.assertTrue(listed[slot_v2['id']]['incompatible'])

            with self.assertRaises(save_store.IncompatibleSaveVersionError):
                cleaner.restore_save_slot(root, slot_v2['id'], auto_backup_current=False)

            # Ultra-legacy reset-backup missing save_state.json (schema_version=0) MUST also be marked incompatible=True
            legacy_dir = root / '.round-runtime' / 'reset-backups' / '20261121_132528_legacy0001'
            legacy_dir.mkdir(parents=True, exist_ok=True)
            (legacy_dir / 'manifest.json').write_text(
                json.dumps({'entries': [{'path': '存档/全局记忆库.txt', 'before': 'abc'}]}),
                encoding='utf-8',
            )
            (legacy_dir / 'slot-0').write_text('old txt only', encoding='utf-8')
            leg_meta = cleaner._inspect_legacy_backup(root, legacy_dir)
            self.assertIsNotNone(leg_meta)
            self.assertTrue(leg_meta['legacy'])
            self.assertEqual(leg_meta['schema_version'], 0)
            self.assertTrue(leg_meta['incompatible'])

    def test_memory_state_pure_v3_json_and_shop_catalog_7part_and_409_handler(self):
        import round_runtime as rr
        import story_progression as sp

        # 1. round_runtime._memory_state() stays pure JSON on Schema v3 even if TXT was externally edited
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = save_store.default_state()
            st['runtime']['last_closed'] = 3
            ms = save_store.default_memory_store('', prologue_active=False)
            ms['episodes'].append({
                'id': 'EP-001', 'day': 3, 'time_range': '10:00', 'location': '公司',
                'sub_location': '', 'entities': ['徐志北'], 'known_by': ['徐志北'],
                'tags': [], 'summary': '测试幕', 'is_prologue': False,
            })
            save_store.save_bundle(d, st, ms)
            # Corrupt TXT L1 layer deliberately to prove _memory_state never falls back to parsing TXT
            files = {
                rr.FILES[0]: b'\xe3\x80\x901\xe3\x80\x91a\n\xe3\x80\x901\xe3\x80\x91b\n',
                save_store.SAVE_STATE_PATH: (d / save_store.SAVE_STATE_PATH).read_bytes(),
                save_store.MEMORY_STORE_PATH: (d / save_store.MEMORY_STORE_PATH).read_bytes(),
            }
            fake_engine = type('E', (), {'BASE_DIR': str(d)})()
            _, display_layers, last = rr._memory_state(fake_engine, files)
            self.assertEqual(last, 3)
            self.assertIn('L1', display_layers)

        # 2. All 16 static shop buff items (13 original + SHOP-038/039/042) are explicit 7-part v3 format & self-describing
        cat = sp.load_shop_catalog(ROOT)
        buff_items = [it for it in cat['items'] if str(it.get('system_effect') or '').startswith('buff:')]
        self.assertEqual(len(buff_items), 17)
        for it in buff_items:
            eff = it['system_effect']
            self.assertIsNotNone(sp.VALID_SYSTEM_EFFECT_RE.fullmatch(eff), f'Invalid 7-part effect: {it["id"]} {eff}')
            p_no_hint = sp.parse_buff_effect_v3(eff)
            self.assertEqual(len(eff.split(':', 6)), 7)
            if it['id'] == 'SHOP-024':
                self.assertEqual(p_no_hint['domain'], 'stealth')
                self.assertEqual(p_no_hint['scope'], 'zone')
            elif it['id'] in ('SHOP-017', 'SHOP-026'):
                self.assertEqual(p_no_hint['domain'], 'stealth')

        # 3. Flask errorhandler maps IncompatibleSaveVersionError to HTTP 409 + structured JSON
        try:
            from flask import Flask
            import story_service
        except ImportError:
            return
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
            (d / 'txt文件').symlink_to(ROOT / 'txt文件')
            (d / '存档').mkdir()
            (d / save_store.SAVE_STATE_PATH).write_text(json.dumps({'version': 2, 'panels': {}}), encoding='utf-8')
            (d / save_store.MEMORY_STORE_PATH).write_text(json.dumps({'version': 2, 'episodes': []}), encoding='utf-8')
            (d / save_store.RENDERED_MEMORY_PATH).write_text('old', encoding='utf-8')
            (d / save_store.RENDERED_ITEMS_PATH).write_text('old', encoding='utf-8')
            (d / 'data.json').write_text(json.dumps({'round': 1, 'storyNodes': []}), encoding='utf-8')
            app = Flask(__name__)
            story_service.register_story_routes(app, d)
            client = app.test_client()
            for ep in ('/api/story/shop', '/api/story/live'):
                resp = client.get(ep)
                self.assertEqual(resp.status_code, 409, f'{ep} expected 409, got {resp.status_code}')
                payload = resp.get_json()
                self.assertEqual(payload.get('code'), 'incompatible_save')
                self.assertEqual(payload.get('action'), 'new_game')
                self.assertIn(save_store.schema_label(), payload.get('error', ''))


if __name__ == '__main__':
    unittest.main()
