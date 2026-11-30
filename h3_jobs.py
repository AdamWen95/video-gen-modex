"""Persistent H3 receipts and one-user submission control, separate from Seedance."""
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import uuid
from h3_api import H3Client, H3Error, checked_job
from h3_config import H3Settings
from h3_profiles import validate_profile

LOCK=threading.RLock()
TERMINAL={'succeeded','failed','canceled'}
REMOTE_STATES=TERMINAL|{'queued','submitting','running','cancel_requested','unknown'}
MODES={'t2v':'文生视频','i2v':'图生视频','v2v':'参考视频生视频','image_video':'参考图＋参考视频'}

class H3Jobs:
    def __init__(self,settings=None,client_factory=H3Client):
        self.settings=settings or H3Settings.from_env();self.client_factory=client_factory
        self.directory=self.settings.data_dir/'jobs'

    def _path(self,receipt_id):
        if not isinstance(receipt_id,str) or not re.fullmatch(r'h3_[a-f0-9]{32}',receipt_id):
            raise ValueError('H3 本地任务记录编号无效。')
        return self.directory/(receipt_id+'.json')

    def read(self,receipt_id):
        path=self._path(receipt_id)
        if not path.is_file():raise ValueError('本地记录不存在，可用服务端任务编号找回。')
        if path.stat().st_size>2*1024**2:raise ValueError('任务记录异常，请检查本地文件。')
        return json.loads(path.read_text(encoding='utf-8'))

    def _save(self,record):
        self.directory.mkdir(parents=True,exist_ok=True)
        record['updated_at']=time.time();path=self._path(record['receipt_id']);temp=path.with_suffix('.tmp')
        with temp.open('w',encoding='utf-8') as stream:
            json.dump(record,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)

    def recent(self):
        with LOCK:
            paths=list(self.directory.glob('h3_*.json'))
            if len(paths)>1000:raise ValueError('H3 本地记录超过1000条，请先备份归档。')
            records=[self.read(p.stem) for p in paths]
            return sorted(records,key=lambda x:x['created_at'],reverse=True)

    def pending(self):
        return next((r for r in self.recent() if r['status'] not in TERMINAL),None)

    def _new(self,mode,prompt):
        return {'receipt_id':'h3_'+uuid.uuid4().hex,'created_at':time.time(),'mode':mode,'prompt':prompt,
                'status':'preparing','job_id':None,'key':'h3_'+uuid.uuid4().hex,'payload':None,
                'submit_attempts':0,'events':[],'remote':None,'local_video':None}

    def _transition(self,record,status,**changes):
        if status!=record['status'] or changes.get('error'):
            record['events'].append({'at':time.time(),'status':status,'error':changes.get('error')})
        record.update(status=status,**changes);self._save(record)

    @staticmethod
    def validate(mode,prompt,image,video,seed,segment,start,duration):
        if mode not in MODES:raise ValueError('请选择支持的 H3 生成方式。')
        prompt=(prompt or '').strip()
        if not 1<=len(prompt)<=4000:raise ValueError('画面描述需要1–4000个字符。')
        if isinstance(seed,bool) or not isinstance(seed,(int,float)) or not math.isfinite(seed) or int(seed)!=seed or not 0<=seed<=4294967295:
            raise ValueError('随机种子需要是0–4294967295之间的整数。')
        image=image if mode in {'i2v','image_video'} else None
        video=video if mode in {'v2v','image_video'} else None
        if mode in {'i2v','image_video'} and not image:raise ValueError('请上传参考图片。')
        if mode in {'v2v','image_video'} and not video:raise ValueError('请上传参考视频。')
        for value,kind,extensions,limit in [(image,'图片',{'.png','.jpg','.jpeg','.webp'},20),(video,'视频',{'.mp4'},100)]:
            if value:
                path=Path(value)
                if not path.is_file() or path.suffix.lower() not in extensions:raise ValueError(f'{kind}文件不存在或格式不支持。')
                if not 0<path.stat().st_size<=limit*1024**2:raise ValueError(f'{kind}需为非空文件且不超过{limit} MiB。')
        clip=None
        if video and segment:
            if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in [start,duration]) or start<0 or not 2<=duration<=5:
                raise ValueError('片段起点不能为负，片段时长需要2–5秒。')
            clip={'start_seconds':start,'duration_seconds':duration}
        return prompt,image,video,int(seed),clip

    def submit(self,mode,prompt,image,video,seed=42,segment=False,start=0,duration=5,preset='preview_480p',duration_seconds=5):
        with LOCK:
            existing=self.pending()
            if existing:return dict(existing,notice='已有未结束任务，本次未新建；请先查询或取消。')
            self.settings.validate()
            preset,duration_seconds=validate_profile(preset,duration_seconds)
            prompt,image,video,seed,clip=self.validate(mode,prompt,image,video,seed,segment,start,duration)
            record=self._new(mode,prompt);record.update(preset=preset,duration_seconds=duration_seconds);self._save(record)
            client=self.client_factory(self.settings)
            try:
                inputs={}
                if image:inputs['image_asset_id']=client.upload(image,'image')['asset_id']
                if video:
                    asset=client.upload(video,'video');seconds=asset.get('duration_seconds',0)
                    if (not clip and seconds>5.001) or (clip and clip['start_seconds']+clip['duration_seconds']>seconds+0.05):
                        raise ValueError('参考视频超过5秒时需明确选取2–5秒片段，且片段不能超出视频范围。')
                    inputs['video_asset_id']=asset['asset_id']
                    if clip:inputs['reference_segment']=clip
                record['payload']={'mode':mode,'prompt':prompt,'inputs':inputs,'seed':seed,'preset':preset,'duration_seconds':duration_seconds}
                self._save(record)
                return self._send(record,client)
            except (H3Error,ValueError) as exc:
                self._transition(record,'failed',error=str(exc));return record
            finally:client.close()

    def _send(self,record,client):
        record['submit_attempts']+=1
        self._transition(record,'submitting',error=None)
        try:
            reply=client.submit(record['payload'],record['key'])
            record['job_id']=checked_job(reply['job_id'])
            self._transition(record,reply.get('status','queued'),error=None)
        except H3Error as exc:
            self._transition(record,'submission_unknown' if exc.uncertain else 'failed',error=str(exc))
        return record

    def confirm_submission(self,receipt_id):
        with LOCK:
            record=self.read(receipt_id)
            if record['job_id']:return record
            if record['status'] not in {'submitting','submission_unknown'} or not record['payload'] or record['submit_attempts']>=2:
                raise ValueError('不能再次提交此记录。请保留记录，由管理员核对服务端结果。')
            client=self.client_factory(self.settings)
            try:return self._send(record,client)
            finally:client.close()

    def _receive(self,record,data,client):
        if data.get('job_id')!=record['job_id'] or data.get('status') not in REMOTE_STATES:
            raise H3Error('任务查询响应不匹配，已暂停查询。')
        record['remote']=data;record.pop('last_query_error',None)
        record['preset']=data.get('preset',record.get('preset','preview_480p'))
        record['duration_seconds']=data.get('duration_seconds',record.get('duration_seconds',5))
        self._transition(record,data['status'],error=data.get('error'))
        if data['status']=='succeeded':
            try:
                path=client.download(record['job_id'],data.get('result') or {})
                record['local_video']=str(path);record.pop('download_error',None)
            except H3Error as exc:record['download_error']=str(exc)
            self._save(record)
        return record

    def refresh(self,receipt_id):
        with LOCK:
            record=self.read(receipt_id)
            if not record['job_id']:return record
            client=self.client_factory(self.settings)
            try:return self._receive(record,client.status(record['job_id']),client)
            except H3Error as exc:
                record['last_query_error']=str(exc);self._save(record);return record
            finally:client.close()

    def cancel(self,receipt_id):
        with LOCK:
            record=self.read(receipt_id)
            if record['status'] in TERMINAL:return record
            if not record['job_id']:
                if record['submit_attempts']:raise ValueError('提交结果待确认，请先用原请求确认任务编号，再取消。')
                self._transition(record,'canceled');return record
            client=self.client_factory(self.settings)
            try:return self._receive(record,client.cancel(record['job_id']),client)
            finally:client.close()

    def import_job(self,job_id):
        with LOCK:
            job_id=checked_job((job_id or '').strip())
            existing=next((r for r in self.recent() if r['job_id']==job_id),None)
            if existing:return self.refresh(existing['receipt_id'])
            client=self.client_factory(self.settings)
            try:
                data=client.status(job_id);record=self._new(data.get('mode','t2v'),'找回的任务')
                record['job_id']=job_id
                return self._receive(record,data,client)
            finally:client.close()

