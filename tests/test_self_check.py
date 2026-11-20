import unittest
from unittest.mock import patch
from app.config import Settings
from app.runtime import Runtime


class CredentialRedactionTests(unittest.TestCase):
    def test_all_configured_provider_credentials_are_removed_from_nested_events(self):
        settings=Settings(api_key='etherscan-test-secret',llm_api_key='gms-test-secret',coingecko_demo_key='gecko-test-secret',graph_api_key='graph-test-secret')
        event={'plain':'etherscan-test-secret gms-test-secret gecko-test-secret graph-test-secret',
               'nested':[{'COINGECKO_DEMO_API_KEY':'another-secret','GRAPH_API_KEY':'another-secret','x-cg-demo-api-key':'another-secret'}]}
        with patch('app.runtime.get_settings',return_value=settings):safe=Runtime.redact(event)
        self.assertEqual(safe['plain'],'[REDACTED] [REDACTED] [REDACTED] [REDACTED]')
        self.assertTrue(all(v=='[REDACTED]' for v in safe['nested'][0].values()))
        self.assertIn('gecko-test-secret',event['plain'])


if __name__=='__main__':unittest.main()
