"""Synthetic, offline. Run all state changes in a disposable game outside the project."""
from 新档机制验收 import isolated, check_energy
from copy import deepcopy

X, Z, S, H = '徐念薇','沈知韫','苏婉青','徐志北'
HANG='完成了试挂'
VIEW='退到门口重新看画稿'
VERIFY='我确认这幅画的角度合适'
FEE='核对了报价附件，确认报价不含返程费'
ADOPT='把徐志北草稿里的返程费修改写入了会议决议'
AWARE='我知道你草稿里的返程费修改已经进入会议决议'
ASK='我愿意明天中午只和你吃饭'
EAT='如约和徐志北单独吃完了午饭'
SIGN='下次用掌心手势示意换支点'
LEAD='主动用掌心手势示意徐志北换支点'
WRITE='在小票上写下了三克'
SEEN='把写着三克的小票给徐志北看了，徐志北看清了字迹'

def lines(h, *texts):
    return [dict(kind='dialogue',speaker=h,text=t[1:]+'。') if t.startswith(':') else
            dict(kind='narration',speaker='',text=h+t+'。') for t in texts]

def routes(root,store,seed,submit,local,read):
    import save_store as ss
    import 存档清理器 as cleaner
    import interaction_runtime as ir
    import story_progression as sp
    for h,sid in [(X,'nianwei_rain_studio'),(Z,'zhiyun_boardroom_summon'),(S,'wanqing_pantry_caught')]:
        with store._locked():
            cleaner._reset_files(root,request_id='start-'+sid,scenario_id=sid)
        st=read()
        assert st['runtime']['prologue']['scenario_id']==sid and not any(st['mechanics']['visits'].values())
        def room(place,sub):
            st,ms,recent=ss.load_bundle(root)
            for who in (H,h):st['presence'][who].update(location=place,reason='临时相约')
            st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private',sub_location=sub)
            ss.save_bundle(root,st,ms,recent)
        def beat(key,day,time,*words,cat='A',text='这样行吗？'):
            group=lines(h,*words)
            if cat=='C':group.insert(0,dict(kind='narration',speaker='',text=text))
            submit('visit-'+key,cat=cat,text=text,msg=group[0]['text'],lines=group,clock=time,day=day,
                   scene=dict(privacy='locked_private',present_actors=[h]))
            st=read(); row=st['mechanics']['visits'][h]
            assert not st['mechanics']['secrets_unlocked']
            assert all(not v for k,v in st['mechanics']['visits'].items() if k!=h)
            print(key,day,time,list(row),[a['id'] for a in st['mechanics']['achievements']],flush=True)
            return row
        if h==X:
            room('工作室','校外私人画室')
            assert 'hung' in beat('hang',1,'20:40',HANG,':'+SIGN,':我喜欢手腕轻一点')
            assert 'verified' in beat('view',2,'17:20',VIEW,':'+VERIFY)
            assert 'led' in beat('lead',2,'17:21',LEAD)
            beat('pref',2,'17:22',':我喜欢手腕松一点')
            assert len(read()['mechanics']['achievements'])==1
            beat('adjust',2,'17:23',':我喜欢手腕慢一点',cat='C',text='我慢慢轻吻徐念薇的手腕。')
            expected=['outside_frame','remembered']
        elif h==Z:
            assert 'adopted' in beat('fee',1,'15:11',FEE,ADOPT,text='会前还有八分钟，我核对返程费。')
            assert not read()['mechanics']['achievements']
            assert 'aware' in beat('decision',1,'15:17',':'+AWARE)
            room('徐家主宅','书房')
            assert 'tired' in beat('seat',1,'19:00',':我站久了，想坐下')
            assert 'delegate' in beat('choose',1,'19:01',':我想靠近你，这次你来安排')
            room('公司','董事长办公室')
            assert 'consult' in beat('consult',2,'09:00',':我想找你商量下一份报价')
            expected=['draft_counts']
        else:
            room('徐家主宅','一楼偏厅')
            assert 'declined' in beat('lunch',6,'12:10',':我不想替你传话','把餐盘交给了徐志北，自己坐下休息了')
            assert 'invite' in beat('invite',6,'12:12',':'+ASK,WRITE,SEEN)
            room('市中心顶层公寓','餐厅')
            r=beat('meal',7,'12:35',EAT,':今天想自己来')
            assert 'attended' in r and 'seen' in r and 'care' not in r
            assert 'next' in beat('again',7,'12:37',':'+ASK)
            expected=['two_settings']
        if h==X:
            assert '慢一点' in read()['intimate']['body_feedback'][h]['hand']['preference']
        assert [r['id'] for r in read()['mechanics']['achievements']]==expected
        assert all(r['actor']==h for r in sp.growth_view(read())['records'])
        print(sid,'submit/reload/replay PASS')


