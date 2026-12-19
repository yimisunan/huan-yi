"""Synthetic body progression, preference retraction and grounded cue replay."""
from 新档机制验收 import isolated


def check(root):
    import injection_core as ic
    import save_store as ss
    import story_progression as sp
    import round_runtime as rr
    import interaction_runtime as ir
    host = '徐志北'
    parts = dict(oral='嘴唇', hand='手腕', chest='胸口', foot='脚踝', core='深处')
    def say(h,text,kind='dialogue'):
        return dict(kind=kind,speaker=h,text=text)
    def step(st,h,text,events=None):
        return ic.advance_intimate_state(st,events or {},active_cast=[h],category='C',prose_text=text)
    def learn(st,h,z,lv=0,gate=True):
        return ic.body_learning(st['intimate'],h,lv,gate)[z]
    def feedback(st,ms,h,text,turn=1,kind='dialogue'):
        return ic.record_body_feedback(st,ms,[say(h,text,kind)],[],[h],turn,turn)
    methods=set()
    for h in ss.HEROINES:
        for z,part in parts.items():
            good = f'我轻吻{h}的{part}。' if z!='core' else f'我轻抚{h}的阴蒂。'
            st=ss.default_state()
            assert not step(st,h,f'我检查{h}的{part}。')['body_credits']
            assert not step(st,h,f'我没有碰{h}的{part}。')['body_credits']
            ms=ss.default_memory_store(prologue_active=False)
            ms=feedback(st,ms,h,f'我喜欢{part}轻一点。',kind='thought')
            assert not ms['anchors']
            ms=feedback(st,ms,h,f'我喜欢{part}轻一点。')
            ms=feedback(st,ms,h,f'我喜欢{part}慢一点。',2)
            assert len(ms['anchors'])==1 and set(ms['anchors'][0]['known_by'])=={host,h},ms
            assert not learn(st,h,z)['history'] and len(learn(st,h,z,1)['history'])==2
            assert 'snippet' not in learn(st,h,z,2) and '沿用' in learn(st,h,z,3)['label']
            for i,n in enumerate([20,50,80,100],1):
                dev=st['intimate']['body_dev'][h]
                dev[z]=n-1
                prev=learn(st,h,z)
                meta=step(st,h,good)
                assert len(meta['body_credits'])==1,(h,z,good,meta)
                row=meta['body_credits'][0]
                assert row['zone']==z and row['nominal']==(5 if z==ss.HEROINE_SIGNATURE_ZONES[h] else 4) and row['effective']==min(row['nominal'],101-n),row
                assert meta['economy_bonus']['pts']==[6,10,15,0][i-1],meta
                dev[z]=n
                now=learn(st,h,z)
                assert now!=prev and len(now['history'])==min(2,i) and 'snippet' in now,(h,z,n,prev,now)
                assert 'snippet' not in learn(st,h,z,4,False)
                dev[z]=n-1
                assert not step(st,h,good)['economy_bonus']['pts']
            assert ic.body_dev_level(100)==3 and '改法' in learn(st,h,z)['label']
            methods.add(ic._BODY_METHODS[h][z])
            ms=ss.record_memory_turn(ms,day=3,day_crossed=True)
            ss.save_bundle(root,st,ms,ss.default_recent())
            st,ms,_=ss.load_bundle(root)
            assert '改法' in learn(st,h,z)['label']
            ms=feedback(st,ms,h,f'我不喜欢{part}这样了。',4)
            assert not ms['anchors'] and 'snippet' not in learn(ss.normalize_state(st),h,z,4)
            assert st['intimate']['body_dev'][h][z]==100
            print(h,z,'19/20 49/50 79/80 99/100 replay + reload + retract PASS')
    assert len(methods)==15
    for h in ss.HEROINES:
        for cue in ss.HEROINE_BODY_CUES[h]:
            st=ss.default_state();it=st['intimate'];cid=cue['id']
            it['body_dev'][h]={z:100 for z in ss.BODY_ZONES}
            assert not step(st,h,'我坐下。')['body_cues_unlocked']
            part=dict(shen_foot_echo='脚踝',shen_ear_whisper='耳后',xu_wrist_interlace='手腕',xu_nape_press='后颈',su_lip_finger='唇角',su_collarbone_breath='锁骨')[cid]
            assert not step(st,h,f'我没有轻触{h}的{part}。')['body_cues_unlocked']
            text=f'我轻触{h}的{part}。'
            m=step(st,h,text)
            assert not m['cue_triggered'] and it['body_cues'][h]==[cid] and it['cue_sources'][h][cid]==dict(round=1,message_index=0,initiator=host),(h,cid,m)
            st=ss.normalize_state(st)
            assert [r['id'] for r in step(st,h,text)['cue_triggered']]==[cid]
            assert not step(st,h,text)['cue_triggered'] and step(st,h,text)['cue_triggered']
            print(cid,'source + cooldown PASS')
    h='徐念薇'; st=ss.default_state();it=st['intimate']; it['body_dev'][h]['hand']=49
    step(st,h,'徐念薇主动把自己的手腕贴上我的掌心。')
    assert not it['body_cues'][h] and it['cue_sources'][h]['xu_wrist_interlace']['initiator']==h
    assert step(st,h,'我轻吻徐念薇的手腕。')['body_cues_unlocked']
    print('early evidence + opposite initiator PASS')
    st=ss.default_state();dev=st['intimate']['body_dev'][h]
    for i in range(1,26):
        step(st,h,'我轻吻徐念薇的脚踝。')
        assert dev['foot']==i*4
    for lv in [0,3]:
        st['panels'][h]['被动']=lv
        for z in ['hand','foot']:
            r=step(st,h,f'我轻吻{h}的{parts[z]}。',dict(shame_events={h:[ic._event_tag('SHAME_03')]}))
            assert r['body_credits'][0]['nominal']==round(8*(1.35 if z=='hand' else 1)*(1.15 if lv==3 else 1))
    print('25 beats, deep + signature + passive PASS')
    item=dict(name='白丝带',method='gifted',owner=h)
    for phrase in ['她没有交给我','她准备交给我','她收起','她提到']:
        assert not sp._verified_keepsakes([item],[say(h,phrase+'白丝带','action')],[h])
    assert sp._verified_keepsakes([item],[say(h,'我把白丝带交给徐志北。','action')],[h])[0]['owner_aware']
    print('keepsake source PASS')


