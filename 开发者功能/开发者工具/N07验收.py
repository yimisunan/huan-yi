"""Run with python3 -B. All writable state belongs to the disposable test game."""
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from 新档机制验收 import isolated, ROOT


def run(root):
    import save_store as ss
    import round_runtime as rr
    import interaction_runtime as ir
    import story_progression as sp
    import story_compiler as sc
    import story_service
    from flask import Flask, Response
    from werkzeug.test import Client
    ic = rr._engine(root,root)
    store = rr.RoundStore(root)
    h,x,u,host = '沈知韫','徐念薇','苏婉青','徐志北'
    tag = ic._event_tag
    pair = [tag('SHAME_06'),tag('SHAME_07')]
    def save(st):
        ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False),ss.default_recent(),data_dict={})
    def msg(t):
        return dict(kind='narration',text=t,speaker='')
    for who,offset in [(h,0),(x,6),(u,3)]:
        days=[]
        for day in range(1,12):
            info=ic.physiology_cycle_info(day)[who]
            pos=(offset+day)%10
            assert info==ic.determine_cycle_detail(who,day) and info['pos']==pos
            assert info['phase']==ic.determine_cycle_phase(who,day)==('安全期' if pos<2 else '危险期' if 6<=pos<=7 else '常规期')
            days.append(info['hormone_phase'])
        assert len(set(days))==4 and days[0]==days[10]
        print(who, ' '.join(v[:2] for v in days))
    assert len({ic.cycle_recovery(w,'卵泡清醒期',32) for w in ss.HEROINES})==3
    assert ic.cycle_recovery(h,'卵泡清醒期',90)==0
    for n,last in ((2,54),(3,58)):
        assert [ic.fluid_lock_floor_for_turns(t,n) for t in (24,17,16,9,8,1,0)]==[78,78,66,66,last,last,0]
    st=ss.default_state()
    st['panels'][h].update(欲望=40,内射=2)
    lock=dict(name='改名后的效果',effect_id='fluid_lock',domain='physiology',turns=5)
    other=dict(name='持续_体液锁定',domain='physiology',turns=22)
    save(st)
    def beat(buffs,active=True,grace=False,cool=False):
        notes=[]
        with patch.object(ic,'_compute_orgasm_mult',wraps=ic._compute_orgasm_mult) as mult:
            out=ic.process_desire_stamina_system({h:[tag('DS_14')] if active else []},ic.MEMORY_FILE,
                active_cast=[h],restart_targets={h} if active else set(),actor_buffs_map={h:buffs},allow_natural_cooling=cool,
                afterglow_map={h:dict(turns=2,fluid_relief_grace=grace)},calc_notes_out=notes)[h]
            return out['欲望'],mult.call_args.args[0] if mult.called else None,str(notes)
    assert beat([lock],False)[:2]==(40,None) and beat([lock],False,cool=True)[0]==35
    assert beat([other])[1]==beat([lock],grace=True)[1]==40
    a,b,c=beat([lock,other]);assert (a,b)==(40,54) and '临时差额 +14' in c,(a,b,c)
    st['panels'][h]['欲望']=100;save(st)
    assert '临时差额 +0' in beat([lock])[2]
    st['buffs']['actors'][h]=[other,lock]
    ic.apply_wash_buff_decay(st,[h]);assert [b['turns'] for b in st['buffs']['actors'][h]]==[22,4]
    assert st['panels'][h]['欲望']==100
    ic.tick_state_buffs(st,overnight=True);assert not any(map(ss.is_fluid_lock,st['buffs']['actors'][h]))
    for _ in range(2):
        ic.tick_state_buffs(st,shame_events={h:pair});assert [b['turns'] for b in st['buffs']['actors'][h] if ss.is_fluid_lock(b)]==[24]
    print('锁、余温、洗浴、到期、刷新 PASS')
    for day,chance in [(1,3),(2,10),(6,20)]:
        for roll in (chance,chance+1):
            st=ss.default_state();st['panels'][h].update(堕落=99,高潮=100)
            with patch.object(ic,'pregnancy_roll',return_value=roll) as rng:
                for _ in range(2):
                    ic.process_pregnancy_rng({h:pair+[tag('SHAME_18')]},state=st,current_day=day,event_round=7,measures={h:[True,False]})
                assert rng.call_count==1 and st['panels'][h]['内射']==2
                assert st['mechanics']['pregnancy_latent_until'][h]==(day+2 if roll==chance else 0)
    seed=st['mechanics']['physiology_seed'];assert ic.pregnancy_roll(seed,h,3,0)==ic.pregnancy_roll(seed,h,3,0)
    for text,expected in [('徐志北对沈知韫内射',False),('徐志北全程戴套对沈知韫内射',True),('徐志北没有对沈知韫内射',None),('徐志北对沈知韫外射',None)]:
        facts=ic.action_facts([msg(text)],[h]);proof=ic.release_measures(facts)
        assert proof==({h:[expected]} if expected is not None else {}),(text,facts,proof)
        assert bool(sp._admit_tags(ic,pair,h,text,facts,'C',True))==(expected is not None)
    print('机会档、固定骰、措施、去重 PASS')
    for who in (h,x,u):
        st=ss.default_state();save(st)
        with patch.object(ic,'pregnancy_roll',return_value=1) as rng:
            for turn in (1,1,2):
                ic.apply_story_events(dict(shame_events={who:pair+[tag('SHAME_10')]}),None,1,current_day=turn,
                    action_index=turn,active_cast=[who],release_proofs={who:[False]},defer_task=True)
            assert rng.call_count==1
        st=ss.load_bundle(root)[0];assert st['panels'][who]['内射']==2 and st['mechanics']['pregnancy_latent_until'][who]==3
        def follow(day,turn,text='',cast=()):
            st['runtime']['clock']=dict(day=day,time='12:05')
            ic.advance_physiology(st,day,turn,[msg(text)],[who,*cast]);save(st)
            st.update(ss.load_bundle(root)[0])
        def status(person):return ss.physiology_status(st,who,person)
        def world():return ir.view(store)
        before=deepcopy(st);follow(2,3,who+'完成了验孕。'+who+'看完了验孕报告。')
        assert status(who)=='none'
        follow(3,4);assert before['panels']==st['panels'] and status(host)=='none'
        assert '潜伏' not in str(sp.collect_state_deltas(before,st))
        v=world();assert v['physiology'][who]['pregnancy_stage']=='none'
        assert all(k not in str(v) for k in ('physiology_history','physiology_seed','latent','pregnancy_latent_until'))
        follow(3,5,host+'发现'+who+'经期推迟了。');assert status(host)=='observed'
        follow(3,6,who+'完成了验孕。');assert status(who)=='none'
        follow(3,7,who+'看完了验孕报告。');assert status(who)=='confirmed' and status(host)=='observed'
        other=next(a for a in ss.HEROINES if a!=who)
        follow(4,8,who+'告诉了'+host+'自己怀孕了。',[other]);assert status(host)=='confirmed' and status(other)=='none'
        v=world();ir.project_physiology(v,st,[who,other]);assert v['physiology'][who]['pregnancy_stage']=='none' and '怀孕 True' not in str(v['panels'])
        follow(4,9,who+'告诉了'+other+'自己怀孕了。',[other]);assert status(other)=='confirmed'
        v=world();ir.project_physiology(v,st,[who,other]);assert v['physiology'][who]['pregnancy_stage']=='confirmed'
    data=ir.physiology_timelines(st);print('玩家机制时间轴',data['mechanics']);print('逐人知情时间轴',data['knowledge'])
    app=Flask('test');app.testing=True;story_service.register_story_routes(app,root)
    assert Client(app,Response).get('/api/story/physiology').get_json()==data
    print('跨日重载、换人、时间轴 PASS')
    v=world();v['cast']=[h];ir.project_physiology(v,st,[h])
    projection=dict(text='');runtime=st['runtime']
    for mode in ('single_prefix_v2','dual_stream_v2'):
        out=sc.build_user_delta(root,v,projection,[],[],'喝茶',{},None,None,{},runtime,'',mode=mode)
        assert all(k not in out for k in ('physiology_history','physiology_seed','pregnancy_latent','早孕潜伏','潜伏着床'))
    spec=sc.build_settlement_spec(root,v,projection,'喝茶',{},None,None,{},runtime,'',{},{},{})
    assert all(k not in str(spec) for k in ('physiology_history','physiology_seed','pregnancy_latent','早孕潜伏','潜伏着床'))
    print('双协议与后台结算 PASS')


