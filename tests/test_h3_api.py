import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import requests
from h3_api import H3Client, H3Error
from h3_config import H3Settings

TOKEN='h3-unit-test-secret'
JOB='job_'+'a'*32

def response(data,status=200):
    value=Mock();value.status_code=status
    value.content=json.dumps(data).encode();value.json.return_value=data
    value.headers={};value.iter_content.return_value=[]
    return value

class H3APITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.cert=self.root/'public.pem';self.cert.write_text('public')
        self.settings=H3Settings('https://10.88.118.188:18441',TOKEN,self.cert,self.root/'output')
        self.session=Mock();self.session.headers={}
        self.factory=patch('h3_api.requests.Session',return_value=self.session);self.factory.start();self.addCleanup(self.factory.stop)

    def test_tls_verification_and_no_redirect_are_mandatory(self):
        self.session.request.return_value=response({'modes':['t2v']})
        client=H3Client(self.settings);client.capabilities()
        self.assertEqual(self.session.verify,str(self.cert.resolve()))
        self.assertFalse(self.session.trust_env)
        self.assertFalse(self.session.request.call_args.kwargs['allow_redirects'])
        self.assertEqual(self.session.headers['Authorization'],'Bearer '+TOKEN)

    def test_configuration_rejects_http_and_missing_certificate(self):
        with self.assertRaises(ValueError):H3Settings('http://10.88.118.188:18441',TOKEN,self.cert,self.root).validate()
        with self.assertRaises(ValueError):H3Settings(self.settings.base_url,TOKEN,self.root/'missing',self.root).validate()
        self.assertNotIn(TOKEN,repr(self.settings))

    def test_submission_timeout_is_uncertain_and_never_auto_retried(self):
        self.session.request.side_effect=requests.Timeout('secret '+TOKEN)
        with self.assertRaises(H3Error) as raised:H3Client(self.settings).submit({'mode':'t2v'},'h3_'+'b'*32)
        self.assertTrue(raised.exception.uncertain)
        self.assertNotIn(TOKEN,str(raised.exception));self.assertEqual(self.session.request.call_count,1)

    def test_error_and_redirect_never_leak_token(self):
        self.session.request.return_value=response({'error':{'message':TOKEN}},302)
        with self.assertRaises(H3Error) as raised:H3Client(self.settings).capabilities()
        self.assertNotIn(TOKEN,str(raised.exception))
        self.assertEqual(self.session.request.call_count,1)

    def test_foreign_or_malformed_download_url_is_rejected(self):
        result={'download_url':'https://evil.invalid/video','sha256':'a'*64,'size_bytes':3}
        with self.assertRaises(H3Error):H3Client(self.settings).download(JOB,result)
        self.session.request.assert_not_called()

    def test_download_is_authenticated_atomic_and_hash_checked(self):
        payload=b'fake-video';r=response({});r.iter_content.return_value=[payload];r.headers={'Content-Type':'video/mp4'}
        self.session.request.return_value=r
        metadata={'download_url':f'/api/v1/jobs/{JOB}/video','sha256':hashlib.sha256(payload).hexdigest(),'size_bytes':len(payload)}
        client=H3Client(self.settings);target=client.download(JOB,metadata)
        self.assertEqual(target.read_bytes(),payload)
        self.assertEqual(client.download(JOB,metadata),target)
        self.assertEqual(self.session.request.call_count,1)

    def test_corrupt_download_is_not_published(self):
        r=response({});r.iter_content.return_value=[b'bad'];r.headers={'Content-Type':'video/mp4'};self.session.request.return_value=r
        result={'download_url':f'/api/v1/jobs/{JOB}/video','sha256':'0'*64,'size_bytes':3}
        with self.assertRaises(H3Error):H3Client(self.settings).download(JOB,result)
        self.assertFalse(list(self.settings.data_dir.rglob('*.mp4')))

    def test_job_id_cannot_be_a_path_or_url(self):
        with self.assertRaises(ValueError):H3Client(self.settings).status('../../internal/mode')
        self.session.request.assert_not_called()

    def test_success_response_cannot_echo_backend_token(self):
        self.session.request.return_value=response({'error':{'message':'echo '+TOKEN}})
        data=H3Client(self.settings).status(JOB)
        self.assertNotIn(TOKEN,json.dumps(data))

if __name__=='__main__':unittest.main()
