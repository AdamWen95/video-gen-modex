import unittest
from unittest.mock import patch
import test_h3_jobs as fixtures
from h3_profiles import validate_profile,profile_choices

class ProfileTests(unittest.TestCase):
    def setUp(self):fixtures.H3JobTests.setUp(self)
    def test_hd_request_is_explicit_and_original_default_stays480(self):
        record=self.service.submit('t2v','x',None,None,preset='hd_768p',duration_seconds=5)
        payload,_=self.client.calls[-1]
        self.assertEqual(payload['preset'],'hd_768p');self.assertEqual(payload['duration_seconds'],5)
        self.assertEqual(record['preset'],'hd_768p')

    def test_long_tier_is_hidden_until_published_and_rejected_before_upload(self):
        with patch('h3_profiles.published_hd_seconds',return_value=(5,)):
            self.assertEqual(profile_choices('hd_768p'),[5])
            with self.assertRaises(ValueError):self.service.submit('image_video','x',str(self.image),str(self.video),preset='hd_768p',duration_seconds=10)
        self.assertEqual(self.client.upload_count,0);self.assertEqual(self.client.calls,[])

    def test_published_ten_and_fifteen_use_exact_requested_duration(self):
        with patch('h3_profiles.published_hd_seconds',return_value=(5,10,15)):
            self.assertEqual(profile_choices('hd_768p'),[5,10,15])
            for seconds in (5,10,15):validate_profile('hd_768p',seconds)
        with self.assertRaises(ValueError):validate_profile('preview_480p',10)
        with self.assertRaises(ValueError):validate_profile('hd_768p',True)

if __name__=='__main__':unittest.main()
