"""
Resource Processor Lambda 테스트
"""

import json
import pytest
from unittest.mock import patch, MagicMock


class TestResourceProcessor:
    """Resource Processor 테스트 클래스"""
    
    @patch('lambdas.resource_processor.handler.requests')
    def test_send_slack_message(self, mock_requests):
        """Slack 메시지 전송 테스트"""
        from lambdas.resource_processor.handler import send_slack_message
        
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_requests.post.return_value = mock_response
        
        result = send_slack_message(
            'https://hooks.slack.com/...',
            {'text': 'Test message'}
        )
        
        assert result is True
        mock_requests.post.assert_called_once()
    
    @patch('lambdas.resource_processor.handler.send_slack_message')
    def test_process_slash_command(self, mock_send_message):
        """Slash Command 처리 테스트"""
        from lambdas.resource_processor.handler import process_slash_command
        
        mock_send_message.return_value = True
        
        payload = {
            'command': '/resource-export',
            'text': 'ec2',
            'response_url': 'https://hooks.slack.com/...',
            'trigger_id': '123.456'
        }
        
        result = process_slash_command(payload)
        
        assert result['success'] is True
        mock_send_message.assert_called_once()
    
    def test_lambda_handler_slash_command(self):
        """Lambda 핸들러 - Slash Command 테스트"""
        from lambdas.resource_processor.handler import lambda_handler
        
        with patch('lambdas.resource_processor.handler.process_slash_command') as mock_process:
            mock_process.return_value = {'success': True}
            
            event = {
                'type': 'slash_command',
                'command': '/test',
                'text': 'test'
            }
            
            response = lambda_handler(event, None)
            
            assert response['statusCode'] == 200
            mock_process.assert_called_once()
    
    def test_lambda_handler_unknown_type(self):
        """Lambda 핸들러 - 알 수 없는 타입 테스트"""
        from lambdas.resource_processor.handler import lambda_handler
        
        event = {'type': 'unknown_type'}
        
        response = lambda_handler(event, None)
        
        assert response['statusCode'] == 200
        body = json.loads(response['body'])
        assert body['success'] is False


class TestInteractiveComponent:
    """Interactive Component 테스트 클래스"""
    
    @patch('lambdas.resource_processor.handler.send_slack_message')
    def test_process_block_actions(self, mock_send_message):
        """Block Actions 처리 테스트"""
        from lambdas.resource_processor.handler import process_interactive_component
        
        mock_send_message.return_value = True
        
        payload = {
            'action_type': 'block_actions',
            'payload': {
                'actions': [
                    {'action_id': 'button_click', 'value': 'test'}
                ]
            },
            'response_url': 'https://hooks.slack.com/...'
        }
        
        result = process_interactive_component(payload)
        
        assert result['success'] is True


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