def transaction(root,store,seed,submit,local,read):
    import save_store as ss
    import round_runtime as rr
    ic=rr._engine(root,root)
    h='徐念薇'
    seed(clock=None);submit('life-start','BEGIN','SYSTEM','继续当前剧情')
    st=seed(sta=100,laws=False)
    for name in ('徐志北',h):st['presence'][name].update(location='工作室',reason='看画')
    st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private',scene_active=True,session_beats=1,session_participants=[h])
    st['panels'][h].update(欲望=60,高潮=40,体力=85)
    ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False))
    text='徐志北全程戴套对徐念薇内射'
    event=dict(group='shame_events',target=h,tags=[ic._event_tag('SHAME_06')],evidence=text)
    submit('life-act',cat='C',text='维持节奏',msg=text+'。',events=[event],scene=dict(present_actors=[h],intimate_active=True))
    st=read();rows=st['mechanics']['physiology_history'][h]
    assert len(rows)==1 and rows[0]['protected'] and rows[0]['roll']==0 and st['panels'][h]['内射']==1,rows
    assert [b['turns'] for b in st['buffs']['actors'][h] if ss.is_fluid_lock(b)]==[24],st['buffs']
    print('full action + protected event + reload + replay PASS')


if __name__=='__main__':
    with isolated() as work:
        (work/'txt文件/知识库').mkdir()
        kb=Path('txt文件/知识库/系统标签类.json')
        (work/kb).write_bytes((ROOT/kb).read_bytes());json.loads((work/kb).read_text())
        run(work)
        from 新档机制验收 import check_energy
        check_energy(work,pace=True,callback=transaction)