def controls():
    import save_store as ss
    import story_progression as sp
    import injection_core as ic
    import interaction_runtime as ir
    for h in (X,Z,S):
        st=ss.default_state(); it=st['intimate']; zone=ss.HEROINE_SIGNATURE_ZONES[h]
        st['panels'][h]['好感']=85
        place='公司' if h==Z else '徐家主宅'
        def step(day,*words,room=None,interrupt='',stop=False,hidden=False):
            prev=deepcopy(st);rt=st['runtime'];rt['action_index']+=1;rt['clock']=dict(day=day,time='12:15')
            for k in (h,H):st['presence'][k]['location']=place
            present=[h] if room is None else room
            it.update(present_actors=present,room_confirmed=True,privacy='locked_private',sub_location='画室')
            msgs=lines(h,*words)
            if hidden:
                for m in msgs:m['kind']='thought'
            if interrupt:msgs.append(dict(kind='narration',speaker='',text='电话响了。'))
            if stop:msgs+=lines(h,':停一下')
            body=dict(input='这样行吗？',messages=msgs)
            facts=ic.action_facts(msgs,present,player_input=body['input'])
            cause=ic.interrupt_facts(it,present,msgs,facts)
            if interrupt:assert cause=='call'
            if stop:assert any(r['kind']=='stop' for r in facts)
            sp.settle_growth(st,prev,{},facts,body,dict(cost=dict(kind='action'),sleep=dict(kind='none'),present=present,interruption=cause),False)
            assert ss.normalize_state(st)['mechanics']['visits']==st['mechanics']['visits']
            return st['mechanics']['visits'][h]
        def options(level,control=-30,crowd=False):
            it['body_dev'][h][zone]=level;it['control'][h]=control
            tp=ir._compute_tension_from_bundle(ic,st,h,privacy='locked_private')
            opts=ic.relation_options(h,tp,affection=85,shame=30,depravity=0,passive=0,energy=90,privacy='locked_private',room=[h,'徐承邺'] if crowd else [h],mind=st['npc_mind'][h],mechanics=st['mechanics'],intimate=it,location=place,clock=st['runtime']['clock'])
            return {o['id'] for o in opts['options']}
        trigger={X:HANG,Z:FEE,S:':'+ASK}[h]
        assert not step(1,trigger,room=[])
        assert not step(1,trigger,hidden=True)
        assert not step(1,trigger,interrupt='call')
        assert not step(1,'如果'+trigger)
        if h==X:
            assert sp.schedule_target(h,'周日',720,{})[0]==place
            assert 'collected' not in step(1,'接过徐志北取回的稿袋')
            assert 'collected' in step(1,':请你取稿袋','接过徐志北取回的稿袋')
            step(1,HANG,VIEW,':'+VERIFY,':'+SIGN)
            assert 'signal' not in options(0) and 'signal' in options(100)
            assert 'led' not in step(1,LEAD,room=[h,Z])
            step(1,':我同意公开试挂时也用掌心手势')
            assert 'led' in step(1,LEAD,room=[h,Z])
            assert 'gesture' not in step(1,LEAD.replace('换支点','松手'))
            step(1,':'+SIGN)
            assert 'gesture' not in step(1,'收回了手',stop=True)
            assert 'verified' not in step(2,':'+VERIFY)
            assert 'see_again' in options(0)
            step(2,VIEW,':'+VERIFY,interrupt='call')
        elif h==Z:
            step(1,ADOPT,':'+AWARE);step(1,FEE,':'+AWARE,ADOPT,':我否决这项修改',':'+AWARE)
            place='徐家主宅';step(1,':我脚酸，想坐下')
            assert 'seat' in options(100) and 'pace' not in options(100)
            step(1,':我想靠近你，这次我来带')
            assert 'pace' not in options(0) and 'pace' in options(100)
            assert 'lead' not in options(100,-30) and 'lead' in options(100,30)
            assert 'closer' not in step(1,stop=True)
        else:
            assert 'seen' not in step(1,SEEN)
            step(1,WRITE);assert 'receipt' not in options(100)
            step(1,SEEN,'把餐盘交给了徐志北，自己坐下休息了')
            assert 'angle' not in options(0) and {'angle','receipt'}<=options(100)
            assert not {'angle','receipt'} & options(100,crowd=True)
            step(1,':'+ASK,EAT);assert 'invite' in step(1,':今天想自己来',stop=True)
            assert 'angle' not in options(100)
            step(2,EAT.replace('午饭','晚饭'))
            step(2,EAT,room=[h,Z]);assert 'meal' in options(0)
            assert 'invite' not in step(3,EAT)
            step(3,':'+ASK,':取消明天的私人饭约');step(4,EAT)
        assert not st['mechanics']['achievements']
        print(h,'low/high, negative, stop, call, room PASS',flush=True)


if __name__=='__main__':
    with isolated() as work:
        controls()
        check_energy(work,pace=True,callback=routes)
