"""Bounded authenticated H3 protocol; no automatic generation retries."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import requests
from h3_config import H3Settings

class H3Error(Exception):
    def __init__(self,message,*,uncertain=False,status=None):
        super().__init__(message);self.uncertain=uncertain;self.status=status

def checked_job(value):
    if not isinstance(value,str) or not re.fullmatch(r'job_[a-f0-9]{32}',value):
        raise ValueError('请输入有效的 H3 任务编号。')
    return value

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def redact(value,token):
    if isinstance(value,str):return value.replace(token,'[已隐藏]')
    if isinstance(value,list):return [redact(item,token) for item in value]
    if isinstance(value,dict):return {key:redact(item,token) for key,item in value.items()}
    return value

class H3Client:
    def __init__(self,settings=None):
        self.settings=settings or H3Settings.from_env();self.settings.validate()
        self.session=requests.Session();self.session.trust_env=False
        self.session.verify=str(self.settings.ca_bundle.resolve())
        self.session.headers['Authorization']='Bearer '+self.settings.api_key

    def close(self):self.session.close()

    def _request(self,method,path,**kwargs):
        is_submit=method=='POST' and path=='/api/v1/jobs'
        try:
            response=self.session.request(method,self.settings.base_url+path,
                timeout=(5,60),allow_redirects=False,**kwargs)
        except requests.RequestException:
            raise H3Error('H3 连接失败或超时，请检查内网连接和证书；未自动重试。',uncertain=is_submit) from None
        if not 200<=response.status_code<300:
            status=response.status_code
            try:
                data=response.json();message=data.get('error',{}).get('message','请求被拒绝。')
            except (ValueError,AttributeError,TypeError):message='请求被拒绝。'
            message=str(message).replace(self.settings.api_key,'[已隐藏]')[:600]
            response.close()
            raise H3Error(f'H3 HTTP {status}：{message}',uncertain=is_submit and (status>=500 or status==408),status=status)
        return response

    def _json(self,method,path,**kwargs):
        response=self._request(method,path,**kwargs)
        try:
            if len(response.content)>1024*1024:raise ValueError('Response too large')
            result=response.json()
            if not isinstance(result,dict):raise ValueError('Expected JSON object')
            return redact(result,self.settings.api_key)
        except (ValueError,TypeError):
            raise H3Error('H3 返回格式异常，请保留原任务记录。',uncertain=method=='POST' and path=='/api/v1/jobs') from None
        finally:response.close()

    def capabilities(self):return self._json('GET','/api/v1/capabilities')

    def upload(self,path,kind):
        path=Path(path)
        allowed={'image':{'.png','.jpg','.jpeg','.webp'},'video':{'.mp4'}}
        limit=(20 if kind=='image' else 100)*1024**2
        if kind not in allowed or path.suffix.lower() not in allowed[kind] or not path.is_file():
            raise ValueError('图片需为 PNG/JPEG/WebP，视频需为 MP4。')
        if not 0<path.stat().st_size<=limit:raise ValueError(f'{kind} 素材为空或超过大小上限。')
        with path.open('rb') as stream:
            data=self._json('POST','/api/v1/assets',files={'file':(path.name,stream)})
        if data.get('kind')!=kind or not re.fullmatch(r'ast_[a-f0-9]{32}',str(data.get('asset_id',''))):
            raise H3Error('素材上传结果不完整，尚未提交生成。')
        return data

    def submit(self,payload,key):
        data=self._json('POST','/api/v1/jobs',json=payload,headers={'Idempotency-Key':key})
        try:checked_job(data.get('job_id'))
        except ValueError:raise H3Error('提交响应未返回有效任务编号，请确认原请求结果。',uncertain=True) from None
        return data

    def status(self,job_id):return self._json('GET',f'/api/v1/jobs/{checked_job(job_id)}')
    def cancel(self,job_id):return self._json('POST',f'/api/v1/jobs/{checked_job(job_id)}/cancel')

    def download(self,job_id,result):
        path=f'/api/v1/jobs/{checked_job(job_id)}/video'
        sha=result.get('sha256','');size=result.get('size_bytes')
        if result.get('download_url')!=path or not re.fullmatch('[a-f0-9]{64}',str(sha)) or type(size) is not int or not 0<size<=512*1024**2:
            raise H3Error('视频下载信息无效，未访问响应中的外部地址。')
        directory=self.settings.data_dir/'videos';directory.mkdir(parents=True,exist_ok=True)
        target=directory/(job_id+'.mp4')
        if target.is_file() and target.stat().st_size==size and digest(target)==sha:return target
        response=self._request('GET',path,stream=True)
        temporary=None
        try:
            if response.headers.get('Content-Type','').split(';')[0]!='video/mp4':raise H3Error('返回内容不是 MP4 视频。')
            h=hashlib.sha256();received=0;deadline=time.monotonic()+180
            with tempfile.NamedTemporaryFile(dir=directory,prefix='download-',suffix='.partial',delete=False) as output:
                temporary=Path(output.name)
                for chunk in response.iter_content(65536):
                    if not chunk:continue
                    received+=len(chunk)
                    if received>size or time.monotonic()>deadline:raise H3Error('视频下载超过预期大小或等待期限。')
                    output.write(chunk);h.update(chunk)
                output.flush();os.fsync(output.fileno())
            if received!=size or h.hexdigest()!=sha:raise H3Error('视频校验失败，可查询原任务重新下载，不要重复生成。')
            os.replace(temporary,target);temporary=None
            return target
        except requests.RequestException:
            raise H3Error('视频下载中断，请查询原任务重试下载。') from None
        finally:
            response.close()
            if temporary and temporary.exists():temporary.unlink()
