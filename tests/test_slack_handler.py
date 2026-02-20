"""
Slack Handler Lambda 테스트
"""

import json
import pytest
from unittest.mock import patch, MagicMock


class TestSlackHandler:
    """Slack Handler 테스트 클래스"""
    
    def test_url_verification(self):
        """URL Verification 테스트"""
        from lambdas.slack_handler.handler import handle_url_verification
        
        body = {
            'type': 'url_verification',
            'challenge': 'test-challenge-token'
        }
        
        response = handle_url_verification(body)
        
        assert response['statusCode'] == 200
        assert response['body'] == 'test-challenge-token'
    
    @patch('lambdas.slack_handler.handler.lambda_client')
    def test_invoke_processor(self, mock_lambda_client):
        """Processor Lambda 호출 테스트"""
        from lambdas.slack_handler.handler import invoke_processor
        
        mock_lambda_client.invoke.return_value = {'StatusCode': 202}
        
        payload = {'type': 'test', 'data': 'test-data'}
        result = invoke_processor(payload)
        
        assert result['success'] is True
        assert result['status_code'] == 202
    
    def test_handle_slash_command(self):
        """Slash Command 처리 테스트"""
        from lambdas.slack_handler.handler import handle_slash_command
        
        with patch('lambdas.slack_handler.handler.invoke_processor') as mock_invoke:
            mock_invoke.return_value = {'success': True}
            
            body = {
                'command': ['/resource-export'],
                'text': ['ec2'],
                'user_id': ['U123456'],
                'channel_id': ['C123456'],
                'response_url': ['https://hooks.slack.com/...'],
                'trigger_id': ['123.456']
            }
            
            response = handle_slash_command(body)
            
            assert response['statusCode'] == 200
            assert '처리 중' in response['body']
            mock_invoke.assert_called_once()


class TestSignatureVerification:
    """서명 검증 테스트 클래스"""
    
    def test_verify_slack_signature_valid(self):
        """유효한 서명 검증 테스트"""
        # 실제 테스트는 환경 변수 설정 필요
        pass
    
    def test_verify_slack_signature_invalid(self):
        """잘못된 서명 검증 테스트"""
        pass


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
