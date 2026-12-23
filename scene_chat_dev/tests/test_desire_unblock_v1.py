import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import round_runtime as rr
import save_store
import story_progression as sp


def _setup_temp_root():
    tmp = tempfile.TemporaryDirectory(prefix='tmp_desire_unblock-')
    root = Path(tmp.name)
    (root / 'txt文件').symlink_to(ROOT / 'txt文件', target_is_directory=True)
    (root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
    (root / 'data.json').write_text('{}', encoding='utf-8')
    st = save_store.default_state()
    ly = save_store.default_layers()
    save_store.save_bundle(root, st, ly)
    return tmp, root


def _bind_engine(root: Path):
    prev = (ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
    ic.BASE_DIR = str(root)
    ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
    ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
    ic.DATA_JSON_FILE = str(root / 'data.json')
    return prev


def _restore_engine(prev):
    ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev


class DesireUnblockV1Tests(unittest.TestCase):
    """欲望/高潮结算解锁：词表、接触 pending、引用句自证与 seq42 回放。"""

    def setUp(self):
        self.tmp, self.root = _setup_temp_root()
        self.prev_engine = _bind_engine(self.root)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        _restore_engine(self.prev_engine)
        self.tmp.cleanup()

    def test_01_seq42_prose_produces_ranked_touch_facts(self):
        text = (
            '你微弯两根沾满滑腻淫水的指节，借着湿热粘滑的阻力精准顶到她小穴深处那处微微隆起、粗糙温热的敏感凸起，'
            '指腹沉甸甸地贴上去，不急不缓地一寸寸重重碾压、画圈刮磨。'
        )
        facts = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': text}], ['苏婉青'])
        touches = [r for r in facts if r['kind'] == 'touch' and r['result'] == 'confirmed']
        self.assertTrue(any(r.get('zone') == 'core' and r.get('rank') == 4 for r in touches), touches)
        self.assertTrue(any('指腹' in (r.get('region') or '') for r in touches), touches)

    def test_02_contact_pending_no_longer_blocks_facts(self):
        st = save_store.default_state()
        st['npc_mind']['苏婉青'].setdefault('relations', {})['pending'] = {'接触': 2}
        facts = [dict(kind='touch', heroine='苏婉青', occurred=True, result='confirmed',
                      message_index=1, offset=0, evidence='指腹沉甸甸地贴上去', rank=1)]
        sp._player_pause_facts('……', ['苏婉青'], facts, st)
        self.assertTrue(facts[0]['occurred'])
        self.assertEqual(facts[0]['result'], 'confirmed')

        # 玩家主动暂停仍须封存本轮接触证据
        st2 = save_store.default_state()
        st2['npc_mind']['苏婉青'].setdefault('relations', {})['pending'] = {'玩家暂停': 2}
        facts2 = [dict(kind='touch', heroine='苏婉青', occurred=True, result='confirmed',
                       message_index=1, offset=0, evidence='指腹沉甸甸地贴上去', rank=1)]
        sp._player_pause_facts('……', ['苏婉青'], facts2, st2)
        self.assertFalse(facts2[0]['occurred'])
        self.assertEqual(facts2[0]['result'], 'blocked')

    def test_03_admit_tags_quote_fallback_ds04(self):
        engine = rr._engine(self.root, self.root)
        ds04 = ic._event_tag('DS_04')
        admitted = sp._admit_tags(engine, [ds04], '苏婉青', '指尖顶到她小穴深处', [], 'C', True)
        self.assertIn(ds04, admitted)
        # 引用句带叫停词 → 不走兜底，仍被拒
        blocked = sp._admit_tags(engine, [ds04], '苏婉青', '别再按那里了', [], 'C', True)
        self.assertEqual(blocked, [])

    def test_04_seq42_pipeline_gains_desire_and_orgasm(self):
        prose = (
            '你微弯两根沾满滑腻淫水的指节，借着湿热粘滑的阻力精准顶到她小穴深处那处微微隆起、粗糙温热的敏感凸起，'
            '指腹沉甸甸地贴上去，不急不缓地一寸寸重重碾压、画圈刮磨。'
        )
        facts = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': prose}], ['苏婉青'])
        for row in facts:
            if row['kind'] == 'touch' and row['result'] == 'confirmed':
                row['eligible'] = ic.permitted_contact(row, 'C', False)

        engine = rr._engine(self.root, self.root)
        quote = '借着湿热粘滑的阻力精准顶到她小穴深处那处微微隆起、粗糙温热的敏感凸起'
        tags = [ic._event_tag('DS_04'), ic._event_tag('DS_16'), ic._event_tag('SHAME_03')]
        admitted = sp._admit_tags(engine, tags, '苏婉青', quote, facts, 'C', False)
        self.assertIn(ic._event_tag('SHAME_03'), admitted)
        self.assertIn(ic._event_tag('DS_04'), admitted)
        self.assertIn(ic._event_tag('DS_16'), admitted)

        res = ic.process_desire_stamina_system(
            {'苏婉青': [ic._event_tag('DS_04'), ic._event_tag('DS_16')]},
            ic.MEMORY_FILE,
            active_cast=['苏婉青'],
            shame_events={'苏婉青': [ic._event_tag('SHAME_03')]},
            intimate_active=False,
            host_charm=71,
        )
        self.assertGreaterEqual(res['苏婉青']['欲望'], 10)
        self.assertGreater(res['苏婉青']['高潮'], 0)

    def test_05_historical_highfreq_vocab_parses(self):
        cases = [
            ('肉棒依旧死死插在她湿热发抖的骚逼最深处', 'core'),
            ('指尖探上她滚烫滑腻的嫩逼与敏感阴蒂', 'core'),
            ('徐志北低头吻上她的玉足足弓与脚趾', 'foot'),
            ('徐志北的指腹碾过她饱满的奶子', 'chest'),
        ]
        for text, expected_zone in cases:
            facts = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': text}], ['苏婉青'])
            touches = [r for r in facts if r['kind'] == 'touch' and r['result'] == 'confirmed']
            self.assertTrue(any(r.get('zone') == expected_zone for r in touches),
                            (text, expected_zone, touches))

        leg = ic.action_facts(
            [{'kind': 'action', 'speaker': '徐志北', 'text': '徐志北的掌心抚过她白皙的腿根与臀肉'}],
            ['苏婉青'],
        )
        regions = {r.get('region') for r in leg if r['kind'] == 'touch'}
        self.assertTrue({'腿根', '臀肉'} & regions, regions)


if __name__ == '__main__':
    unittest.main()
