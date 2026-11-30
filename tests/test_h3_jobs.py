import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from h3_api import H3Error
from h3_config import H3Settings
from h3_jobs import H3Jobs

JOB='job_'+'a'*32
class FakeClient:
    def __init__(self):
        self.calls=[];self.submit_error=None;self.status_value='queued';self.upload_count=0
    def close(self):pass
    def upload(self,path,kind):
        self.upload_count+=1
        return {'asset_id':'ast_'+str(self.upload_count)*32,'kind':kind,'duration_seconds':2}
    def submit(self,payload,key):
        self.calls.append((json.loads(json.dumps(payload)),key))
        if self.submit_error:raise self.submit_error
        return {'job_id':JOB,'status':'queued'}
    def status(self,job):return {'job_id':job,'status':self.status_value,'queue_position':1,'result':None,'error':None}
    def cancel(self,job):return {'job_id':job,'status':'cancel_requested'}

class H3JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        cert=self.root/'cert.pem';cert.write_text('public')
        self.settings=H3Settings('https://service.invalid','unit-secret',cert,self.root/'data')
        self.client=FakeClient();self.service=H3Jobs(self.settings,lambda settings:self.client)
        self.image=self.root/'ref.png';self.image.write_bytes(b'image')
        self.video=self.root/'ref.mp4';self.video.write_bytes(b'video')

    def test_four_modes_keep_all_conditions_and_explicit_zero_seed(self):
        for mode in ['t2v','i2v','v2v','image_video']:
            with self.subTest(mode=mode):
                s=H3Jobs(H3Settings(self.settings.base_url,'unit-secret',self.settings.ca_bundle,self.root/mode),lambda _:self.client)
                image=str(self.image) if mode in ['i2v','image_video'] else None
                video=str(self.video) if mode in ['v2v','image_video'] else None
                record=s.submit(mode,'A cube moves',image,video,0,False,0,5)
                payload,key=self.client.calls[-1]
                self.assertEqual(payload['mode'],mode);self.assertEqual(payload['seed'],0)
                self.assertEqual('image_asset_id' in payload['inputs'],bool(image))
                self.assertEqual('video_asset_id' in payload['inputs'],bool(video))
                self.assertEqual(record['job_id'],JOB)

    def test_invalid_mixed_input_fails_before_upload_or_submit(self):
        with self.assertRaises(ValueError):self.service.submit('image_video','A cube',str(self.image),None,42,False,0,5)
        self.assertEqual(self.client.upload_count,0);self.assertEqual(self.client.calls,[])

    def test_unknown_submission_persists_and_new_click_does_not_resubmit(self):
        self.client.submit_error=H3Error('timeout',uncertain=True)
        record=self.service.submit('t2v','A cube',None,None,42,False,0,5)
        self.assertEqual(record['status'],'submission_unknown')
        fresh=H3Jobs(self.settings,lambda _:self.client)
        second=fresh.submit('t2v','Another prompt',None,None,42,False,0,5)
        self.assertEqual(record['receipt_id'],second['receipt_id']);self.assertEqual(len(self.client.calls),1)
        self.client.submit_error=None
        recovered=fresh.confirm_submission(record['receipt_id'])
        self.assertEqual(recovered['job_id'],JOB)
        self.assertEqual(self.client.calls[0],self.client.calls[1])
        self.assertEqual(fresh.confirm_submission(record['receipt_id'])['job_id'],JOB)
        self.assertEqual(len(self.client.calls),2)

    def test_only_one_explicit_uncertain_replay_is_permitted(self):
        self.client.submit_error=H3Error('timeout',uncertain=True)
        record=self.service.submit('t2v','A cube',None,None,42,False,0,5)
        self.service.confirm_submission(record['receipt_id'])
        with self.assertRaises(ValueError):self.service.confirm_submission(record['receipt_id'])
        self.assertEqual(len(self.client.calls),2)

    def test_restart_query_and_cancel_never_submit_generation(self):
        record=self.service.submit('t2v','A cube',None,None,42,False,0,5)
        other=H3Jobs(self.settings,lambda _:self.client)
        canceled=other.cancel(record['receipt_id']);self.assertEqual(canceled['status'],'cancel_requested')
        self.client.status_value='canceled'
        self.assertEqual(other.refresh(record['receipt_id'])['status'],'canceled')
        self.assertEqual(len(self.client.calls),1)

    def test_reference_segment_is_explicit_and_preserved(self):
        self.service.submit('v2v','Motion',None,str(self.video),42,True,0,2)
        self.assertEqual(self.client.calls[-1][0]['inputs']['reference_segment'],{'start_seconds':0,'duration_seconds':2})

    def test_receipt_path_escape_is_rejected(self):
        with self.assertRaises(ValueError):self.service.read('../../secrets')

    def test_existing_remote_job_lookup_never_creates_task(self):
        record=self.service.import_job(JOB)
        self.assertEqual(record['job_id'],JOB);self.assertEqual(self.client.calls,[])

if __name__=='__main__':unittest.main()
