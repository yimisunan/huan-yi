"""N06 本地专项。所有运行文件写到临时目录，模型输出用本地固定样本。"""
from pathlib import Path
from copy import deepcopy
from types import SimpleNamespace
import json
from 新档机制验收 import isolated


def run(root):
    import round_runtime as rr, story_progression as sp, interaction_runtime as ir, save_store as ss, injection_core as ic
    assert Path(ic.__file__).parent == root == Path.cwd()
    store=rr.RoundStore(root)
    svc=SimpleNamespace(store=store,root=root,_save_epoch=lambda:'epoch',start=lambda:None,_read=lambda:dict(jobs={}),_expire=lambda t:None)
    h='沈知韫'
    def save(st):
        ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False),ss.default_recent(),data_dict={})
    def read():return ss.load_bundle(root)[0]
    def tx(key,fn,**kw):
        req=dict(request_id=key,base_revision=rr._revision(store._files()),save_epoch='epoch',**kw)
        r=fn(svc,req)
        assert not r['replayed'] and fn(svc,req)['replayed']
        return r['receipt']
    st=ss.default_state()
    st['runtime'].update(phase='ready',clock=dict(day=1,time='12:05'))
    st['panels']['系统宿主'].update(积分=9000,商业嗅觉=100,魅力=100,体力=92)
    st['panels'][h].update(堕落=60,好感=80)
    st['mechanics']['depravity_unlocked_caps'][h]=100
    st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private',sub_location='书房')
    save(st)
    cat=sp.load_shop_catalog(root)['items']
    assert len(cat)==37
    rows={}
    for n,it in enumerate(cat,1):
        assert it['id']==f'SHOP-{n:03d}'
        r=tx('buy'+str(n),sp.redeem_shop_item,item_id=it['id'])
        assert r['price']==sp.effective_shop_price(it['price'],it['shelf'],charm_disc=ic.charm_tier_info(100)['shop_discount'],host_biz=100)[0],r
        item=next(i for i in read()['items']['active'] if i['id']==r['item_id'])
        assert item['catalog_id']==it['id'] and item['quantity']==it['pack_qty'] and item['system_effect']==it['system_effect']
        rows[n]=item
    print('C01 37 purchases and replay PASS',flush=True)
    for n in (1,3):
        assert sp.item_quote(root,store._files(),rows[n]['id'])['recovery']==8
    full=read();full['panels']['系统宿主']['体力']=100;save(full)
    for n in (1,3):
        try:sp.item_quote(root,store._files(),rows[n]['id'])
        except rr.RoundError:pass
        else:raise AssertionError(n)
    assert read()['items']==full['items']
    def lv(s):return ic.collect_passive_aura_detail(s,active_cast=[h])['levels'].get(h,0)
    for n in (2,4,5,6,7,8,11,12,*range(28,38)):
        x=deepcopy(full);it=rows[n];assert not lv(x)
        x['items']['delivered']=[dict(it,target=h,status='已交付')]
        assert not lv(x),n
        if 'wardrobe' not in it:assert not it['system_effect'];continue
        w=ic.add_owned_wardrobe_item(x,h,it);assert not lv(x)
        ic.equip_wardrobe_item(x,h,w['id']);assert lv(x)==(2 if n>=35 else 0 if n in (28,29) else 1),n
        assert set(it['wardrobe']['traits'])<=set(ic.collect_equipped_wardrobe_traits(x,h))
        ic.unequip_wardrobe_slot(x,h,it['wardrobe']['slot']);assert not lv(x),n
    x=deepcopy(full)
    for n in (11,35):
        w=ic.add_owned_wardrobe_item(x,h,rows[n]);ic.equip_wardrobe_item(x,h,w['id'])
    assert lv(x)==2
    ic.unequip_wardrobe_slot(x,h,'head_face');assert lv(x)==1
    assert not ss.infer_wardrobe_meta(dict(rows[2],name='黑丝眼罩'))
    print('C02 recovery, gifts and wardrobe PASS',flush=True)
    for n,channel in [(15,'video'),(16,'audio'),(19,'status'),(21,'video')]:
        item=rows[n];op=dict(code='deploy_item',item_id=item['id'],spot='书房')
        dev_id=ic.apply_interaction_operation(op)['item_id'];x=read();d=x['items']['deployed'][0]
        assert ss.device_channel(d)==channel and not ss.device_channel(dict(d,target=h))
        assert lv(x)==int(n==19)
        x['intimate']['sub_location']='客厅';assert not lv(x)
        inspect=dict(code='inspect_deployed',item_id=dev_id)
        view=ir._describe_operation_context(inspect,dict(location=d['location'],cast=[h]),x,'')
        assert not view['remote_cast']
        ic.apply_interaction_operation(inspect)
        ic.apply_interaction_operation(dict(code='retrieve_item',item_id=dev_id));assert not read()['items']['deployed']
    print('C03 deployment and recall PASS',flush=True)
    tx('rename',sp.rename_item,item_id=rows[9]['id'],new_name='覆水沙漏')
    assert next(i for i in read()['items']['active'] if i['id']==rows[9]['id'])['catalog_id']=='SHOP-009'
    tx('discard',sp.discard_item,item_id=rows[9]['id'])
    assert not any(i['id']==rows[9]['id'] for i in read()['items']['active'])
    st=read();st['tasks']['pending_items']=['TASK-001 | 奖励手册 |完成回合1'];save(st)
    prize=tx('claim',sp.claim_task_reward)
    assert prize['item_name'] and not read()['tasks']['pending_items']
    assert not next(i for i in read()['items']['active'] if i['id']==prize['item_id'])['system_effect']
    print('C04 rename discard task PASS',flush=True)
    checks(ss,ic,sp,rows,h)


