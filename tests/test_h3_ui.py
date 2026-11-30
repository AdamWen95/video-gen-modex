import unittest
from unittest.mock import patch
import app
from h3_ui import polling_active, safe_details

class H3UITests(unittest.TestCase):
    def test_polling_stops_on_unknown_failure_or_local_query_error(self):
        for state in ['succeeded','failed','canceled','unknown','submission_unknown']:
            self.assertFalse(polling_active({'job_id':'job_test','status':state}))
        self.assertTrue(polling_active({'job_id':'job_test','status':'queued'}))
        self.assertFalse(polling_active({'job_id':'job_test','status':'running','last_query_error':'network'}))

    def test_details_exclude_private_payload_paths_and_headers(self):
        data=safe_details({'receipt_id':'h3_test','job_id':'job_test','status':'running','mode':'t2v',
                           'key':'private-key','payload':{'token':'hidden'},'local_video':'C:/private/path'})
        self.assertNotIn('key',data);self.assertNotIn('payload',data);self.assertNotIn('local_video',data)

    def test_seedance_and_h3_are_distinct_tabs_with_four_h3_modes(self):
        with patch('h3_ui.configuration_notice',return_value='Test configuration'):
            demo=app.build_app()
        components=demo.config['components']
        tabs=[c['props'].get('label') for c in components if c['type']=='tabitem']
        self.assertIn('Seedance 视频',tabs);self.assertIn('MiniMax-H3',tabs);self.assertIn('图片生成',tabs)
        radio=next(c for c in components if c['props'].get('elem_id')=='h3-mode')
        self.assertEqual([c[1] for c in radio['props']['choices']],['t2v','i2v','v2v','image_video'])
        self.assertFalse(any('unit-secret' in str(c) for c in components))
        demo.close()

if __name__=='__main__':unittest.main()
