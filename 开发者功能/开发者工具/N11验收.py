"""离线，静态规则与项目外一次性测试档分离。"""
from pathlib import Path
from unittest.mock import patch
import json, shutil
import 新档机制验收 as harness
from 新档机制验收 import isolated

ROOT = harness.ROOT
H, X, S = '徐志北', '徐念薇', '沈知韫'

def encode(x):
    return json.dumps(x, ensure_ascii=False, separators=(',', ':'))


def run(root):
    from flask import Flask
    import story_service, interaction_runtime as ir, save_store as ss, round_runtime as rr
    import story_compiler as sc
    kb = root/'txt文件/知识库'
    kb.mkdir()
    for key, rows in {'角色类':['char.'+w for w in [H,*ss.HEROINES,'徐承邺']], '世界观类':['lore.驻地'], '叙事判断':['narrative.intimate','narrative.vigilance'], '系统标签类':[]}.items():
        path = kb/(key+'.json')
        if (ROOT/path.relative_to(root)).is_file():
            shutil.copyfile(ROOT/path.relative_to(root),path)
        else:
            path.write_text(encode(dict(entries=[dict(name=k,content='※索引key※ '+k+'\n测试条目'+k) for k in rows])))
    codex=root/'txt文件/全局执行法典.md'
    codex.write_text((ROOT/codex.relative_to(root)).read_text() if (ROOT/codex.relative_to(root)).is_file() else '测试法典')
    app=Flask('n11')
    story_service.register_story_routes(app,root)
    service=app.extensions['story_service']
    st=ss.default_state()
    st['presence'][X]['location']='徐家主宅'
    st['intimate'].update(present_actors=[X],sub_location='画室',room_confirmed=True,privacy='locked_private')
    st['panels'][X].update(好感=93,欲望=85,被动=4,体力=14,内射=7)
    st['intimate']['body_dev'][X]['hand']=100
    mem=ss.default_memory_store(prologue_active=False)
    mem=ss.record_memory_turn(mem,known_by=[H,X],fact='画稿外侧标着四十厘米，周五交稿。',anchor_ops=[dict(op='add',kind='promise',text='周四核对装裱尺寸',topic_key='frame'),dict(op='add',kind='secret',known_by=[H,X],text='右腕酸，换左手支撑',topic_key='body.徐念薇.hand')])
    st['mechanics']['visits']['苏婉青']['written']=dict(day=1,round=1,message_index=0)
    st['mechanics']['visits'][X]['gesture']=dict(day=1,round=1,message_index=0,detail='松手')
    initial=mem
    serial=0
    def send(text,prev=None,move=None,history=None):
        nonlocal serial
        serial+=1
        key='test-n11-'+str(serial)
        ss.save_bundle(root,st,mem,ss.default_recent(),data_dict={})
        files=service.store._files()
        prepared=dict(snapshot={k:v.decode() if v is not None else None for k,v in files.items()})
        ctx=ir.packet(service,prepared,key,text,reservation=dict(quote=ir.sp.quote(root,files,dict(option_id='BEGIN'),text,move)),command=move,selected=dict(option_id='BEGIN',segment_id=''),lazy_live_txt=True)
        if history: ctx['v2_packet_meta']['accepted_history']=history
        rr._atomic(service._blob(key,'.context.json'),rr._json(ctx))
        opts=dict(protocol_mode=mode)
        if prev:
            meta=prev['session_meta']
            opts.update(is_fresh_session=False,last_committed_sequence=1,synced_zone0_sha256=prev['zone0_sha256'],synced_zone1_sha256=prev['zone1_sha256'],synced_zone1_flags=meta['zone1_flags'],injected_guides=meta['injected_guides'],injected_memory_fps=meta['memory_fps'],prev_state_hashes=meta['state_hashes'],continuity_hook='失效钩子')
        result=ir.material_delivery_v2(service,key,dict(lease=key),'local','offline',opts)
        for blocked in ('"visits"','"host_opportunities"','"specializations"','"physiology_history"','"body_feedback"'):
            assert blocked not in encode(result).replace('\\"','"'),blocked
        return result
    defaults=ir.load_story_prefs(root)
    for mode in ('dual_stream_v2','single_prefix_v2'):
        for style,cap in [('natural',10),('faithful',5),('silent',0)]:
            with patch.object(ir,'load_story_prefs',return_value=dict(defaults,protagonist_style=style)):
                mem=initial
                intl=st['intimate']
                intl.update(scene_active=False,present_actors=[X],session_participants=[],session_beats=0)
                daily=send('问装裱尺寸')
                reuse=send('问装裱尺寸',daily)
                d=json.loads(daily['input_text'])
                print(mode,style,len(daily['zone0_global']),len(daily['zone1_scene']),len(daily['input_text']),len(reuse['input_text']),len(encode((daily['settlement_spec'] or {}).get('user_context',{}))))
                if style=='natural': print(d['qualitative_state'],d.get('scoped_memory'))
                assert daily['include_full_anchor'] and not reuse['include_full_anchor']
                assert daily['max_player_dialogue']==cap and daily['protagonist_style']==style
                assert (daily['settlement_spec'] is None)==(mode=='single_prefix_v2')
                for out in (daily,reuse):
                    request=out['input_text']+encode(out['settlement_spec'])+out['zone1_scene']+out['zone0_global']
                    for token in ('后台体感刻度','既往内射记录','高接受度','部位开发[','右腕酸','失效钩子'):
                        assert token not in request,token
                assert all(t in daily['input_text'] for t in ('画室','四十厘米','周五交稿','周四核对','只可低负荷'))
                if daily['settlement_spec']:
                    back=daily['settlement_spec']['user_context']
                    assert 'panels' not in back and 'cast_mind' not in back and back['player_input']=='问装裱尺寸'
                intl['tipsy_turns'][X]=1
                temporary=send('问装裱尺寸',reuse)
                assert '有酒意' in temporary['input_text']
                intl['tipsy_turns'][X]=0
                expired=send('问装裱尺寸',temporary)
                assert expired['include_full_anchor'] and '有酒意' not in expired['input_text']
                assert 'qualitative_state' in json.loads(expired['input_text'])
                intl.update(scene_active=True,session_beats=1,session_participants=[X])
                hist=[dict(input='扶一下',messages=[dict(kind='action',speaker=X,text='移开了手'),dict(kind='thought',speaker=X,text='未说出口的动机')],decision=dict(options=[dict(text='未选草稿')]))]
                close=send('换个支点',expired,history=hist)
                assert close['include_full_anchor'] and all(t in close['input_text'] for t in ('移开了手','右腕酸','换个支点')),close['input_text']
                assert not any(t in encode(close) for t in ('未选草稿','未说出口的动机','失效钩子'))
                stop=send('停一下',close)
                assert stop['include_full_anchor'] and '立即停止' in stop['input_text'] and not stop['voice_context']['intimate_active']
                intl['present_actors']=[X,S]
                joined=send('问装裱尺寸',close)
                assert joined['include_full_anchor'] and not joined['voice_context']['intimate_active']
                for out in (stop,joined):
                    assert '右腕酸' not in encode(out) and '测试条目narrative.intimate' not in out['zone1_scene']
                assert '四十厘米' not in encode(joined)
                intl.update(scene_active=False,present_actors=[X],session_participants=[],session_beats=0)
                mem=ss.record_memory_turn(mem,known_by=[H,X],anchor_ops=[dict(op='resolve',id='A-002'),dict(op='update',id='A-001',text='改到周六再量')])
                reload=send('问装裱尺寸',daily)
                assert reload['include_full_anchor'] and '改到周六再量' in reload['input_text'] and '周四核对' not in encode(reload)
                moved=send('去公司',reload,dict(code='move_player',destination='公司'))
                assert moved['include_full_anchor'] and json.loads(moved['input_text'])['location']=='公司'
                print('PASS 私下/停止/加入/重载/转场',*[len(o['input_text']) for o in (close,stop,joined,reload,moved)])
    m=ss.record_memory_turn(mem,known_by=[H,X,S],anchor_ops=[dict(op='add',text='只告诉念薇',known_by=[H,X],topic_key='limited')])
    assert m['anchors'][-1]['known_by']==[H,X]
    assert '只告诉念薇' not in encode(ss.retrieve_memory_view(m,cast=[X,S],model_scope=True))
    assert '原话' in ir._accepted_checks(dict(intent='猜想'),'原话',dict(option_id='A'))['intent']
    assert not sc._needs_intimate_turn('操作电脑，按住画稿，手腕休息')
    assert not sc._needs_intimate_turn('停一下，别碰',state={'intimate':{'scene_active':True}})
    assert not sc._needs_intimate_turn('送茶',operation_context={'detail':{'kind':'use_item','item':{'has_buff':True}}})
    print('N11 PASS',serial,'次交付')


if __name__=='__main__':
    with isolated() as root:
        run(root)