def studio(root,store,seed,submit,local,read):
    import save_store as ss
    import interaction_runtime as ir
    h = '徐念薇'
    seed(clock=None)
    submit('learn-start','BEGIN','SYSTEM','继续当前剧情')
    st = seed(sta=100,vigor=100,energy=100,laws=False)
    for who in ('徐志北',h):
        st['presence'][who].update(location='工作室',reason='试挂画稿')
    st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private')
    st['intimate']['body_dev'][h]['hand']=49
    st['panels'][h]['被动']=3
    ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False))
    def respond(key,words):
        lines=[dict(kind='dialogue',speaker=h,text=words)]
        submit(key,text='我问她想怎么调整。',msg='她谈起手势。',lines=lines)
        return ir.view(store)['relation_options'][h]['learning']['hand']
    assert '沿用' in respond('learn-1','我喜欢掌心手势轻一点。')['label']
    submit('learn-2',cat='C',text='轻吻她的手腕。',msg='我轻吻徐念薇的手腕。')
    st,ms,_=ss.load_bundle(root)
    assert st['intimate']['body_cues'][h]==['xu_wrist_interlace'] and st['intimate']['body_dev'][h]['hand']==55
    assert not ss.select_stage2_anchors(ms,cast=['沈知韫'],query='手势')
    assert 'snippet' not in respond('learn-3','我不喜欢掌心手势了。')
    assert not ir.view(store)['intimate']['body_cues'][h]
    assert not ss.load_bundle(root)[1]['anchors']
    print('studio commit + replay + owner-only preference + retraction PASS')


if __name__=='__main__':
    with isolated() as work:
        check(work)
        from 新档机制验收 import check_energy
        check_energy(work,pace=True,callback=studio)