def checks(ss,ic,sp,rows,h):
    for n in (9,10,13,14,17,18,20,22,23,24,25,26,27):
        it=rows[n];pb=sp.parse_buff_effect_v3(it['system_effect']);assert pb['effect_id']!='inactive'
        target='室内' if n==24 else h
        op=dict(item_id=it['id'],target=target)
        def use(text):return sp._target_item_result(ic,op,it,[dict(kind='narration',text=text)],[h],[])
        assert use(h+'拿着'+it['name'])['result']=='unconfirmed',n
        yes=use(h+'启动了'+it['name'])
        assert (yes is None if n==24 else yes['result']=='applied'),(n,yes)
        if n in (14,27):assert pb['effect_id']=='rephrase'
    st=ss.default_state();clock=lambda t:dict(day=1,time=t)
    def put(domain='sensual',level=1,turns=4,scope='actor',**kw):
        b=dict(name='同名',domain=domain,tier='L'+str(level),turns=turns,**kw)
        return ic.upsert_state_buff(st,scope,h,b,clock=clock('08:00'))
    def actors():return st['buffs']['actors'][h]
    put(washable=True);put(level=3,turns=1)
    assert ic._sensual_buff_level(actors())==3
    for tm,expected,carry in [('08:44',3,44),('08:45',1,0),('09:42',1,12)]:
        ic.tick_state_buffs(st,new_clock=clock(tm));assert ic._sensual_buff_level(actors())==expected and actors()[0].get('carry_minutes',0)==carry
    ic.apply_wash_buff_decay(st,[h]);assert not actors()
    put('stealth',scope='zone',location='宅',sub_location='书房');put('stealth',2);put('mental',scope='host')
    def flags(room):return ic.collect_stealth_buff_flags(st,location='宅',sub_location=room,active_cast=[h])
    assert flags('书房')['zone_silence'] and not flags('客厅')['zone_silence'] and flags('客厅')['blindspot_levels']=={h:2}
    put('medical',decay_mode='overnight_decay');put('mental',scope='actor')
    mind=deepcopy(st['npc_mind']);assert sp.apply_impression_rewrite(st,h) and st['npc_mind']==mind
    assert ic.collect_domain_buff_bonuses(st,active_cast=[h])['medical_targets']=={h}
    ic.tick_state_buffs(st,overnight=True);assert len(actors())==1 and actors()[0]['turns']==2 and not st['buffs']['host'] and not st['buffs']['zones']
    put('proxy',scope='host');notes=[]
    for k,t in enumerate(('我委托助理取材料','助理接单','助理送回材料','我核验材料无误')):
        assert sp._advance_item_choices(st,[h],t,[dict(kind='narration',text=t)],notes)==(k==3)
    print('C05 target, coverage, clocks, wash, mental and proxy PASS',flush=True)
    for tier,text,expected in [(2,'电话响了。',25),(3,'电话响了。',40),(3,'有人进来。',25),(3,'电话响了。到此为止。',25)]:
        st=ss.default_state();st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private',scene_active=True,session_beats=1,session_participants=[h]);st['panels'][h].update(高潮=25,体力=85)
        r=ic.advance_intimate_state(st,{},active_cast=[h],prose_text=text,prior_panels={h:{'高潮':40}},beat_levels={h:tier})
        assert st['panels'][h]['高潮']==expected,(tier,text,r['pace'],r['retained'])
        if expected==40:
            st=ss.normalize_state(st);assert st['intimate']['retention_used']==[h]
            st['intimate'].update(scene_active=True,session_participants=[h]);st['panels'][h]['高潮']=25
            assert not ic.advance_intimate_state(st,{},active_cast=[h],prose_text=text,prior_panels={h:{'高潮':40}},beat_levels={h:tier})['retained']
    spec=dict(name='随行护腕',grade='T2',category='daily',price=25,desc='日常工作时佩戴的柔软护腕，提供安静休息时的护理。',usage_mode='reusable_tool',system_effect='buff:舒缓:4:L3:medical:actor:休息时缓解疲劳')
    raw=json.dumps(dict(items=[spec],custom_items=[spec]),ensure_ascii=False)
    assert sp.validate_dynamic_shop_items(raw,[],1)['items']
    assert sp._validate_custom_shop_forge_output(raw,max_grade='T4',preferred_shelf='abyss',all_catalog_by_id={},existing_names_set=set(),um=dict(host_biz=100,host_charm=100,max_depravity=60,heroine_affs={}),charm_disc=.85)['items']
    fused=sp._validate_ai_fusion_result(json.dumps(spec,ensure_ascii=False),base_it=rows[2],mat_it=rows[4],base_is_dev=False,base_eff='',min_rank=1,max_rank=2)
    assert sp.parse_buff_effect_v3(fused['system_effect'])['tier']=='L2'
    st=ss.default_state();law=dict(id='ITEM-001',name='试作',system_effect='host_cap:stamina:10:增加容量');st['items']['active']=[law]
    assert ss.compute_host_stamina_profile(st)['stamina_max']==110
    law['remaining_turns']=0;assert ss.compute_host_stamina_profile(st)['stamina_max']==100
    print('C06 interruption 40→25 / 40→40, forge, fusion and expiry PASS',flush=True)


