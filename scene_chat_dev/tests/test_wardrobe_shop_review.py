"""Disposable-save checks for wardrobe identity, evidence and transaction recovery."""
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store as saves
import story_progression as sp
import story_service as ss

ROOT = Path(__file__).resolve().parents[2]
CAT = {x['id']: x for x in sp.load_shop_catalog(ROOT)['items']}


class WardrobeReview(unittest.TestCase):
    def test_speaker_intention_and_subject(self):
        def result(line):
            return sp._gift_outcome({'recipient': '苏婉青', 'item_id': 'ITEM-001'}, {}, {},
                [{'kind':'narration', 'text':line}], item_name='真丝睡裙')['result']
        for sentence in ('苏婉青想换上睡裙', '苏婉青看着沈知韫换上睡裙', '苏婉青上次换上了睡裙',
                         '苏婉青准备换上那条睡裙', '苏婉青换上了另一条睡裙', '苏婉青没有换上睡裙'):
            self.assertNotEqual(result(sentence), 'worn', sentence)
        self.assertEqual(result('苏婉青脱下外套，换上了睡裙'), 'worn')
        self.assertEqual(result('苏婉青把睡裙换上了，又脱下它'), 'accepted')

    def test_private_room_and_one_time_rewear(self):
        st = saves.default_state()
        who = '苏婉青'
        for h in (who, '徐志北'):
            st['presence'][h] = {'location':'徐家主宅'}
        obj = ic.add_owned_wardrobe_item(st, who, CAT['SHOP-012'])
        obj['worn_count'] = 1
        info = st['intimate']
        info.update(privacy='locked_private', room_confirmed=True, present_actors=[who])
        def allowed():
            return ic.evaluate_wardrobe_direct_equip_context(st, who, obj, root=ROOT)['direct_allowed']
        self.assertFalse(allowed())
        info['daily_outfit'][who]['pending_wear'] = {'item_id':obj['id']}
        self.assertEqual(ic.build_heroine_wardrobe_cue(st, who, root=ROOT)['kind'], 'pending_wear')
        obj['followup'] = {'arrangement':{'quote':'下次独处我再穿这件', 'context':'private',
                                        'known_by':[who, '徐志北'], 'explicit_rewear':True}}
        for confirmed, people in ((False,[who]), (True,[]), (True,[who,'徐念薇'])):
            info.update(room_confirmed=confirmed, present_actors=people)
            self.assertFalse(allowed())
        info['present_actors'] = [who]
        self.assertTrue(allowed())
        ic.equip_wardrobe_item(st, who, obj['id'])
        ic.equip_wardrobe_item(st, who, obj['id'])
        self.assertEqual(obj['worn_count'], 2)
        ic.unequip_wardrobe_item_by_id(st, who, obj['id'])
        self.assertFalse(allowed())
        self.assertIsNone(info['daily_outfit'][who]['pending_wear'])

    def test_unknown_preference_and_negative_contact(self):
        st = saves.default_state()
        who = '沈知韫'
        item = ic.add_owned_wardrobe_item(st, who, CAT['SHOP-011'])
        ic.equip_wardrobe_item(st, who, item['id'])
        st['intimate'].update(privacy='locked_private', room_confirmed=True, present_actors=[who])
        item['followup'] = {'preference':{'quote':'这句话未对主角说', 'known_by':[who]}}
        self.assertIsNone(ic.build_heroine_wardrobe_cue(st, who, root=ROOT))
        self.assertNotIn('这句话', ic.build_zone2_wardrobe_followup(st, [who], text='那双丝袜'))
        ic.settle_wardrobe_followups(st, saves.default_memory_store(), present_actors=[who],
            messages=[{'kind':'action','speaker':who,'text':'指尖没有碰到脚踝上的丝袜。'}])
        self.assertFalse(item.get('followup',{}).get('reveal',{}).get('touch_occurred'))
        self.assertFalse(ic.detect_collar_leash_tether(who,text='徐念薇扣上牵引带'))
        self.assertFalse(ic.detect_collar_leash_tether(who,text='她想扣上牵引带'))

    def test_disclosure_requires_affirmative_sentence(self):
        who = '沈知韫'
        st = saves.default_state()
        item = ic.add_owned_wardrobe_item(st, who, CAT['SHOP-011'])
        ic.equip_wardrobe_item(st, who, item['id'])
        def say(q):
            return ic.settle_wardrobe_followups(st, saves.default_memory_store(), present_actors=[who],
                messages=[{'kind':'dialogue','speaker':who,'text':q}], player_input='是那双丝袜吗')
        for q in ('不是你送我的那双丝袜。','你以为就是你送的那双丝袜？','我没穿你送我的那双丝袜。',
                  '散会后把预算表给我。','上次穿的是你送的那双。','猜了一下午？','就是那双鞋。'):
            self.assertFalse(say(q).get('anchors'), q)
            self.assertFalse(item.get('followup'), q)
        self.assertTrue(say('猜了一下午？就是你送的那双。').get('anchors'))
        self.assertTrue(item['followup']['reveal']['source_revealed'])

    def test_departure_expires_tonight_but_preserves_future_plan(self):
        who = '苏婉青'
        st = saves.default_state()
        item = ic.add_owned_wardrobe_item(st, who, CAT['SHOP-012'])
        for quote, expire in [('等人都走了我叫你。', True), ('下次独处我再穿这件。',False)]:
            ic.settle_wardrobe_followups(st, saves.default_memory_store(), present_actors=[who],
                messages=[{'kind':'dialogue','speaker':who,'text':quote}], player_input='提起睡裙')
            ic.settle_wardrobe_followups(st, saves.default_memory_store(), present_actors=[], messages=[], moved=True)
            self.assertEqual(item['followup']['arrangement']['interrupted'], expire)

    def test_followup_scope_and_budget(self):
        who = '徐念薇'
        st = saves.default_state()
        for name in (who, '徐志北'):
            st['presence'][name] = {'location':'工作室'}
        st['intimate'].update(privacy='locked_private',room_confirmed=True,present_actors=[who])
        item = ic.add_owned_wardrobe_item(st, who, CAT['SHOP-029'])
        known = [who, '徐志北']
        item['followup'] = {'preference':{'quote':'腕口太长' * 12,'known_by':known},
                            'arrangement':{'quote':'下次在画室我戴这副' * 8,'known_by':known},
                            'temp_hold':{'part':'右手手套'}}
        self.assertEqual(ic.build_zone2_wardrobe_followup(st, [who], text='看画稿里的右手比例'), '')
        related = ic.build_zone2_wardrobe_followup(st, [who], text='问她手套的腕口')
        self.assertIn('原件仍在衣橱', related)
        self.assertLessEqual(len(related), 120)
        self.assertEqual(related.count('「'), 1)

    def test_same_name_migration_and_retirement(self):
        st = saves.default_state()
        who = '徐念薇'
        st['items']['delivered'] = [saves.normalize_item_dict(dict(CAT['SHOP-029'], id=f'ITEM-{i:03d}',
            target=who, status='已交付', catalog_id='SHOP-029')) for i in (1, 2)]
        st = saves.normalize_state(saves.normalize_state(st))
        owned = st['intimate']['wardrobe'][who]['owned']
        self.assertEqual([x['source_item_id'] for x in owned], ['ITEM-001','ITEM-002'])
        ic.remove_owned_wardrobe_item(st, who, owned[0]['id'])
        recovered = saves.normalize_state(st)['intimate']['wardrobe'][who]['owned']
        self.assertEqual([x['source_item_id'] for x in recovered], ['ITEM-002'])


