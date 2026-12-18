"""Story-set outfit strings are context-bound: a work suit must not stay glued on at home in the evening."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import save_store  # noqa: E402
import story_compiler as sc  # noqa: E402

SUIT = '墨黛重磅真丝高定西装套裙配云纱8D黑丝与黑漆皮红底尖头高跟鞋'
ROBE = '珍珠白重磅真丝长睡袍'


def _clock(t, day=2):
    return {'day': day, 'time': t}


def _att(outfit, nature, set_time, loc, day=2):
    abs_min = (day - 1) * 1440 + int(set_time[:2]) * 60 + int(set_time[3:])
    return {
        'outfit': outfit, 'state': 'neat', 'gifted_items': [],
        'outfit_ctx': {'text': outfit, 'nature': nature, 'day': day, 'min': abs_min, 'loc': loc},
    }


class OutfitContextExpiryTests(unittest.TestCase):
    def test_01_nature_classification(self):
        self.assertEqual(save_store.classify_outfit_nature(SUIT), 'outer')
        self.assertEqual(save_store.classify_outfit_nature(ROBE), 'home')
        self.assertEqual(save_store.classify_outfit_nature('浅色纯棉居家服'), 'home')

    def test_02_outer_outfit_lapses_at_home_in_the_evening_only(self):
        att = _att(SUIT, 'outer', '15:00', '公司')
        # Same day, outer context (afternoon at home, just back from the office): suit stays.
        self.assertFalse(save_store.attire_outfit_expired(att, 'outer', '徐家主宅', _clock('16:30')))
        # Evening at home (home context) well after being set: lapsed.
        self.assertTrue(save_store.attire_outfit_expired(att, 'home', '徐家主宅', _clock('21:00')))
        # Short grace right after being set (scene continuity): not lapsed yet.
        fresh = _att(SUIT, 'outer', '17:50', '徐家主宅')
        self.assertFalse(save_store.attire_outfit_expired(fresh, 'home', '徐家主宅', _clock('18:10')))
        self.assertTrue(save_store.attire_outfit_expired(fresh, 'home', '徐家主宅', _clock('18:40')))
        # New day always lapses.
        self.assertTrue(save_store.attire_outfit_expired(att, 'outer', '公司', _clock('09:00', day=3)))

    def test_03_home_outfit_lapses_when_back_in_outer_context_elsewhere(self):
        att = _att(ROBE, 'home', '22:00', '徐家主宅')
        self.assertFalse(save_store.attire_outfit_expired(att, 'outer', '徐家主宅', _clock('23:00')))
        self.assertTrue(save_store.attire_outfit_expired(att, 'outer', '公司', _clock('23:30')))

    def test_04_legacy_outfit_without_stamp_is_left_alone(self):
        att = {'outfit': SUIT, 'state': 'neat', 'gifted_items': []}
        self.assertFalse(save_store.attire_outfit_expired(att, 'home', '徐家主宅', _clock('21:00')))
        self.assertEqual(save_store.effective_attire_outfit(att, 'home', '徐家主宅', _clock('21:00')), SUIT)

    def test_05_reconcile_stamps_new_outfit_then_resets_when_lapsed(self):
        st = save_store.default_state()
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '常住'}
        st['intimate']['attire']['沈知韫'] = {'outfit': SUIT, 'state': 'neat', 'gifted_items': []}
        reset = save_store.reconcile_attire_outfit_context(st, root=ROOT, clock=_clock('15:00'))
        self.assertEqual(reset, [])
        stamp = st['intimate']['attire']['沈知韫']['outfit_ctx']
        self.assertEqual(stamp['nature'], 'outer')
        self.assertEqual(stamp['text'], SUIT)
        # Hours later at home in the evening: reset to default, stamp removed.
        reset = save_store.reconcile_attire_outfit_context(st, root=ROOT, clock=_clock('21:00'))
        self.assertEqual(reset, ['沈知韫'])
        self.assertEqual(st['intimate']['attire']['沈知韫']['outfit'], 'default')
        self.assertNotIn('outfit_ctx', st['intimate']['attire']['沈知韫'])
        # An outfit changed by the story is re-stamped with the new text.
        st['intimate']['attire']['沈知韫']['outfit'] = ROBE
        save_store.reconcile_attire_outfit_context(st, root=ROOT, clock=_clock('21:30'))
        self.assertEqual(st['intimate']['attire']['沈知韫']['outfit_ctx']['nature'], 'home')

    def test_06_normalize_state_keeps_stamp_only_for_non_default_outfit(self):
        st = save_store.default_state()
        st['intimate']['attire']['沈知韫'] = _att(SUIT, 'outer', '15:00', '公司')
        norm = save_store.normalize_state(copy.deepcopy(st))
        self.assertEqual(norm['intimate']['attire']['沈知韫']['outfit_ctx']['loc'], '公司')
        st['intimate']['attire']['沈知韫']['outfit'] = 'default'
        norm2 = save_store.normalize_state(copy.deepcopy(st))
        self.assertNotIn('outfit_ctx', norm2['intimate']['attire']['沈知韫'])

    def test_07_brief_shows_home_set_instead_of_lapsed_suit(self):
        intl = save_store.default_intimate()
        intl['attire']['沈知韫'] = _att(SUIT, 'outer', '15:00', '公司')
        state = {
            'location': '徐家主宅', 'cast': ['沈知韫'],
            'presence': {'沈知韫': {'location': '徐家主宅', 'reason': '常住'}, '徐志北': {'location': '徐家主宅', 'reason': '停留'}},
            'panels': ['[沈知韫] 好感 50 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False'],
            'intimate': intl,
        }
        brief = sc.compile_state_qualitative_brief(state, '', root=ROOT, clock=_clock('21:00'))
        self.assertNotIn('穿搭=' + SUIT, brief)
        self.assertIn('今日常服', brief)
        # Afternoon (outer context): the story-set suit is still the truth.
        brief_pm = sc.compile_state_qualitative_brief(state, '', root=ROOT, clock=_clock('16:30'))
        self.assertIn('穿搭=' + SUIT, brief_pm)


if __name__ == '__main__':
    unittest.main()