def compare(root,store,seed,submit,local,read):
    import save_store as ss
    seed(clock=None);submit('begin06','BEGIN','SYSTEM','继续当前剧情')
    for level in (0,2,3):
        st=seed(sta=100,laws=False);h='徐念薇'
        for name in ('徐志北',h):st['presence'][name].update(location='工作室',reason='看画')
        st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private',scene_active=True,session_beats=1,session_participants=[h])
        st['panels'][h].update(欲望=60,高潮=40,体力=85)
        if level:st['buffs']['actors'][h]=[dict(name='测试',domain='sensual',tier='L'+str(level),turns=1)]
        ss.save_bundle(root,st,ss.load_bundle(root)[1])
        r=submit('break'+str(level),text='听听动静',msg='手机响了。',clock='12:10')
        x=read();p=x['panels'][h]
        print('C07',level,p['高潮'],p['欲望'],x['panels']['系统宿主']['体力'],x['runtime']['clock'],r['intimate_meta']['retained'])
        assert p['高潮']==(40 if level==3 else 25) and p['欲望']==55 and not x['buffs']['actors'][h]
        assert x['runtime']['clock']['time']=='12:10' and x['panels']['系统宿主']['体力']<100


    print('C07 studio clocks and final-turn retention PASS')


if __name__=='__main__':
    from 新档机制验收 import check_energy
    with isolated() as root:
        run(root)
        check_energy(root,pace=True,callback=compare)