def describe(record):
    if not record:return '准备就绪 · 选择生成方式并填写画面描述'
    labels={'preparing':'准备素材','submitting':'提交中','submission_unknown':'提交结果待确认','queued':'排队中','running':'生成中','cancel_requested':'取消请求已发送，等待确认','succeeded':'生成完成','failed':'生成失败','canceled':'已取消','unknown':'服务端结果待核实，请联系管理员'}
    text=labels.get(record['status'],record['status'])
    text+=' · '+('768p' if record.get('preset')=='hd_768p' else '480p')+f" / {record.get('duration_seconds',5)}秒档"
    remote=record.get('remote') or {}
    if remote.get('queue_position'):text+=f" · 排队位置 {remote['queue_position']}"
    if record.get('job_id'):text+='\n任务：'+record['job_id']
    if record.get('notice'):text+='\n'+record['notice']
    for field in ['error','last_query_error','download_error']:
        if record.get(field):text+='\n'+str(record[field])
    if record['status']=='submission_unknown':text+='\n不要重复生成；点击“确认提交结果”复用原请求核对。'
    if record['status'] not in TERMINAL and time.time()-record.get('created_at',time.time())>=10800:
        text+='\n本页自动查询已达到3小时上限；任务可能仍在执行，可手动查询。'
    return text