class TransactionReview(unittest.TestCase):
    def setUp(self):
        self.root = make_isolated_workspace()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        st, ly, _ = saves.load_bundle(self.root)
        st['panels']['系统宿主'].update(积分=100, 魅力=70, 商业嗅觉=0)
        st['presence']['徐念薇'] = dict(st['presence']['徐志北'])
        saves.save_bundle(self.root, st, ly)
        self.reload()

    def reload(self):
        self.svc = ss.StoryService(self.root)
        self.svc.start()
        self.store = self.svc.store

    def body(self, key, **params):
        return dict(request_id=key, base_revision=rr._revision(self.store._files()),
                    save_epoch=self.svc._save_epoch(), **params)

    def purchase(self, key):
        return sp.redeem_shop_item(self.svc, self.body(key, item_id='SHOP-029', expected_price=16))

    def test_interruption_purchase_and_undo(self):
        initial = self.store._files()
        def interrupt(values):
            self.assertIn(rr.SHOP_UNDO, values)
            publish({k:v for k,v in values.items() if k != 'data.json'})
            raise KeyboardInterrupt('simulated process loss')
        publish = self.store._publish
        with patch.object(self.store, '_publish', side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            self.purchase('buy-fault')
        self.reload()
        self.assertEqual(self.store._files(), initial)
        self.assertFalse(sp.get_shop_undo_status(self.svc)['available'])
        self.purchase('buy-ok')
        paid = self.store._files()
        publish = self.store._publish
        args = self.body('undo-fault', purchase_request_id='buy-ok')
        with patch.object(self.store, '_publish', side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            sp.undo_last_shop_purchase(self.svc, args)
        self.reload()
        self.assertEqual(self.store._files(), paid)
        self.assertEqual(sp.get_shop_undo_status(self.svc)['purchase_request_id'], 'buy-ok')
        sp.undo_last_shop_purchase(self.svc, args)
        self.assertTrue(sp.undo_last_shop_purchase(self.svc, args)['replayed'])
        self.assertEqual(saves.load_bundle(self.root)[0]['panels']['系统宿主']['积分'], 100)

    def test_wrong_target_corrupt_snapshot_old_epoch(self):
        args = self.body('order', item_id='SHOP-029', expected_price=16)
        sp.redeem_shop_item(self.svc, args)
        paid = self.store._files()
        with patch.object(self.svc, '_save_epoch', return_value='new'), self.assertRaises(rr.ConflictError):
            sp.redeem_shop_item(self.svc, args)
        with self.assertRaises(rr.ConflictError):
            sp.undo_last_shop_purchase(self.svc, self.body('wrong',purchase_request_id='other'))
        path = self.root / rr.SHOP_UNDO
        rec = json.loads(path.read_bytes())
        path.write_bytes(rr._json(dict(rec, price_paid=999)))
        self.assertFalse(sp.get_shop_undo_status(self.svc)['available'])
        del rec['pre_files_b64'][rr.FILES[2]]
        path.write_bytes(rr._json(rec))
        self.assertFalse(sp.get_shop_undo_status(self.svc)['available'])
        with self.assertRaises(rr.RoundError):
            sp.undo_last_shop_purchase(self.svc, self.body('damaged'))
        self.assertEqual(self.store._files(), paid)

    def test_overflow_list_and_dismiss(self):
        st, ly, _ = saves.load_bundle(self.root)
        sample = dict(name='手帕',shelf='concierge',grade='T1',category='daily',usage_mode='gift',price=12,
                      desc='浅灰亚麻手帕，边角绣着一枝松针。',giftable=True)
        st['shop']['dynamic_catalog'] = [saves.normalize_dynamic_shop_item(dict(sample, id=f'DYN-{i:03d}',name=f'旧手帕{i}')) for i in range(1,31)]
        for color in ('灰','蓝'):
            sp.apply_scene_shop_adds(st, self.root, [dict(sample, name=color+'松针手帕')])
        saves.save_bundle(self.root,st,ly)
        self.assertEqual(len(self.svc.shop_view()['pending_proposals']), 2)
        body = self.body('propose', index=0, decision='list', name='灰松针手帕')
        with self.assertRaises(rr.ConflictError):
            sp.decide_shop_proposal(self.svc,body)
        body['confirmed_eviction_ids'] = ['DYN-001']
        result = sp.decide_shop_proposal(self.svc,body)
        self.assertEqual(result['receipt']['evicted'],['旧手帕1'])
        self.assertTrue(sp.decide_shop_proposal(self.svc,body)['replayed'])
        sp.decide_shop_proposal(self.svc,self.body('dismiss',index=0,decision='dismiss',name='蓝松针手帕'))
        view = self.svc.shop_view()
        self.assertEqual((view['points'],view['dynamic_count'],view['pending_proposals']), (100,30,[]))
        self.assertEqual(view['items'][-1]['name'],'灰松针手帕')

    def test_legacy_overflow_and_full_proposal_queue(self):
        st, ly, _ = saves.load_bundle(self.root)
        sample = dict(name='手帕', shelf='concierge', grade='T1', category='daily', usage_mode='gift',
                      price=12, desc='浅灰亚麻手帕，边角绣着一枝松针。', giftable=True)
        shelf = [saves.normalize_dynamic_shop_item(dict(sample, id=f'DYN-{i:03d}', name=f'原款{i}'))
                 for i in range(1, 32)]
        st['shop']['dynamic_catalog'] = shelf
        for i in range(13):
            result = sp.apply_scene_shop_adds(st, self.root, [dict(sample, name=f'松针手帕{i}')])
        self.assertIn('本次未保存', str(result['rejected']))
        self.assertFalse(result['pending_proposals'])
        saves.save_bundle(self.root, st, ly)
        view = self.svc.shop_view()
        self.assertEqual(view['dynamic_count'], 31)
        self.assertEqual(view['pending_proposals'][0]['name'], '松针手帕0')
        ids = [row['id'] for row in view['next_eviction']]
        self.assertEqual(ids, ['DYN-001', 'DYN-002'])
        args = self.body('legacy-list', index=0, decision='list', name='松针手帕0', confirmed_eviction_ids=ids[:1])
        with self.assertRaises(rr.ConflictError):
            sp.decide_shop_proposal(self.svc, args)
        args['confirmed_eviction_ids'] = ids
        self.assertEqual(sp.decide_shop_proposal(self.svc, args)['receipt']['evicted'], ['原款1', '原款2'])
        self.assertEqual(self.svc.shop_view()['dynamic_count'], 30)

    def test_stack_uses_two_slots(self):
        self.purchase('glove1')
        self.purchase('glove2')
        st, ly, _ = saves.load_bundle(self.root)
        it = st['items']['active'][0]
        op = dict(code='transfer_item',item_id=it['id'],quantity=2,recipient='徐念薇')
        for i in range(47):
            ic.add_owned_wardrobe_item(st,'徐念薇',dict(CAT['SHOP-029'],id=f'LEG-{i}'))
        saves.save_bundle(self.root, st, ly)
        with self.assertRaisesRegex(rr.RoundError,'空位不足'):
            ir.operation(self.root, self.store._files(), op, explicit=True)
        engine = rr._engine(self.root,self.root)
        self.assertTrue(engine.apply_interaction_operation(op)['wardrobe_full'])
        self.assertEqual(saves.load_bundle(self.root)[0]['items']['active'][0]['quantity'], 2)
        st['intimate']['wardrobe']['徐念薇']['owned'].pop()
        saves.save_bundle(self.root, st, ly)
        engine.apply_interaction_operation(op)
        final = saves.load_bundle(self.root)[0]
        self.assertEqual(len(final['intimate']['wardrobe']['徐念薇']['owned']), 48)
        self.assertEqual(len({x['id'] for x in final['items']['delivered']}), 2)
        self.assertFalse(final['items']['active'])
